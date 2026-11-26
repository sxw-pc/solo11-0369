"""Purchased recurring rights and their current or projected usable lot balances."""
from .catalog import offer_row
from .portfolio import MAX_COUNT, MAX_SLOT, opens_at, portfolio_row
from .validation import fields, ident, integer, one, principal, require, result


def lot_row(db, portfolio, lot):
    return one(db, 'SELECT lots.*, catalog_offers.family, catalog_offers.region, catalog_offers.size, '
                   'catalog_offers.matching, sku_shapes.factor FROM lots JOIN catalog_offers USING (portfolio, offer) '
                   'JOIN sku_shapes USING (portfolio, family, size) WHERE portfolio=? AND lot=?',
               (portfolio, ident(lot)), 'unknown_lot')


def lot_exists(db, portfolio, lot):
    return db.execute('SELECT 1 FROM lots WHERE portfolio=? AND lot=?', (portfolio, lot)).fetchone() is not None


def purchase(db, request):
    actor, portfolio, purchase_id, lot, offer, count, start, end, scope, order = fields(
        request, 'actor', 'portfolio', 'purchase', 'lot', 'offer', 'count', 'start', 'end', 'scope', 'order')
    state = portfolio_row(db, portfolio)
    principal(actor, state['purchaser'])
    opens_at(state, start)
    integer(end, start + 1, MAX_SLOT)
    integer(count, 1, MAX_COUNT)
    ident(purchase_id)
    ident(lot)
    ident(order)
    if scope is not None:
        ident(scope)
    commercial = offer_row(db, portfolio, offer)
    require(end - start <= commercial['max_term'], 'purchase_term_too_long')
    require(not lot_exists(db, portfolio, lot), 'lot_exists')
    existing = db.execute('SELECT 1 FROM purchases WHERE portfolio=? AND (purchase=? OR order_reference=?)',
                          (portfolio, purchase_id, order)).fetchone()
    require(existing is None, 'purchase_or_order_exists')
    units = count * commercial['factor']
    db.execute('INSERT INTO purchases VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
               (portfolio, purchase_id, offer, count, start, end, scope, order))
    db.execute('INSERT INTO lots VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)',
               (portfolio, lot, purchase_id, offer, scope, units, start, end))
    return result('purchased', purchase=purchase_id, lot=lot, units=units, start=start, end=end, scope=scope)


def transfers(db, portfolio, lot, slot=None):
    query = 'SELECT COALESCE(SUM(units),0) FROM exchange_transfers WHERE portfolio=? AND source=?'
    if slot is None:
        return db.execute(query, (portfolio, lot)).fetchone()[0]
    return db.execute(query + ' AND effective<=?', (portfolio, lot, slot)).fetchone()[0]


def balances(db, portfolio, slot):
    query = '''
        SELECT lots.*, catalog_offers.family, catalog_offers.region, catalog_offers.size, catalog_offers.matching,
               lots.units - COALESCE((SELECT SUM(x.units) FROM exchange_transfers x
                   WHERE x.portfolio=lots.portfolio AND x.source=lots.lot AND x.effective<=?), 0) AS available
        FROM lots JOIN catalog_offers USING (portfolio, offer)
        WHERE lots.portfolio=? AND lots.starts<=? AND lots.expires>?
        ORDER BY lots.expires, (lots.scope IS NULL), lots.starts, lots.lot
    '''
    return [dict(row) for row in db.execute(query, (slot, portfolio, slot, slot))]
