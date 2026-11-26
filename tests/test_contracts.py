"""Purchased rights, exchange gates, and pre-close usage policy state."""
import unittest

from commitmatch.allocation import preview
from commitmatch.lineage import lineage
from tests.support import InMemory, covered, why


class ContractTests(InMemory, unittest.TestCase):
    def test_shape_factor_and_purchase_terms_are_immutable(self):
        c = self.case
        self.assertEqual(c.register(allocator='buy')['code'], 'portfolio_roles_not_independent')
        c.prepare()
        self.assertEqual(c.shape('large', 1)['code'], 'shape_already_defined')
        self.assertEqual(c.offer('west-large', 'large', 'west')['code'], 'offer_already_exists')
        self.assertEqual(c.offer('missing-size', 'other', 'west')['code'], 'unknown_shape')
        self.assertEqual(c.buy(actor='cat')['code'], 'unauthorized')
        self.assertEqual(c.buy(end=22)['code'], 'purchase_term_too_long')
        self.assertEqual(c.buy(count=3)['units'], 12)
        self.assertEqual(c.buy(purchase='second', lot='another')['code'], 'purchase_or_order_exists')
        self.assertEqual(c.scalar('SELECT units FROM lots'), 12)

    def test_catalog_family_and_matching_type_cannot_change_in_exchange(self):
        c = self.case
        c.prepare()
        c.buy()
        c.shape('small', 1, family='baremetal')
        c.offer('baremetal-small', 'small', 'west', family='baremetal')
        self.assertEqual(c.propose(target_offer='baremetal-small', corridor=None)['code'], 'exchange_family_change')
        self.assertEqual(c.propose(target_offer='west-small-exact', corridor=None)['code'],
                         'exchange_matching_mode_change')
        self.assertEqual(c.propose(target_offer='west-large', target_count=1, corridor=None)['code'],
                         'exchange_no_shape_or_region_change')
        c.offer('short-west-small', 'small', 'west', max_term=1)
        self.assertEqual(c.propose(target_offer='short-west-small', corridor=None)['code'],
                         'exchange_target_term_too_long')
        self.assertEqual(c.propose(target_offer='short-west-small', corridor=None, effective=2)['status'],
                         'exchange_proposed')

    def test_corridor_prohibits_reverse_time_and_excess_capacity(self):
        c = self.case
        c.prepare()
        c.buy()
        c.corridor(start=1, end=2, limit=4)
        c.corridor(corridor='reverse', source_region='east', target_region='west')
        self.assertEqual(c.propose(corridor='reverse')['code'], 'corridor_direction_or_family')
        self.assertEqual(c.propose(effective=0)['code'], 'corridor_outside_window')
        self.assertEqual(c.propose(effective=2)['code'], 'corridor_outside_window')
        self.assertEqual(c.propose(source_count=2, target_count=8)['code'], 'corridor_capacity_exceeded')
        self.assertEqual(c.propose()['status'], 'exchange_proposed')
        self.assertEqual(c.approve()['uncommitted'], 4)

    def test_cancelled_exchange_cannot_consume_future_capacity(self):
        c = self.case
        c.prepare()
        c.buy()
        c.corridor()
        c.propose()
        params = dict(exchange='move', reason='operator-cancelled')
        self.assertEqual(c.call('cancel-exchange', actor='approve', **params)['code'], 'unauthorized')
        self.assertEqual(c.call('cancel-exchange', actor='buy', **params)['status'], 'exchange_cancelled')
        self.assertEqual(c.approve()['code'], 'exchange_not_pending')
        self.assertEqual(c.propose(exchange='next', source_count=2, target_count=8)['units'], 8)
        self.assertEqual(c.approve(exchange='next')['uncommitted'], 0)
        self.assertTrue(lineage(self.db, 'compute', 'contract', 2)['conservation'])

    def test_future_transfers_reserve_against_later_approved_earlier_effective_transfer(self):
        c = self.case
        c.prepare()
        c.buy(count=2)
        c.corridor()
        c.propose(exchange='later', effective=2)
        c.propose(exchange='earlier', effective=0, source_count=2, target_count=8)
        c.approve(exchange='later', child='later-child')
        blocked = c.approve(exchange='earlier', child='early-child')
        self.assertEqual((blocked['code'], blocked['uncommitted']), ('source_capacity_unavailable', 4))
        self.assertEqual(c.propose(exchange='smaller', effective=0)['status'], 'exchange_proposed')
        self.assertEqual(c.approve(exchange='smaller', child='early-child')['uncommitted'], 0)
        self.assertTrue(lineage(self.db, 'compute', 'contract', 0)['conservation'])
        self.assertEqual(lineage(self.db, 'compute', 'contract', 2)['units'], 8)

    def test_usage_revision_scope_and_so_far_void(self):
        c = self.case
        c.prepare()
        c.buy()
        c.policy()
        self.assertEqual(c.enroll('other', reporter='alloc')['code'], 'meter_reporter_not_independent')
        self.assertEqual(c.record('first', 'alpha', actor='report:beta')['code'], 'unauthorized')
        self.assertEqual(c.record('first', 'alpha', count=2)['revision'], 1)
        self.assertEqual(c.record('first', 'alpha')['code'], 'stale_usage_revision')
        self.assertEqual(c.record('first', 'beta', expected_revision=1)['code'], 'usage_identity_scope_conflict')
        self.assertEqual(c.record('first', 'alpha', slot=1, expected_revision=1)['code'], 'usage_identity_scope_conflict')
        self.assertEqual(c.record('first', 'alpha', offer='west-large', expected_revision=1)['units'], 4)
        args = dict(usage='first', expected_revision=2, evidence='deleted-counter')
        self.assertEqual(c.call('void-usage', actor='report:beta', **args)['code'], 'unauthorized')
        self.assertEqual(c.call('void-usage', actor='report:alpha', **args)['revision'], 3)
        self.assertEqual(why(preview(self.db, 'compute', 0))['first'], 'voided')
        self.assertEqual(c.record('first', 'alpha', expected_revision=3)['revision'], 4)
        self.assertEqual(covered(c.allocate()), {'first': 1})
        self.assertEqual(c.call('void-usage', actor='report:alpha', **(args | {'expected_revision': 4}))['code'],
                         'slot_already_finalized')

    def test_policy_revisions_and_allocation_frontier_progress_consecutively(self):
        c = self.case
        c.prepare(start=2)
        self.assertEqual(c.allocate(slot=3)['code'], 'allocation_frontier_gap')
        self.assertEqual(c.allocate(slot=2)['code'], 'no_authorized_allocation_policy')
        self.assertEqual(c.policy(effective=1)['code'], 'slot_already_finalized')
        self.assertEqual(c.policy(effective=2, priorities=['unknown'])['code'], 'unknown_meter')
        self.assertEqual(c.policy(effective=2, floors={'beta': 1})['code'], 'floors_disagree_with_mode')
        self.assertEqual(c.policy(effective=2)['revision'], 1)
        self.assertEqual(c.policy(effective=3)['code'], 'stale_policy_revision')
        self.assertEqual(c.policy(effective=3, expected_revision=1, mode='protected', floors={'beta': 1})['revision'], 2)
        self.assertEqual(c.allocate(slot=2)['policy'], 1)
        self.assertEqual(c.allocate(slot=3)['code'], 'stale_allocation_policy')
        self.assertEqual(c.allocate(slot=3, expected_policy=2)['policy'], 2)
