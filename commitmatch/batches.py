"""Approve a bundle of interdependent exchanges under one atomic authorization."""
from .exchange import accept
from .portfolio import portfolio_row
from .validation import Rejected, fields, ident, principal, require, result

MAX_BATCH = 64


def approve_batch(db, request):
    actor, portfolio, batch, authorization, entries = fields(
        request, 'actor', 'portfolio', 'batch', 'authorization', 'entries')
    state = portfolio_row(db, portfolio)
    principal(actor, state['exchange_approver'])
    ident(batch)
    ident(authorization)
    require(isinstance(entries, list) and 2 <= len(entries) <= MAX_BATCH, 'invalid_exchange_batch_size')
    require(db.execute('SELECT 1 FROM exchange_batches WHERE portfolio=? AND batch=?',
                       (portfolio, batch)).fetchone() is None, 'exchange_batch_exists')
    members = [tuple(map(ident, fields(entry, 'exchange', 'child'))) for entry in entries]
    require(len({exchange for exchange, _ in members}) == len(members), 'duplicate_batch_exchange')
    require(len({child for _, child in members}) == len(members), 'duplicate_batch_child')
    completed = []
    for exchange, child in members:
        try:
            completed.append(accept(db, state, exchange, child, authorization))
        except Rejected as failure:
            raise Rejected('exchange_batch_blocked', exchange=exchange, cause=failure.result) from failure
    total = sum(item['units'] for item in completed)
    db.execute('INSERT INTO exchange_batches VALUES (?, ?, ?, ?)', (portfolio, batch, authorization, total))
    db.executemany('INSERT INTO exchange_batch_members VALUES (?, ?, ?, ?)',
                   [(portfolio, batch, ordinal, exchange) for ordinal, (exchange, _) in enumerate(members, 1)])
    return result('exchange_batch_approved', batch=batch, units=total, members=completed)
