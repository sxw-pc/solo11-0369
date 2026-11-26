"""Build an auditable coverage decision from current usage, rights and signed policy."""
import json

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


def plan(db, portfolio, slot, policy):
    lots = balances(db, portfolio, slot)
    demands = order_demands(slot_usage(db, portfolio, slot), policy)

    candidates = {demand['usage']: eligibility(demand, lots) for demand in demands}
    lot_limits = {row['lot']: row['available'] for row in lots if row['available'] > 0}
    limits = {demand['usage']: demand['units'] for demand in demands}
    matching = Matching(limits, lot_limits, {key: value[0] for key, value in candidates.items()})
    _schedule(matching, demands, policy)
    covered = sum(matching.received.values())
    assignments = [dict(usage=usage, lot=lot, units=units) for usage, lot, units in matching.assignments()]
    consumption = {lot: amount - matching.remaining[lot] for lot, amount in lot_limits.items()}
    departures = [dict(lot=lot['lot'], remaining_capacity=lot['available'], used_on_last_slot=consumption.get(lot['lot'], 0))
                  for lot in lots if lot['expires'] == slot + 1]
    coverage = []
    for demand in sorted(demands, key=lambda row: row['usage']):
        usage = demand['usage']
        received = matching.received[usage]
        explanation = reason(db, portfolio, demand, received, *candidates[usage])
        coverage.append(dict(usage=usage, revision=demand['revision'], tenant=demand['tenant'],
                             demanded=demand['units'], covered=received, reason=explanation))
    body = dict(portfolio=portfolio, slot=slot, policy=policy['revision'], mode=policy['mode'], covered=covered,
                uncovered=sum(limits.values()) - covered, available=sum(lot_limits.values()), allocations=assignments,
                coverage=coverage, retiring=departures)
    return body | {'fingerprint': digest([body, lots, demands, dict(policy)])}


