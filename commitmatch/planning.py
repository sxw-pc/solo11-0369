"""Build an auditable coverage decision from current usage, rights and signed policy.

Settlement runs in two phases.  First every cross-slot commitment covering the slot is
settled against its own eligible rights, but only up to the usage actually reported for
its tenant and offer.  Any promised unit that did not arrive is released in this slot and
is not carried forward.  The signed allocation policy then distributes the remaining
capacity over the residual demand exactly as before.
"""
import json

from . import commitments
from .eligibility import eligibility, reason
from .flow import Matching
from .policies import order_demands
from .purchases import balances
from .store import digest
from .usage import slot_usage


def _schedule(matching, demands, policy):
    if policy['mode'] == 'protected':
        remaining = json.loads(policy['floors'])
        for demand in demands:
            tenant = demand['tenant']
            if remaining.get(tenant, 0):
                remaining[tenant] -= matching.cover(demand['usage'], remaining[tenant])
    for demand in demands:
        matching.cover(demand['usage'])


def _charge(demands, promises):
    """Split reported demand into committed nodes keyed by (commitment, usage).

    A commitment settles only against demand reported for its own tenant and offer, and
    only for the units that actually arrived.  Earlier commitments on the same tenant and
    offer take their share first; readings are filled in usage-ID order so the split is
    reproducible.
    """
    reported = {}
    for demand in demands:
        reported.setdefault((demand['tenant'], demand['offer']), []).append(demand)
    limits, remaining = {}, {}
    for promise in promises:
        outstanding = promise['units']
        for demand in reported.get((promise['tenant'], promise['offer_id']), []):
            if outstanding <= 0:
                break
            free = remaining.get(demand['usage'], demand['units'])
            amount = min(outstanding, free)
            if amount > 0:
                limits[(promise['commitment'], demand['usage'])] = amount
                remaining[demand['usage']] = free - amount
                outstanding -= amount
    return limits


def _commitment_phase(db, portfolio, slot, promises, limits, lot_limits):
    if not limits:
        return Matching({}, lot_limits, {})
    nodes = {promise['commitment']: [row['lot'] for row in commitments.eligible_pool(db, portfolio, promise, slot)]
             for promise in promises}
    matching = Matching(limits, lot_limits, {node: nodes[node[0]] for node in limits})
    for promise in promises:
        for usage in sorted(node[1] for node in limits if node[0] == promise['commitment']):
            matching.cover((promise['commitment'], usage))
    return matching


def _settlements(promises, matching):
    rows = []
    for promise in promises:
        allocations = [dict(usage=usage, lot=lot, units=units)
                       for (commitment_key, usage), lot, units in matching.assignments()
                       if commitment_key == promise['commitment']]
        allocations.sort(key=lambda row: (row['usage'], row['lot']))
        covered = sum(item['units'] for item in allocations)
        rows.append(dict(commitment=promise['commitment'], tenant=promise['tenant'],
                         promised=promise['units'], covered=covered,
                         released=promise['units'] - covered, allocations=allocations))
    return rows


def plan(db, portfolio, slot, policy):
    lots = balances(db, portfolio, slot)
    demands = order_demands(slot_usage(db, portfolio, slot), policy)
    lot_limits = {row['lot']: row['available'] for row in lots if row['available'] > 0}
    promises = commitments.demands_for_slot(db, portfolio, slot)

    committed = _commitment_phase(db, portfolio, slot, promises, _charge(demands, promises), lot_limits)
    settlements = _settlements(promises, committed)

    delivered, consumed = {}, {}
    for (_, usage), lot, units in committed.assignments():
        delivered[usage] = delivered.get(usage, 0) + units
        consumed[lot] = consumed.get(lot, 0) + units

    residual_demands = [dict(demand, units=demand['units'] - delivered.get(demand['usage'], 0))
                        for demand in demands]
    residual_lots = [dict(row, available=row['available'] - consumed.get(row['lot'], 0)) for row in lots]
    residual_limits = {row['lot']: row['available'] for row in residual_lots if row['available'] > 0}
    candidates = {demand['usage']: eligibility(demand, residual_lots) for demand in residual_demands}
    limits_by_usage = {demand['usage']: demand['units'] for demand in residual_demands}
    matching = Matching(limits_by_usage, residual_limits,
                        {key: value[0] for key, value in candidates.items()})
    _schedule(matching, residual_demands, policy)

    allocations = [dict(usage=usage, lot=lot, units=units)
                   for (_, usage), lot, units in committed.assignments()]
    allocations += [dict(usage=usage, lot=lot, units=units) for usage, lot, units in matching.assignments()]
    allocations.sort(key=lambda row: (row['usage'], row['lot']))

    used = dict(consumed)
    for _, lot, units in matching.assignments():
        used[lot] = used.get(lot, 0) + units
    coverage = []
    for demand in sorted(demands, key=lambda row: row['usage']):
        usage = demand['usage']
        received = delivered.get(usage, 0) + matching.received[usage]
        explanation = reason(db, portfolio, demand, received, *eligibility(demand, residual_lots))
        coverage.append(dict(usage=usage, revision=demand['revision'], tenant=demand['tenant'],
                             demanded=demand['units'], covered=received,
                             committed=delivered.get(usage, 0), reason=explanation))
    covered = sum(committed.received.values()) + sum(matching.received.values())
    body = dict(portfolio=portfolio, slot=slot, policy=policy['revision'], mode=policy['mode'], covered=covered,
                uncovered=sum(demand['units'] for demand in demands) - covered,
                available=sum(lot_limits.values()), allocations=allocations, coverage=coverage,
                retiring=[dict(lot=lot['lot'], remaining_capacity=lot['available'],
                               used_on_last_slot=used.get(lot['lot'], 0))
                          for lot in lots if lot['expires'] == slot + 1],
                commitments=settlements)
    fingerprint_promises = [dict(promise, offer=dict(promise['offer'])) for promise in promises]
    return body | {'fingerprint': digest([body, lots, demands, fingerprint_promises, dict(policy)])}
