"""Atomic close of an open usage slot using the authorized policy and evidence version."""
from .planning import plan
from .policies import at_slot
from .portfolio import opens_at, portfolio_row
from .store import encode
from .validation import fields, integer, principal, require, result


def target(db, portfolio, slot, state=None):
    state = state if state is not None else portfolio_row(db, portfolio)
    opens_at(state, slot)
    require(slot == state['next_slot'], 'allocation_frontier_gap', next_slot=state['next_slot'])
    policy = at_slot(db, portfolio, slot)
    require(policy is not None, 'no_authorized_allocation_policy')
    return policy


def preview(db, portfolio, slot):
    return result('preview', **plan(db, portfolio, slot, target(db, portfolio, slot)))


def save(db, portfolio, slot, record):
    db.execute('INSERT INTO allocation_runs VALUES (?, ?, ?, ?, ?, ?, ?)',
               (portfolio, slot, record['policy'], record['fingerprint'], record['covered'],
                record['uncovered'], record['available']))
    db.executemany('INSERT INTO coverage VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                   [(portfolio, slot, r['usage'], r['revision'], r['demanded'], r['covered'], r['reason'],
                     r['committed']) for r in record['coverage']])
    db.executemany('INSERT INTO allocations VALUES (?, ?, ?, ?, ?)',
                   [(portfolio, slot, r['usage'], r['lot'], r['units']) for r in record['allocations']])
    db.executemany('INSERT INTO commitment_settlements VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                   [(portfolio, slot, r['commitment'], r['tenant'], r['promised'], r['covered'], r['released'],
                     encode(r['allocations'])) for r in record['commitments']])
    db.executemany('INSERT INTO lot_retirements VALUES (?, ?, ?, ?, ?)',
                   [(portfolio, r['lot'], slot, r['remaining_capacity'], r['used_on_last_slot'])
                    for r in record['retiring']])
    db.execute('UPDATE portfolios SET next_slot=? WHERE portfolio=?', (slot + 1, portfolio))


def finalize(db, request, guarded):
    parameters = ('actor', 'portfolio', 'slot', 'expected_policy')
    if guarded:
        actor, portfolio, slot, expected, fingerprint = fields(request, *parameters, 'fingerprint')
    else:
        actor, portfolio, slot, expected = fields(request, *parameters)
    state = portfolio_row(db, portfolio)
    principal(actor, state['allocator'])
    policy = target(db, portfolio, slot, state)
    require(integer(expected, 1) == policy['revision'], 'stale_allocation_policy', revision=policy['revision'])
    decision = plan(db, portfolio, slot, policy)
    if guarded:
        require(fingerprint == decision['fingerprint'], 'allocation_preview_changed')
    save(db, portfolio, slot, decision)
    return result('slot_allocated', next_slot=slot + 1, **decision)


def allocate(db, request):
    return finalize(db, request, guarded=False)


def allocate_guarded(db, request):
    return finalize(db, request, guarded=True)
