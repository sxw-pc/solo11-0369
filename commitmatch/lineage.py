"""Inspect recurring purchased capacity as it moves among exchange descendants."""
from . import commitments
from .purchases import balances
from .portfolio import MAX_SLOT, portfolio_row
from .validation import ident, integer, one, result, rows


def lineage(db, portfolio, purchase, slot):
    state = portfolio_row(db, portfolio)
    integer(slot, high=MAX_SLOT - 1)
    entry = one(db, 'SELECT * FROM purchases WHERE portfolio=? AND purchase=?',
                (portfolio, ident(purchase)), 'unknown_purchase')
    origin = one(db, 'SELECT lot, units FROM lots WHERE portfolio=? AND purchase=? AND parent IS NULL',
                 (portfolio, purchase), 'missing_origin_lot')
    lot_objects = {row['lot']: row for row in balances(db, portfolio, slot) if row['purchase'] == purchase}
    uses = dict(db.execute('SELECT lot, SUM(units) FROM allocations WHERE portfolio=? AND slot=? GROUP BY lot',
                           (portfolio, slot)).fetchall())
    fragments = [dict(lot=key, parent=row['parent'], region=row['region'], family=row['family'], size=row['size'],
                      scope=row['scope'], units=row['available'], assigned=uses.get(key, 0))
                 for key, row in sorted(lot_objects.items())]
    moves = rows(db, 'SELECT x.exchange, x.effective, x.source, x.child, x.units FROM exchange_transfers x '
                 'JOIN lots l ON l.portfolio=x.portfolio AND l.lot=x.child WHERE x.portfolio=? AND l.purchase=? '
                 'ORDER BY x.effective, x.exchange', (portfolio, purchase))
    promises = commitments.purchase_promises(db, portfolio, lot_objects, slot)
    total = sum(fragment['units'] for fragment in fragments)
    expected = origin['units'] if entry['start_slot'] <= slot < entry['end_slot'] else 0
    used = sum(fragment['assigned'] for fragment in fragments)
    delivered = sum(promise['settled_units'] for promise in promises)
    return result('lineage', purchase=purchase, root=origin['lot'], slot=slot, in_term=bool(expected),
                  closed=slot < state['next_slot'], units=total, allocated=used, expected_units=expected,
                  conservation=total == expected, fragments=fragments, exchanges=moves,
                  commitments=promises, committed_units=delivered)
