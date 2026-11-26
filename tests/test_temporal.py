"""Model-level checks for effective-time conservation and per-portfolio isolation."""
from collections import Counter
import random
import unittest

from commitmatch.allocation import preview
from commitmatch.lineage import lineage
from commitmatch.store import connect, projection
from tests.support import Case, InMemory, covered


class TemporalTests(InMemory, unittest.TestCase):
    def test_repeated_partial_exchanges_conserve_every_slot_per_purchase(self):
        rng = random.Random(1917)
        for trial in range(30):
            with self.subTest(trial=trial), connect(':memory:') as db:
                case = Case(db)
                case.prepare()
                case.buy(count=4, end=8)
                case.corridor(end=8, limit=16)
                case.policy()
                order = rng.sample(range(1, 8), 4)
                for index, effective in enumerate(order):
                    east = index % 2 == 0
                    case.propose(exchange=f'conversion:{index}', effective=effective,
                                 target_offer='east-small' if east else 'west-small',
                                 corridor='transfer' if east else None)
                for index in rng.sample(range(4), 4):
                    case.approve(exchange=f'conversion:{index}', child=f'converted:{index}')
                for slot in range(9):
                    west_budget = 0 if slot == 8 else 16 - 4 * sum(
                        ordinal % 2 == 0 and effective <= slot for ordinal, effective in enumerate(order)
                    )
                    east_budget = 0 if slot == 8 else 16 - west_budget
                    case.record(f'west:{slot}', 'alpha', slot=slot, count=19, offer='west-small')
                    case.record(f'east:{slot}', 'beta', slot=slot, count=19, offer='east-small')
                    staged = preview(db, 'compute', slot)
                    self.assertEqual(covered(staged), {f'west:{slot}': west_budget, f'east:{slot}': east_budget})
                    closed = case.allocate(slot)
                    self.assertEqual(closed['fingerprint'], staged['fingerprint'])
                    ledger = lineage(db, 'compute', 'contract', slot)
                    self.assertTrue(ledger['conservation'])
                    self.assertEqual(ledger['allocated'], west_budget + east_budget)
                    budgets = Counter()
                    for fragment in ledger['fragments']:
                        budgets[fragment['region']] += fragment['units']
                        self.assertLessEqual(fragment['assigned'], fragment['units'])
                    self.assertEqual((budgets['west'], budgets['east']), (west_budget, east_budget))
                self.assertEqual(sum(row['remaining_capacity'] for row in projection(db, 'lot_retirements')), 16)

    def test_identical_keys_and_actors_in_distinct_portfolios_do_not_share_capacity(self):
        case = self.case
        case.prepare()
        case.buy(count=1)
        case.policy()
        for action, args in [
            ('register-portfolio', dict(first_slot=0, catalog_owner='cat', purchaser='buy', exchange_approver='approve',
                                       meter_owner='meter', policy_owner='policy', allocator='alloc')),
            ('define-shape', dict(actor='cat', family='vm', size='small', factor=2)),
            ('publish-offer', dict(actor='cat', offer='west-small', family='vm', size='small', region='west',
                                   matching='exact', max_term=20)),
            ('enroll-meter', dict(actor='meter', tenant='alpha', reporter='report:alpha')),
            ('issue-policy', dict(actor='policy', expected_revision=0, effective=0, mode='ranked',
                                   priorities=['alpha'], floors={}, evidence='approved')),
        ]:
            result = case.call(action, portfolio='second', **args)
            self.assertNotEqual(result['status'], 'rejected')
        case.record('same-key', 'alpha', count=7)
        case.record('same-key', 'alpha', count=7, portfolio='second')
        main = case.allocate()
        neighbor = case.allocate(portfolio='second')
        self.assertEqual((main['available'], main['covered']), (4, 4))
        self.assertEqual((neighbor['available'], neighbor['covered'], neighbor['uncovered']), (0, 0, 14))
        self.assertEqual(len(projection(self.db, 'allocations')), 1)
        self.assertEqual(projection(self.db, 'allocations')[0]['portfolio'], 'compute')

    def test_source_child_cannot_be_exchanged_prior_to_activation_or_at_expiry(self):
        case = self.case
        case.prepare()
        case.buy()
        case.corridor()
        case.propose(effective=2)
        case.approve()
        next_exchange = dict(exchange='resize', source='child', source_count=4, target_count=1,
                             target_offer='east-large', corridor=None)
        self.assertEqual(case.propose(**next_exchange, effective=1)['code'], 'exchange_outside_lot_term')
        self.assertEqual(case.propose(**next_exchange, effective=3)['code'], 'exchange_outside_lot_term')
        self.assertEqual(case.propose(**next_exchange, effective=2)['status'], 'exchange_proposed')
        self.assertEqual(case.approve(exchange='resize', child='converted-twice')['expires'], 3)
        fragments = lineage(self.db, 'compute', 'contract', 2)['fragments']
        self.assertEqual({item['lot']: item['units'] for item in fragments},
                         {'root': 4, 'child': 0, 'converted-twice': 4})

    def test_empty_slot_retires_unused_capacity_and_clock_cannot_skip_day(self):
        case = self.case
        case.prepare()
        case.buy(count=2, end=1)
        case.policy()
        self.assertEqual(case.allocate(1)['code'], 'allocation_frontier_gap')
        empty = case.allocate()
        self.assertEqual((empty['covered'], empty['uncovered'], empty['available']), (0, 0, 8))
        self.assertEqual(empty['retiring'], [{'lot': 'root', 'remaining_capacity': 8, 'used_on_last_slot': 0}])
        case.record('too-late', 'beta', slot=1, count=10)
        next_slot = case.allocate(1)
        self.assertEqual(next_slot['coverage'][0]['reason'], 'matching_capacity_expired')
        self.assertEqual(next_slot['retiring'], [])
