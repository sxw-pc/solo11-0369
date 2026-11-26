"""An independent policy officer sets allocation priority and protected floors."""
import json

from .portfolio import MAX_UNITS, opens_at, portfolio_row
from .store import encode
from .usage import meter
from .validation import choice, fields, ident, integer, principal, require, result

MAX_TENANTS = 100


def issue(db, request):
    actor, portfolio, expected, effective, mode, priorities, floors, evidence = fields(
        request, 'actor', 'portfolio', 'expected_revision', 'effective', 'mode', 'priorities', 'floors', 'evidence')
    state = portfolio_row(db, portfolio)
    principal(actor, state['policy_owner'])
    opens_at(state, effective)
    choice(mode, 'ranked', 'protected')
    ident(evidence)
    require(isinstance(priorities, list) and len(priorities) <= MAX_TENANTS, 'invalid_priorities')
    priority = [ident(tenant) for tenant in priorities]
    require(len(set(priority)) == len(priority), 'duplicate_policy_tenant')
    require(isinstance(floors, dict) and len(floors) <= MAX_TENANTS, 'invalid_floors')
    require(bool(floors) == (mode == 'protected'), 'floors_disagree_with_mode')
    for tenant in sorted(set(priority) | floors.keys()):
        meter(db, portfolio, tenant)
    for minimum in floors.values():
        integer(minimum, 1, MAX_UNITS)
    previous = db.execute('SELECT revision, effective FROM allocation_policies WHERE portfolio=? '
                          'ORDER BY revision DESC LIMIT 1', (portfolio,)).fetchone()
    revision = previous['revision'] if previous else 0
    require(integer(expected) == revision, 'stale_policy_revision', revision=revision)
    require(previous is None or effective >= previous['effective'], 'policy_effective_regression')
    db.execute('INSERT INTO allocation_policies VALUES (?, ?, ?, ?, ?, ?, ?)',
               (portfolio, revision + 1, effective, mode, encode(priority), encode(floors), evidence))
    return result('policy_issued', revision=revision + 1, mode=mode, effective=effective)


def at_slot(db, portfolio, slot):
    return db.execute('SELECT * FROM allocation_policies WHERE portfolio=? AND effective<=? '
                      'ORDER BY effective DESC, revision DESC LIMIT 1', (portfolio, slot)).fetchone()


def order_demands(demands, policy):
    priority = {tenant: index for index, tenant in enumerate(json.loads(policy['priorities']))}
    return sorted(demands, key=lambda row: (priority.get(row['tenant'], len(priority)), row['tenant'], row['usage']))
