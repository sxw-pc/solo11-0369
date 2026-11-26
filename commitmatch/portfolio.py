"""Portfolio tenancy, independent authorities, and the allocation frontier."""
from .validation import fields, ident, integer, one, require, result

ROLES = ('catalog_owner', 'purchaser', 'exchange_approver', 'meter_owner', 'policy_owner', 'allocator')
MAX_SLOT = 10**9
MAX_COUNT = 10000
MAX_UNITS = 10000000


def portfolio_row(db, portfolio):
    return one(db, 'SELECT * FROM portfolios WHERE portfolio=?', (ident(portfolio),), 'unknown_portfolio')


def register(db, request):
    portfolio, first, *roles = fields(request, 'portfolio', 'first_slot', *ROLES)
    ident(portfolio)
    integer(first, high=MAX_SLOT - 1)
    for actor in roles:
        ident(actor)
    require(len(set(roles)) == len(roles), 'portfolio_roles_not_independent')
    require(db.execute('SELECT 1 FROM portfolios WHERE portfolio=?', (portfolio,)).fetchone() is None,
            'portfolio_exists')
    db.execute('INSERT INTO portfolios VALUES (?, ?, ?, ?, ?, ?, ?, ?)', (portfolio, *roles, first))
    return result('portfolio_registered', portfolio=portfolio, next_slot=first)


def opens_at(state, slot):
    integer(slot, high=MAX_SLOT - 1)
    require(slot >= state['next_slot'], 'slot_already_finalized', next_slot=state['next_slot'])
    return slot
