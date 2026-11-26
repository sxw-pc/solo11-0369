"""Real separate SQLite writers contend for the same commitments and slot."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest

from commitmatch.allocation import preview
from commitmatch.audit import audit
from commitmatch.service import HANDLERS
from commitmatch.store import connect, submit
from tests.support import Case, covered


def concurrently(path, commands):
    barrier = threading.Barrier(len(commands), timeout=10)

    def issue(index):
        request_id, action, payload = commands[index]
        with connect(path) as db:
            barrier.wait()
            return submit(db, HANDLERS, request_id, action, {'portfolio': 'compute', **payload})

    with ThreadPoolExecutor(max_workers=len(commands)) as workers:
        return list(workers.map(issue, range(len(commands))))


class ConcurrencyTests(unittest.TestCase):
    def test_concurrent_exchange_approvals_cannot_debit_the_same_future_capacity(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'exchange.sqlite'
            with connect(path) as db:
                c = Case(db)
                c.prepare()
                c.buy(count=1)
                c.corridor()
                c.propose(exchange='a')
                c.propose(exchange='b')
            requests = [(f'approve:{name}', 'approve-exchange',
                         dict(actor='approve', exchange=name, child='lot:' + name, authorization='signed'))
                        for name in ('a', 'b')]
            outcomes = concurrently(path, requests)
            self.assertEqual({outcome['status'] for outcome in outcomes}, {'exchange_approved', 'rejected'})
            self.assertEqual(next(outcome['code'] for outcome in outcomes if outcome['status'] == 'rejected'),
                             'source_capacity_unavailable')
            with connect(path, readonly=True) as db:
                self.assertEqual(db.execute('SELECT SUM(units) FROM exchange_transfers').fetchone()[0], 4)
                self.assertTrue(audit(db, HANDLERS)['verified'])

    def test_concurrent_slot_closes_have_one_winner_and_one_financial_effect(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'close.sqlite'
            with connect(path) as db:
                c = Case(db)
                c.prepare()
                c.buy()
                c.policy()
                c.record('small', 'alpha', count=3)
            request = dict(actor='alloc', slot=0, expected_policy=1)
            outcomes = concurrently(path, [(label, 'allocate', request) for label in ('left', 'right')])
            winner = next(result for result in outcomes if result['status'] == 'slot_allocated')
            loser = next(result for result in outcomes if result['status'] == 'rejected')
            self.assertEqual(covered(winner), {'small': 3})
            self.assertEqual(loser['code'], 'slot_already_finalized')
            with connect(path, readonly=True) as db:
                self.assertEqual(db.execute('SELECT SUM(units) FROM allocations').fetchone()[0], 3)
                self.assertEqual(db.execute('SELECT next_slot FROM portfolios').fetchone()[0], 1)
                self.assertTrue(audit(db, HANDLERS)['verified'])

    def test_usage_correction_and_guarded_close_have_consistent_race_outcomes(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'meter.sqlite'
            with connect(path) as db:
                c = Case(db)
                c.prepare()
                c.buy()
                c.policy()
                c.record('meter', 'alpha', count=2)
                guard = preview(db, 'compute', 0)['fingerprint']
            update = dict(actor='report:alpha', usage='meter', expected_revision=1, slot=0, tenant='alpha',
                          offer='west-small', count=7, evidence='corrected')
            close = dict(actor='alloc', slot=0, expected_policy=1, fingerprint=guard)
            revised, closed = concurrently(path, [('change', 'record-usage', update), ('close', 'allocate-guarded', close)])
            with connect(path) as db:
                if revised['status'] == 'usage_recorded':
                    self.assertEqual(closed['code'], 'allocation_preview_changed')
                    self.assertEqual(db.execute('SELECT COUNT(*) FROM allocations').fetchone()[0], 0)
                    checked = preview(db, 'compute', 0)
                    final = submit(db, HANDLERS, 'retry', 'allocate-guarded',
                                   close | {'portfolio': 'compute', 'fingerprint': checked['fingerprint']})
                    self.assertEqual(covered(final), {'meter': 7})
                else:
                    self.assertEqual(revised['code'], 'slot_already_finalized')
                    self.assertEqual(covered(closed), {'meter': 2})
                self.assertTrue(audit(db, HANDLERS)['verified'])
