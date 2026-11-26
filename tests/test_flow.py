"""Compare residual matching with a small exhaustive reference implementation."""
from itertools import product
import random
import unittest

from commitmatch.flow import Matching
from commitmatch.planning import _schedule
from commitmatch.store import encode


def exact_oracle(limits, capacities, eligible):
    lot_ids = sorted(capacities)
    units = [lot for lot in lot_ids for _ in range(capacities[lot])]
    choices = [[None, *(key for key, lots in eligible.items() if lot in lots)] for lot in units]
    best = 0
    for distribution in product(*choices):
        counts = {key: distribution.count(key) for key in limits}
        if all(count <= limits[key] for key, count in counts.items()):
            best = max(best, sum(counts.values()))
    return best


class MatchingTests(unittest.TestCase):
    def test_sparse_graph_requires_two_successive_residual_moves(self):
        eligible = {'a': ['first', 'second'], 'b': ['second', 'third'], 'c': ['first']}
        plan = Matching({'a': 1, 'b': 1, 'c': 1}, {'first': 1, 'second': 1, 'third': 1}, eligible)
        self.assertEqual(plan.cover('a'), 1)
        self.assertEqual(plan.cover('b'), 1)
        self.assertEqual(plan.assignments(), [('a', 'first', 1), ('b', 'second', 1)])
        self.assertEqual(plan.cover('c'), 1)
        self.assertEqual(plan.assignments(), [('a', 'second', 1), ('b', 'third', 1), ('c', 'first', 1)])

    def test_protected_floor_skips_unmatchable_usage_from_same_tenant(self):
        demand = [{'usage': 'a1', 'tenant': 'first'}, {'usage': 'b1', 'tenant': 'protected'},
                  {'usage': 'b2', 'tenant': 'protected'}]
        edges = {'a1': ['shared'], 'b1': [], 'b2': ['shared']}
        match = Matching({'a1': 5, 'b1': 5, 'b2': 4}, {'shared': 5}, edges)
        policy = {'mode': 'protected', 'floors': encode({'protected': 2})}
        _schedule(match, demand, policy)
        self.assertEqual(match.received, {'a1': 3, 'b1': 0, 'b2': 2})

    def test_exhaustive_reference_maximum_for_random_small_graphs(self):
        rng = random.Random(73)
        for sample in range(140):
            limits = {f'u{i}': rng.randrange(4) for i in range(3)}
            capacities = {f'l{i}': rng.randrange(3) for i in range(3)}
            eligible = {usage: [lot for lot in capacities if rng.randrange(2)] for usage in limits}
            expected = exact_oracle(limits, capacities, eligible)
            for mode in ('ranked', 'protected'):
                with self.subTest(sample=sample, mode=mode):
                    plan = Matching(limits, capacities, eligible)
                    demands = [dict(usage=usage, tenant=usage) for usage in reversed(limits)]
                    _schedule(plan, demands, {'mode': mode, 'floors': encode({'u0': 1, 'u2': 2})})
                    self.assertEqual(sum(plan.received.values()), expected)
                    used = {lot: 0 for lot in capacities}
                    counts = {usage: 0 for usage in limits}
                    for usage, lot, units in plan.assignments():
                        self.assertIn(lot, eligible[usage])
                        self.assertGreater(units, 0)
                        used[lot] += units
                        counts[usage] += units
                    self.assertEqual(counts, plan.received)
                    self.assertTrue(all(used[lot] <= size for lot, size in capacities.items()))
                    self.assertTrue(all(counts[u] <= amount for u, amount in limits.items()))

    def test_augments_large_integer_units_without_one_step_per_unit(self):
        plan = Matching({'a': 3_000_000, 'b': 2_000_000}, {'lot': 4_000_000}, {'a': ['lot'], 'b': ['lot']})
        self.assertEqual((plan.cover('a'), plan.cover('b')), (3_000_000, 1_000_000))
        self.assertEqual(plan.remaining, {'lot': 0})

    def test_ranked_winners_match_lexicographic_reference_with_unequal_demand(self):
        rng = random.Random(73)
        for sample in range(100):
            order = ['tenant2', 'tenant1', 'tenant3']
            demand = {tenant: rng.randint(0, 3) for tenant in order}
            capacity = {f'lot{i}': rng.randint(0, 2) for i in range(3)}
            graph = {tenant: [lot for lot in capacity if rng.choice((False, True))] for tenant in order}
            choices = [[None, *(tenant for tenant in order if lot in graph[tenant])]
                       for lot, amount in capacity.items() for _ in range(amount)]
            feasible = []
            for distribution in product(*choices):
                counts = tuple(distribution.count(tenant) for tenant in order)
                if all(count <= demand[tenant] for tenant, count in zip(order, counts)):
                    feasible.append(counts)
            winner = max(feasible, key=lambda counts: (sum(counts), counts))
            plan = Matching(demand, capacity, graph)
            for tenant in order:
                plan.cover(tenant)
            with self.subTest(sample=sample):
                self.assertEqual(tuple(plan.received[tenant] for tenant in order), winner)
