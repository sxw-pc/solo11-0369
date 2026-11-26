"""Immutable normalization factors and commercial commitment offerings."""
from .portfolio import portfolio_row
from .validation import choice, fields, ident, integer, one, principal, require, result

MAX_FACTOR = 1000
MAX_TERM = 10000


def shape_row(db, portfolio, family, size):
    return one(db, 'SELECT * FROM sku_shapes WHERE portfolio=? AND family=? AND size=?',
               (portfolio, ident(family), ident(size)), 'unknown_shape')


def offer_row(db, portfolio, offer):
    return one(db, 'SELECT * FROM catalog_offers JOIN sku_shapes USING (portfolio, family, size) '
               'WHERE portfolio=? AND offer=?', (portfolio, ident(offer)), 'unknown_offer')


def shape(db, request):
    actor, portfolio, family, size, factor = fields(request, 'actor', 'portfolio', 'family', 'size', 'factor')
    principal(actor, portfolio_row(db, portfolio)['catalog_owner'])
    ident(family)
    ident(size)
    integer(factor, 1, MAX_FACTOR)
    require(db.execute('SELECT 1 FROM sku_shapes WHERE portfolio=? AND family=? AND size=?',
                       (portfolio, family, size)).fetchone() is None, 'shape_already_defined')
    db.execute('INSERT INTO sku_shapes VALUES (?, ?, ?, ?)', (portfolio, family, size, factor))
    return result('shape_defined', family=family, size=size, factor=factor)


def publish(db, request):
    actor, portfolio, offer, family, size, region, matching, max_term = fields(
        request, 'actor', 'portfolio', 'offer', 'family', 'size', 'region', 'matching', 'max_term')
    principal(actor, portfolio_row(db, portfolio)['catalog_owner'])
    ident(offer)
    ident(region)
    choice(matching, 'exact', 'normalized')
    integer(max_term, 1, MAX_TERM)
    sku = shape_row(db, portfolio, family, size)
    require(db.execute('SELECT 1 FROM catalog_offers WHERE portfolio=? AND offer=?', (portfolio, offer)).fetchone()
            is None, 'offer_already_exists')
    db.execute('INSERT INTO catalog_offers VALUES (?, ?, ?, ?, ?, ?, ?)',
               (portfolio, offer, family, size, region, matching, max_term))
    return result('offer_published', offer=offer, family=family, size=size, region=region, factor=sku['factor'])
