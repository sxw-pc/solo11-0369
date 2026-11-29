"""Cross-slot coverage promises over purchased lots, signed by an independent authority.

A commitment names a tenant, the offer its usage will report against, a per-slot unit
amount, and a contiguous half-open slot span.  It also persists the guarantee contract
the exchange approver relies on:

``fixed``
    Only the rights named at issue time -- and their exchange descendants -- may settle
    the promise.  An exchange that leaves them unable to carry a covered slot is refused.

``substitutable``
    The promised coverage may be re-found in any eligible right of the offer's region.
    An exchange is allowed only when the remaining eligible rights can still settle the
    promise in every covered slot from the exchange onwards.

Issue checks the whole promise against every existing commitment, using per-slot lot
balances that already include signed-but-not-yet-effective exchanges.  If any slot cannot
carry every promise at once the whole commitment is refused and nothing is written.  At
settlement the promise is granted first, only to demand that was actually reported; the
shortfall is released in that slot and never carried forward, and the signed policy then
allocates the residual.
"""
import json

from .catalog import offer_row
from .flow import Matching
from .portfolio import MAX_SLOT, MAX_UNITS, opens_at, portfolio_row
from .purchases import balances, lot_row
from .usage import meter
from .validation import Rejected, choice, fields, ident, integer, principal, require, result

GUARANTEES = ('fixed', 'substitutable')


def _right_fits(lot, offer, tenant):
    return (lot['family'] == offer['family'] and lot['region'] == offer['region']
            and (lot['scope'] is None or lot['scope'] == tenant)
            and (lot['matching'] == 'normalized' or lot['size'] == offer['size']))


def _ancestry(available, roots):
    """Named roots plus every available lot whose exchange ancestry reaches one.

    Order follows ``balances`` (earlier expiry, scoped, earlier start, stable ID) so the
    choice of settling lot is reproducible.
    """
    marked = {root for root in roots if root in available}
    for key, row in available.items():
        parent, seen = row['parent'], {key}
        while parent is not None and parent not in seen:
            if parent in roots:
                marked.add(key)
                break
            seen.add(parent)
            parent = available[parent]['parent'] if parent in available else None
    return marked


def stored(db, portfolio, commitment):
    row = db.execute('SELECT * FROM coverage_commitments WHERE portfolio=? AND commitment=?',
                     (portfolio, ident(commitment))).fetchone()
    if row is None:
        return None
    return {
        'commitment': row['commitment'],
        'tenant': row['tenant'],
        'offer_id': row['offer'],
        'offer': offer_row(db, portfolio, row['offer']),
        'units': row['units'],
        'start': row['start_slot'],
        'end': row['end_slot'],
        'guarantee': row['guarantee'],
        'sources': tuple(json.loads(row['sources'])),
        'order': row['order_reference'],
        'authorization': row['authorization'],
    }


def stored_rows(db, portfolio, slot=None):
    query = 'SELECT commitment FROM coverage_commitments WHERE portfolio=?'
    args = [portfolio]
    if slot is not None:
        query += ' AND start_slot<=? AND end_slot>?'
        args.extend((slot, slot))
    query += ' ORDER BY start_slot, commitment'
    return [stored(db, portfolio, row['commitment']) for row in db.execute(query, args)]


def eligible_pool(db, portfolio, promise, slot):
    """Lots permitted to settle ``promise`` in ``slot``, with positive availability."""
    available = {row['lot']: row for row in balances(db, portfolio, slot)}
    if promise['guarantee'] == 'fixed':
        keys = _ancestry(available, set(promise['sources']))
        candidates = [row for key, row in available.items() if key in keys]
    else:
        candidates = list(available.values())
    return [row for row in candidates
            if row['available'] > 0 and _right_fits(row, promise['offer'], promise['tenant'])]


def demands_for_slot(db, portfolio, slot, extra=None):
    """One demand per commitment active in ``slot``, optionally with one prospect."""
    promises = [dict(commitment=promise['commitment'], units=promise['units'], tenant=promise['tenant'],
                     offer=promise['offer'], offer_id=promise['offer_id'], guarantee=promise['guarantee'],
                     sources=promise['sources'])
                for promise in stored_rows(db, portfolio, slot)]
    if extra is not None:
        promises.append(extra)
    return promises


def slot_supported(db, portfolio, slot, extra=None):
    """Whether the rights in ``slot`` can settle every commitment covering it at once.

    ``extra`` adds one prospective commitment for a dry-run before it is persisted.
    Returns ``(supported, shortfall)`` where shortfall maps commitments to missing units.
    """
    promises = demands_for_slot(db, portfolio, slot, extra)
    if not promises:
        return True, None
    lot_limits = {row['lot']: row['available'] for row in balances(db, portfolio, slot) if row['available'] > 0}
    limits = {entry['commitment']: entry['units'] for entry in promises}
    eligible = {entry['commitment']: [row['lot'] for row in eligible_pool(db, portfolio, entry, slot)]
                for entry in promises}
    matching = Matching(limits, lot_limits, eligible)
    for entry in promises:
        matching.cover(entry['commitment'])
    shortfall = {key: limits[key] - matching.received[key]
                 for key in sorted(limits) if matching.received[key] < limits[key]}
    return (not shortfall), (shortfall or None)


