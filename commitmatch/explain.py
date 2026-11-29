"""Explain one usage decision against the lot budgets for its exact slot."""
from collections import Counter

from .allocation import preview
from .portfolio import portfolio_row
from .purchases import balances
from .usage import current
from .validation import ident, require, result, rows


def mismatch(lot, usage):
    if lot['region'] != usage['region']:
        return 'other_region'
    if lot['family'] != usage['family']:
        return 'other_product_family'
    if lot['scope'] is not None and lot['scope'] != usage['tenant']:
        return 'other_tenant_scope'
    if lot['matching'] == 'exact' and lot['size'] != usage['size']:
        return 'different_exact_size'
    if not lot['available']:
        return 'capacity_already_exchanged'
    return 'eligible'


def closed_evidence(db, portfolio, slot, usage):
    run = db.execute('SELECT policy, fingerprint FROM allocation_runs WHERE portfolio=? AND slot=?',
                     (portfolio, slot)).fetchone()
    require(run is not None, 'closed_slot_evidence_missing')
    entry = db.execute('SELECT usage, usage_revision AS revision, demanded, covered, committed, reason FROM coverage '
                       'WHERE portfolio=? AND slot=? AND usage=?', (portfolio, slot, usage)).fetchone()
    require(entry is not None, 'closed_usage_coverage_missing')
    allocations = rows(db, 'SELECT usage, lot, units FROM allocations WHERE portfolio=? AND slot=? ORDER BY usage, lot',
                       (portfolio, slot))
    return run['policy'], run['fingerprint'], dict(entry), allocations


def explain(db, portfolio, usage_id):
    state = portfolio_row(db, portfolio)
    usage = current(db, portfolio, ident(usage_id))
    require(usage is not None, 'unknown_usage')
    slot = usage['slot']
    offer = db.execute('SELECT family, size, region FROM catalog_offers WHERE portfolio=? AND offer=?',
                       (portfolio, usage['offer'])).fetchone()
    subject = dict(usage) | dict(offer)
    if slot < state['next_slot']:
        decision = 'final'
        policy, fingerprint, coverage, allocations = closed_evidence(db, portfolio, slot, usage_id)
    elif slot == state['next_slot']:
        decision = 'provisional'
        plan = preview(db, portfolio, slot)
        policy, fingerprint = plan['policy'], plan['fingerprint']
        coverage = next(item for item in plan['coverage'] if item['usage'] == usage_id)
        allocations = plan['allocations']
    else:
        return result('awaiting_frontier', usage=usage_id, slot=slot, next_slot=state['next_slot'])
    spent = Counter()
    for allocation in allocations:
        spent[allocation['lot']] += allocation['units']
    contribution = {row['lot']: row['units'] for row in allocations if row['usage'] == usage_id}
    candidates = [dict(lot=row['lot'], region=row['region'], size=row['size'], scope=row['scope'],
                       budget=row['available'], total_used=spent[row['lot']], here=contribution.get(row['lot'], 0),
                       expires=row['expires'], eligibility=mismatch(row, subject))
                  for row in balances(db, portfolio, slot)]
    return result(decision, usage=usage_id, tenant=usage['tenant'], slot=slot, policy=policy,
                  fingerprint=fingerprint, coverage=coverage, candidates=candidates)
