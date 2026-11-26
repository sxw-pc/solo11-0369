"""Atomic group authorization and explainable lot use under competition."""
import unittest

from commitmatch.explain import explain
from commitmatch.lineage import lineage
from commitmatch.store import projection
from tests.support import InMemory, covered


class BatchTests(InMemory, unittest.TestCase):
    def test_competing_members_roll_back_all_prior_approvals(self):
        c = self.case
        c.prepare()
        c.buy(count=1)
        c.corridor()
        c.propose(exchange='east-move')
        c.propose(exchange='west-move', target_offer='west-small', corridor=None)
        items = [{'exchange': 'east-move', 'child': 'east-right'}, {'exchange': 'west-move', 'child': 'west-right'}]
        request = dict(actor='approve', batch='moves', authorization='two-leg-approval', entries=items)
        self.assertEqual(c.call('approve-exchange-batch', **(request | {'actor': 'buy'}))['code'], 'unauthorized')
        self.assertEqual(c.call('approve-exchange-batch', **(request | {'entries': [items[0]] * 2}))['code'],
                         'duplicate_batch_exchange')
        mid = c.call('approve-exchange-batch', **request)
        self.assertEqual((mid['code'], mid['exchange'], mid['cause']['code']),
                         ('exchange_batch_blocked', 'west-move', 'source_capacity_unavailable'))
        self.assertEqual(projection(self.db, 'exchange_transfers'), [])
        self.assertEqual(projection(self.db, 'exchange_batches'), [])
        self.assertEqual([row['state'] for row in projection(self.db, 'exchange_requests')], ['pending', 'pending'])
        self.assertEqual(c.approve(exchange='west-move', child='west-right')['status'], 'exchange_approved')

    def test_group_mixes_independent_scopes_and_preserves_origin_lineage(self):
        c = self.case
        c.prepare()
        c.buy(count=1, scope='alpha')
        c.buy(purchase='another', lot='other', order='other-order', scope='beta', count=1)
        c.corridor()
        c.policy()
        c.propose(exchange='east-alpha')
        c.propose(exchange='east-beta', source='other')
        request = dict(actor='approve', batch='moves', authorization='synchronized-order', entries=[
            {'exchange': 'east-alpha', 'child': 'right-alpha'}, {'exchange': 'east-beta', 'child': 'right-beta'},
        ])
        approved = c.call('approve-exchange-batch', **request)
        self.assertEqual((approved['status'], approved['units']), ('exchange_batch_approved', 8))
        self.assertEqual([row['exchange'] for row in projection(self.db, 'exchange_batch_members')],
                         ['east-alpha', 'east-beta'])
        self.assertEqual(c.call('approve-exchange-batch', **request)['code'], 'exchange_batch_exists')
        c.allocate()
        for tenant in ('alpha', 'beta', 'gamma'):
            c.record(tenant, tenant, slot=1, offer='east-small', count=4)
        self.assertEqual(covered(c.allocate(1)), {'alpha': 4, 'beta': 4, 'gamma': 0})
        self.assertEqual(lineage(self.db, 'compute', 'contract', 1)['allocated'], 4)
        self.assertEqual(lineage(self.db, 'compute', 'another', 1)['allocated'], 4)

    def test_stale_member_prevents_whole_batch_after_slot_close(self):
        c = self.case
        c.prepare()
        c.buy()
        c.corridor()
        c.policy()
        c.propose(exchange='future', effective=2)
        c.propose(exchange='stale', effective=0)
        c.allocate()
        request = dict(actor='approve', batch='moves', authorization='signed', entries=[
            {'exchange': 'future', 'child': 'future-lot'}, {'exchange': 'stale', 'child': 'stale-lot'},
        ])
        denied = c.call('approve-exchange-batch', **request)
        self.assertEqual((denied['exchange'], denied['cause']['code']), ('stale', 'slot_already_finalized'))
        self.assertEqual(c.scalar('SELECT COUNT(*) FROM lots'), 1)
        self.assertEqual(c.scalar('SELECT COUNT(*) FROM exchange_transfers'), 0)
        self.assertEqual(c.approve(exchange='future', child='future-lot')['status'], 'exchange_approved')


class ExplainTests(InMemory, unittest.TestCase):
    def test_explain_distinguishes_exhausted_budget_from_wrong_scope_size_and_region(self):
        c = self.case
        c.prepare()
        c.buy(count=1)
        c.buy(offer='west-large-exact', purchase='exact', lot='exact', order='order-exact')
        c.buy(scope='alpha', purchase='scoped', lot='scoped', order='order-scope')
        c.buy(offer='east-large', purchase='east', lot='east', order='order-east')
        c.policy()
        c.record('first', 'alpha', count=12, offer='west-small')
        c.record('second', 'beta', count=4, offer='west-small')
        c.record('later', 'beta', count=4, offer='west-small', slot=1)
        queued = explain(self.db, 'compute', 'later')
        self.assertEqual((queued['status'], queued['next_slot']), ('awaiting_frontier', 0))
        before = explain(self.db, 'compute', 'second')
        self.assertEqual(before['status'], 'provisional')
        self.assertEqual(before['coverage']['reason'], 'eligible_capacity_exhausted')
        candidates = {row['lot']: row for row in before['candidates']}
        self.assertEqual(candidates['scoped']['eligibility'], 'other_tenant_scope')
        self.assertEqual(candidates['exact']['eligibility'], 'different_exact_size')
        self.assertEqual(candidates['east']['eligibility'], 'other_region')
        self.assertEqual((candidates['root']['eligibility'], candidates['root']['total_used'],
                          candidates['root']['here']), ('eligible', 4, 0))
        c.allocate()
        after = explain(self.db, 'compute', 'second')
        self.assertEqual(after['status'], 'final')
        self.assertEqual(after['fingerprint'], before['fingerprint'])
        self.assertEqual(after['candidates'], before['candidates'])
        self.assertEqual(explain(self.db, 'compute', 'later')['status'], 'provisional')

    def test_approved_future_exchange_changes_open_but_never_closed_explanation(self):
        c = self.case
        c.prepare()
        c.buy(count=1)
        c.policy()
        c.corridor()
        c.record('present', 'alpha', count=4, slot=0)
        c.record('next-west', 'alpha', count=4, slot=1)
        c.record('next-east', 'beta', count=4, slot=1, offer='east-small')
        c.allocate()
        historical = explain(self.db, 'compute', 'present')
        c.propose()
        old = explain(self.db, 'compute', 'next-west')
        c.approve()
        self.assertEqual(explain(self.db, 'compute', 'present'), historical)
        self.assertEqual(old['coverage']['covered'], 4)
        now = explain(self.db, 'compute', 'next-west')
        self.assertEqual(now['coverage']['reason'], 'matching_capacity_exchanged')
        self.assertEqual(explain(self.db, 'compute', 'next-east')['coverage']['covered'], 4)
