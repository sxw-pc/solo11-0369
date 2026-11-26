"""Scope, region, product shape and diagnostic evidence for commitment coverage."""

def fits(lot, usage):
    return (lot['family'] == usage['family'] and lot['region'] == usage['region']
            and (lot['scope'] is None or lot['scope'] == usage['tenant'])
            and (lot['matching'] == 'normalized' or lot['size'] == usage['size']))


def eligibility(usage, lots):
    matching = [lot for lot in lots if fits(lot, usage)]
    available = [lot['lot'] for lot in matching if lot['available'] > 0]
    return available, bool(matching)


def had_expired_right(db, portfolio, usage):
    query = '''
        SELECT 1 FROM lot_retirements r JOIN lots l USING (portfolio, lot)
        JOIN catalog_offers c USING (portfolio, offer)
        WHERE r.portfolio=? AND r.remaining_capacity>0 AND r.last_slot<?
          AND c.family=? AND c.region=? AND (l.scope IS NULL OR l.scope=?)
          AND (c.matching='normalized' OR c.size=?) LIMIT 1
    '''
    args = (portfolio, usage['slot'], usage['family'], usage['region'], usage['tenant'], usage['size'])
    return db.execute(query, args).fetchone() is not None


def reason(db, portfolio, demand, received, available, matching):
    if demand['units'] == 0:
        return 'voided'
    if received == demand['units']:
        return 'covered'
    if received:
        return 'partially_covered'
    if available:
        return 'eligible_capacity_exhausted'
    if matching:
        return 'matching_capacity_exchanged'
    if had_expired_right(db, portfolio, demand):
        return 'matching_capacity_expired'
    return 'no_eligible_commitment'
