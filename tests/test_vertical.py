"""Observed outcomes across purchased contracts, exchanges and usage allocation."""
import unittest

from commitmatch.allocation import preview
from commitmatch.lineage import lineage
from commitmatch.store import connect, projection
from tests.support import Case, InMemory, covered, why


class VerticalTests(InMemory, unittest.TestCase):
    def test_region_and_size_exchange_relocates_only_approved_capacity_until_expiry(self):
        c = self.case
        c.prepare()
        c.buy()
        c.policy()
        c.corridor()
        self.assertEqual(c.propose(target_count=3)['code'], 'exchange_units_not_conserved')
        self.assertEqual(c.propose(corridor=None)['code'], 'region_corridor_required')
        self.assertEqual(c.propose()['status'], 'exchange_proposed')
        self.assertEqual(c.approve(actor='buy')['code'], 'unauthorized')
        c.record('east-first', 'alpha', offer='east-small', count=4)
        c.record('west-first', 'beta', offer='west-large', count=2)
        first = c.allocate()
        self.assertEqual(covered(first), {'east-first': 0, 'west-first': 8})
        self.assertEqual(why(first)['east-first'], 'no_eligible_commitment')
        self.assertEqual(c.approve()['expires'], 3)
        for slot in (1, 2, 3):
            c.record(f'east-{slot}', 'alpha', offer='east-small', count=6, slot=slot)
            c.record(f'west-{slot}', 'beta', offer='west-large', count=2, slot=slot)
            closed = c.allocate(slot)
            expected = 4 if slot < 3 else 0
            self.assertEqual(covered(closed), {f'east-{slot}': expected, f'west-{slot}': expected})
            if slot == 2:
                self.assertCountEqual(closed['retiring'], [
                    {'lot': 'child', 'remaining_capacity': 4, 'used_on_last_slot': 4},
                    {'lot': 'root', 'remaining_capacity': 4, 'used_on_last_slot': 4},
                ])
            if slot == 3:
                self.assertEqual(set(why(closed).values()), {'matching_capacity_expired'})
        old = lineage(self.db, 'compute', 'contract', 0)
        new = lineage(self.db, 'compute', 'contract', 1)
        self.assertEqual((old['units'], new['units'], new['allocated']), (8, 8, 8))
        self.assertEqual([fragment['region'] for fragment in old['fragments']], ['west'])
        self.assertEqual([fragment['region'] for fragment in new['fragments']], ['east', 'west'])
        self.assertTrue(lineage(self.db, 'compute', 'contract', 3)['conservation'])

    def test_exact_scoped_right_is_used_by_rerouting_ranked_eligible_demand(self):
        c = self.case
        c.prepare()
        c.buy(count=1, end=1)
        c.buy(purchase='specific', lot='tenant-lot', order='tenant-ref', offer='west-small-exact', count=4,
              scope='alpha', end=2)
        c.policy()
        c.record('small-first', 'alpha', count=4)
        c.record('large-second', 'beta', offer='west-large')
        c.record('tenant-ineligible', 'gamma', count=1)
        answer = c.allocate()
        self.assertEqual(answer['covered'], 8)
        self.assertEqual(covered(answer), {'large-second': 4, 'small-first': 4, 'tenant-ineligible': 0})
        self.assertEqual(answer['allocations'], [
            {'usage': 'large-second', 'lot': 'root', 'units': 4},
            {'usage': 'small-first', 'lot': 'tenant-lot', 'units': 4},
        ])
        self.assertEqual(lineage(self.db, 'compute', 'specific', 0)['allocated'], 4)

    def test_approved_exchange_invalidates_preview_and_later_approval_cannot_rewrite_slot(self):
        c = self.case
        c.prepare()
        c.buy()
        c.policy()
        c.corridor()
        c.propose(effective=0)
        c.propose(effective=0, exchange='late', target_offer='east-large', target_count=1)
        c.record('east', 'alpha', offer='east-small', count=4)
        before = preview(self.db, 'compute', 0)
        c.approve()
        payload = dict(actor='alloc', slot=0, expected_policy=1)
        old = c.call('allocate-guarded', **payload, fingerprint=before['fingerprint'])
        self.assertEqual(old['code'], 'allocation_preview_changed')
        self.assertEqual(c.scalar('SELECT COUNT(*) FROM allocations'), 0)
        after = preview(self.db, 'compute', 0)
        self.assertEqual(covered(after), {'east': 4})
        final = c.call('allocate-guarded', **payload, fingerprint=after['fingerprint'])
        self.assertEqual(final['fingerprint'], after['fingerprint'])
        self.assertEqual(c.approve(exchange='late', child='too-late')['code'], 'slot_already_finalized')
        self.assertEqual(c.scalar('SELECT COUNT(*) FROM exchange_transfers'), 1)
        self.assertEqual(c.record('east', 'alpha', count=7, expected_revision=1)['code'], 'slot_already_finalized')

    def test_same_usage_and_lots_have_distinct_ranked_or_protected_coverage(self):
        results = {}
        input_data = dict(actor='alloc', slot=0, expected_policy=1)
        for mode in ('ranked', 'protected'):
            with connect(':memory:') as db:
                c = Case(db)
                c.prepare()
                c.buy()
                c.corridor()
                c.propose(effective=0, source_count=2, target_count=8)
                c.approve()
                c.record('alpha-work', 'alpha', offer='east-small', count=8)
                c.record('beta-work', 'beta', offer='east-small', count=8)
                policy = dict(mode=mode, floors={'beta': 4} if mode == 'protected' else {})
                self.assertEqual(c.policy(actor='alloc', **policy)['code'], 'unauthorized')
                self.assertEqual(c.policy(actor='buy', **policy)['code'], 'unauthorized')
                c.policy(**policy)
                self.assertEqual(c.allocate(actor='policy')['code'], 'unauthorized')
                outcome = c.call('allocate', **input_data)
                persisted = {row['usage']: row['covered'] for row in projection(db, 'coverage')}
                self.assertEqual(persisted, covered(outcome))
                results[mode] = (outcome, projection(db, 'lots'), projection(db, 'usage_revisions'),
                                 projection(db, 'exchange_transfers'))
        self.assertEqual(results['ranked'][1:], results['protected'][1:])
        self.assertEqual(covered(results['ranked'][0]), {'alpha-work': 8, 'beta-work': 0})
        self.assertEqual(covered(results['protected'][0]), {'alpha-work': 4, 'beta-work': 4})
        self.assertEqual([outcome[0]['covered'] for outcome in results.values()], [8, 8])

    def test_tenant_scope_follows_chained_exchange_across_sizes_and_regions(self):
        c = self.case
        c.prepare()
        c.buy(scope='beta', end=4)
        c.policy()
        c.corridor()
        c.propose(target_offer='west-small', effective=0, corridor=None)
        c.approve()
        c.propose(exchange='second', source='child', source_count=4, target_count=1, effective=2,
                  target_offer='east-large')
        c.approve(exchange='second', child='grandchild')
        c.allocate()
        c.allocate(1)
        for tenant in ('alpha', 'beta'):
            c.record(tenant, tenant, offer='east-large', slot=2)
        answer = c.allocate(2)
        self.assertEqual(covered(answer), {'alpha': 0, 'beta': 4})
        self.assertEqual(answer['allocations'], [{'usage': 'beta', 'lot': 'grandchild', 'units': 4}])
        lineage_result = lineage(self.db, 'compute', 'contract', 2)
        self.assertEqual(lineage_result['units'], 8)
        self.assertEqual([fragment['scope'] for fragment in lineage_result['fragments']], ['beta'] * 3)


