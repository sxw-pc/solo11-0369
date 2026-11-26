"""Tenant-scoped metering and replaceable pre-close evidence."""
from .catalog import offer_row
from .portfolio import MAX_COUNT, ROLES, opens_at, portfolio_row
from .validation import fields, ident, integer, one, principal, require, result


def meter(db, portfolio, tenant):
    return one(db, 'SELECT * FROM usage_meters WHERE portfolio=? AND tenant=?',
               (portfolio, ident(tenant)), 'unknown_meter')


def enroll(db, request):
    actor, portfolio, tenant, reporter = fields(request, 'actor', 'portfolio', 'tenant', 'reporter')
    state = portfolio_row(db, portfolio)
    principal(actor, state['meter_owner'])
    ident(tenant)
    ident(reporter)
    require(reporter not in [state[role] for role in ROLES], 'meter_reporter_not_independent')
    exists = db.execute('SELECT 1 FROM usage_meters WHERE portfolio=? AND (tenant=? OR reporter=?)',
                        (portfolio, tenant, reporter)).fetchone()
    require(exists is None, 'meter_or_reporter_exists')
    db.execute('INSERT INTO usage_meters VALUES (?, ?, ?)', (portfolio, tenant, reporter))
    return result('meter_enrolled', tenant=tenant)


def current(db, portfolio, usage_id):
    return db.execute('SELECT r.* FROM usage_heads h JOIN usage_revisions r USING (portfolio, usage, revision) '
                      'WHERE h.portfolio=? AND h.usage=?', (portfolio, usage_id)).fetchone()


def append(db, portfolio, usage_id, revision, slot, tenant, offer, count, evidence):
    db.execute('INSERT INTO usage_revisions VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
               (portfolio, usage_id, revision, slot, tenant, offer, count, evidence))
    db.execute('INSERT INTO usage_heads VALUES (?, ?, ?, ?) ON CONFLICT(portfolio, usage) DO UPDATE SET '
               'revision=excluded.revision', (portfolio, usage_id, revision, slot))


def record(db, request):
    actor, portfolio, usage_id, expected, slot, tenant, offer, count, evidence = fields(
        request, 'actor', 'portfolio', 'usage', 'expected_revision', 'slot', 'tenant', 'offer', 'count', 'evidence')
    state = portfolio_row(db, portfolio)
    principal(actor, meter(db, portfolio, tenant)['reporter'])
    opens_at(state, slot)
    ident(usage_id)
    ident(evidence)
    integer(count, 1, MAX_COUNT)
    sku = offer_row(db, portfolio, offer)
    old = current(db, portfolio, usage_id)
    revision = old['revision'] if old else 0
    require(integer(expected) == revision, 'stale_usage_revision', revision=revision)
    if old:
        require((old['tenant'], old['slot']) == (tenant, slot), 'usage_identity_scope_conflict')
    append(db, portfolio, usage_id, revision + 1, slot, tenant, offer, count, evidence)
    return result('usage_recorded', usage=usage_id, revision=revision + 1, units=sku['factor'] * count)


def void(db, request):
    actor, portfolio, usage_id, expected, evidence = fields(
        request, 'actor', 'portfolio', 'usage', 'expected_revision', 'evidence')
    state = portfolio_row(db, portfolio)
    old = current(db, portfolio, ident(usage_id))
    require(old is not None, 'unknown_usage')
    principal(actor, meter(db, portfolio, old['tenant'])['reporter'])
    opens_at(state, old['slot'])
    require(integer(expected, 1) == old['revision'], 'stale_usage_revision', revision=old['revision'])
    require(old['count'] > 0, 'usage_already_void')
    append(db, portfolio, usage_id, expected + 1, old['slot'], old['tenant'], old['offer'], 0, ident(evidence))
    return result('usage_voided', usage=usage_id, revision=expected + 1)


def slot_usage(db, portfolio, slot):
    query = '''
        SELECT u.*, c.family, c.region, c.size, s.factor * u.count AS units
        FROM usage_heads h JOIN usage_revisions u USING (portfolio, usage, revision)
        JOIN catalog_offers c USING (portfolio, offer) JOIN sku_shapes s USING (portfolio, family, size)
        WHERE u.portfolio=? AND h.slot=? ORDER BY u.usage
    '''
    return [dict(row) for row in db.execute(query, (portfolio, slot))]