def span_supported(db, portfolio, start, end):
    """Check a slot span; a refusal names the first unsupported slot and its shortfall."""
    for slot in range(start, end):
        supported, shortfall = slot_supported(db, portfolio, slot)
        if not supported:
            return False, {'slot': slot, 'shortfall': shortfall}
    return True, None


def guard_exchange(db, portfolio, effective):
    """Refuse an already-written transfer when it un-backs a commitment it reaches."""
    horizon = db.execute('SELECT MIN(start_slot) AS low, MAX(end_slot) AS high FROM coverage_commitments '
                         'WHERE portfolio=? AND end_slot>?', (portfolio, effective)).fetchone()
    if horizon['high'] is None:
        return
    supported, detail = span_supported(db, portfolio, max(effective, horizon['low']), horizon['high'])
    if not supported:
        raise Rejected('commitment_coverage_unavailable', **detail)


def issue(db, request):
    actor, portfolio, commitment, tenant, offer_id, units, start, end, guarantee, sources, order, \
        authorization, evidence = fields(
            request, 'actor', 'portfolio', 'commitment', 'tenant', 'offer', 'units', 'start', 'end',
            'guarantee', 'sources', 'order', 'authorization', 'evidence')
    state = portfolio_row(db, portfolio)
    principal(actor, state['policy_owner'])
    for name in (commitment, tenant, order, authorization, evidence):
        ident(name)
    guarantee = choice(guarantee, *GUARANTEES)
    integer(units, 1, MAX_UNITS)
    opens_at(state, start)
    integer(end, start + 1, MAX_SLOT)
    meter(db, portfolio, tenant)
    offer = offer_row(db, portfolio, offer_id)
    require(isinstance(sources, list) and sources, 'commitment_sources_required')
    roots = [ident(source) for source in sources]
    require(len(set(roots)) == len(roots), 'duplicate_commitment_source')
    require(db.execute('SELECT 1 FROM coverage_commitments WHERE portfolio=? AND commitment=?',
                       (portfolio, commitment)).fetchone() is None, 'commitment_exists')
    require(db.execute('SELECT 1 FROM coverage_commitments WHERE portfolio=? AND '
                       '(order_reference=? OR authorization=?)',
                       (portfolio, order, authorization)).fetchone() is None,
            'commitment_order_or_authorization_exists')
    for source in roots:
        row = lot_row(db, portfolio, source)
        require(row['starts'] <= start and row['expires'] >= end, 'commitment_source_outside_term', source=source)
        require(_right_fits(row, offer, tenant), 'commitment_source_not_eligible', source=source)
    prospect = {'commitment': commitment, 'units': units, 'tenant': tenant, 'offer': offer,
                'offer_id': offer_id, 'guarantee': guarantee, 'sources': tuple(roots)}
    for slot in range(start, end):
        supported, shortfall = slot_supported(db, portfolio, slot, prospect)
        if not supported:
            raise Rejected('commitment_slots_unsupported', slot=slot, shortfall=shortfall)
    db.execute('INSERT INTO coverage_commitments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
               (portfolio, commitment, tenant, offer_id, units, start, end, guarantee,
                json.dumps(roots, sort_keys=True), order, authorization, evidence))
    return result('commitment_issued', commitment=commitment, tenant=tenant, units=units,
                  start=start, end=end, guarantee=guarantee, sources=roots)


def purchase_promises(db, portfolio, lots, slot):
    """Commitments naming any lot of a purchase, with settlement evidence before ``slot``."""
    out = []
    for row in db.execute('SELECT commitment, tenant, units, start_slot, end_slot, guarantee, sources '
                          'FROM coverage_commitments WHERE portfolio=? ORDER BY start_slot, commitment',
                          (portfolio,)):
        named = set(json.loads(row['sources']))
        if not named & set(lots):
            continue
        settled = db.execute('SELECT COALESCE(SUM(covered),0), COALESCE(SUM(released),0) '
                             'FROM commitment_settlements WHERE portfolio=? AND commitment=? AND slot<?',
                             (portfolio, row['commitment'], slot)).fetchone()
        out.append(dict(commitment=row['commitment'], tenant=row['tenant'], units=row['units'],
                        start=row['start_slot'], end=row['end_slot'], guarantee=row['guarantee'],
                        sources=sorted(named), settled_units=settled[0], released_units=settled[1]))
    return out
