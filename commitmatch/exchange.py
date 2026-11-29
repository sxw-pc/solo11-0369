"""Size and region exchange from a fixed purchased lot into a term-bound child."""
from . import commitments
from .catalog import offer_row
from .portfolio import MAX_COUNT, MAX_SLOT, MAX_UNITS, opens_at, portfolio_row
from .purchases import lot_exists, lot_row, transfers
from .validation import fields, ident, integer, one, principal, require, result


def corridor(db, request):
    actor, portfolio, key, family, source, target, start, end, limit = fields(
        request, 'actor', 'portfolio', 'corridor', 'family', 'source_region', 'target_region', 'start', 'end', 'limit')
    state = portfolio_row(db, portfolio)
    principal(actor, state['catalog_owner'])
    for value in (key, family, source, target):
        ident(value)
    require(source != target, 'corridor_must_change_region')
    opens_at(state, start)
    integer(end, start + 1, MAX_SLOT)
    integer(limit, 1, MAX_UNITS)
    require(db.execute('SELECT 1 FROM exchange_corridors WHERE portfolio=? AND corridor=?',
                       (portfolio, key)).fetchone() is None, 'corridor_exists')
    db.execute('INSERT INTO exchange_corridors VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
               (portfolio, key, family, source, target, start, end, limit))
    return result('corridor_opened', corridor=key, region_pair=[source, target], start=start, end=end)


def business_exchange(db, portfolio, source, target, source_count, target_count, effective, corridor_key):
    require(source['starts'] <= effective < source['expires'], 'exchange_outside_lot_term')
    require(source['family'] == target['family'], 'exchange_family_change')
    require(source['matching'] == target['matching'], 'exchange_matching_mode_change')
    require((source['region'], source['size']) != (target['region'], target['size']), 'exchange_no_shape_or_region_change')
    units = integer(source_count, 1, MAX_COUNT) * source['factor']
    converted = integer(target_count, 1, MAX_COUNT) * target['factor']
    require(units == converted, 'exchange_units_not_conserved', debit=units, credit=converted)
    require(source['expires'] - effective <= target['max_term'], 'exchange_target_term_too_long')
    if source['region'] == target['region']:
        require(corridor_key is None, 'corridor_for_same_region')
    else:
        require(corridor_key is not None, 'region_corridor_required')
        row = one(db, 'SELECT * FROM exchange_corridors WHERE portfolio=? AND corridor=?',
                  (portfolio, ident(corridor_key)), 'unknown_corridor')
        require((row['family'], row['source_region'], row['target_region']) ==
                (source['family'], source['region'], target['region']), 'corridor_direction_or_family')
        require(row['starts'] <= effective < row['expires'], 'corridor_outside_window')
        require(units <= row['limit_units'], 'corridor_capacity_exceeded', limit=row['limit_units'])
    return units


def propose(db, request):
    actor, portfolio, exchange, source_id, target_offer, count, target_count, effective, corridor_key, evidence = fields(
        request, 'actor', 'portfolio', 'exchange', 'source', 'target_offer', 'source_count', 'target_count',
        'effective', 'corridor', 'evidence')
    state = portfolio_row(db, portfolio)
    principal(actor, state['purchaser'])
    ident(exchange)
    ident(evidence)
    opens_at(state, effective)
    source, target = lot_row(db, portfolio, source_id), offer_row(db, portfolio, target_offer)
    units = business_exchange(db, portfolio, source, target, count, target_count, effective, corridor_key)
    require(units <= source['units'] - transfers(db, portfolio, source_id), 'source_capacity_unavailable')
    require(db.execute('SELECT 1 FROM exchange_requests WHERE portfolio=? AND exchange=?',
                       (portfolio, exchange)).fetchone() is None, 'exchange_exists')
    db.execute("INSERT INTO exchange_requests VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')",
               (portfolio, exchange, source_id, target_offer, count, target_count, units, effective, corridor_key, evidence))
    return result('exchange_proposed', exchange=exchange, units=units, effective=effective)


def pending(db, portfolio, exchange):
    proposal = one(db, 'SELECT * FROM exchange_requests WHERE portfolio=? AND exchange=?',
                   (portfolio, ident(exchange)), 'unknown_exchange')
    require(proposal['state'] == 'pending', 'exchange_not_pending', state=proposal['state'])
    return proposal


def approve(db, request):
    actor, portfolio, exchange, child, authorization = fields(
        request, 'actor', 'portfolio', 'exchange', 'child', 'authorization')
    state = portfolio_row(db, portfolio)
    principal(actor, state['exchange_approver'])
    return accept(db, state, exchange, child, ident(authorization))


def accept(db, state, exchange, child, authorization):
    portfolio = state['portfolio']
    ident(child)
    proposal = pending(db, portfolio, exchange)
    opens_at(state, proposal['effective'])
    require(not lot_exists(db, portfolio, child), 'lot_exists')
    source = lot_row(db, portfolio, proposal['source'])
    free = source['units'] - transfers(db, portfolio, source['lot'])
    require(proposal['units'] <= free, 'source_capacity_unavailable', uncommitted=free)
    db.execute('INSERT INTO lots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
               (portfolio, child, source['purchase'], proposal['target_offer'], source['scope'],
                proposal['units'], proposal['effective'], source['expires'], source['lot']))
    db.execute('INSERT INTO exchange_transfers VALUES (?, ?, ?, ?, ?, ?, ?)',
               (portfolio, exchange, source['lot'], child, proposal['units'], proposal['effective'], authorization))
    commitments.guard_exchange(db, portfolio, proposal['effective'])
    db.execute("UPDATE exchange_requests SET state='approved' WHERE portfolio=? AND exchange=?", (portfolio, exchange))
    return result('exchange_approved', exchange=exchange, child=child, units=proposal['units'],
                  effective=proposal['effective'], expires=source['expires'], uncommitted=free - proposal['units'])


def cancel(db, request):
    actor, portfolio, exchange, reason = fields(request, 'actor', 'portfolio', 'exchange', 'reason')
    principal(actor, portfolio_row(db, portfolio)['purchaser'])
    pending(db, portfolio, exchange)
    db.execute("UPDATE exchange_requests SET state='cancelled' WHERE portfolio=? AND exchange=?", (portfolio, exchange))
    return result('exchange_cancelled', exchange=exchange, reason=ident(reason))

