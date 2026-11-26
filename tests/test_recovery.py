"""Kill a writer between allocation effects and journal commit, then reopen safely."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from commitmatch.allocation import preview
from commitmatch.audit import audit
from commitmatch.service import HANDLERS
from commitmatch.store import connect, projection, submit
from tests.support import Case, covered


ROOT = Path(__file__).resolve().parents[1]


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        parent = self.enterContext(TemporaryDirectory())
        self.path = Path(parent) / 'desk.sqlite'
        with connect(self.path) as db:
            case = Case(db)
            case.prepare()
            case.buy(count=1, end=1)
            case.policy()
            case.corridor(end=1)
            case.propose(effective=0)
            case.record('east', 'alpha', slot=0, offer='east-small', count=4)
            case.record('west', 'beta', slot=0, count=2)
            self.next_slot = preview(db, 'compute', 0)
            self.commands = len(projection(db, 'command_journal'))

    def crash_before_commit(self, action, request):
        program = '''
import json, os, sys
from commitmatch.service import HANDLERS
from commitmatch.store import connect, submit

filename, action, request = sys.argv[1:]
original = HANDLERS[action]
def interrupt(db, request):
    outcome = original(db, request)
    if outcome['status'] == 'rejected':
        sys.exit(61)
    sys.stdout.write(json.dumps(outcome) + '\\n')
    sys.stdout.flush()
    os._exit(99)

with connect(filename) as db:
    submit(db, {action: interrupt}, 'interrupted', action, json.loads(request))
'''
        env = {**os.environ, 'PYTHONPATH': str(ROOT), 'PYTHONNOUSERSITE': '1'}
        process = subprocess.run([sys.executable, '-B', '-c', program, str(self.path), action, json.dumps(request)],
                                 cwd=ROOT, env=env, capture_output=True, text=True, timeout=15)
        self.assertEqual(process.returncode, 99, process.stderr)
        return json.loads(process.stdout)

    def test_abrupt_process_exit_after_writing_coverage_rolls_back_output_and_retirement(self):
        request = dict(actor='alloc', portfolio='compute', slot=0, expected_policy=1)
        interrupted = self.crash_before_commit('allocate', request)
        self.assertEqual(interrupted['status'], 'slot_allocated')
        self.assertEqual(interrupted['retiring'][0]['used_on_last_slot'], 2)
        with connect(self.path) as db:
            self.assertEqual(len(projection(db, 'command_journal')), self.commands)
            for table in ('allocation_runs', 'coverage', 'allocations', 'lot_retirements'):
                self.assertEqual(projection(db, table), [], table)
            self.assertEqual(preview(db, 'compute', 0), self.next_slot)
            committed = submit(db, HANDLERS, 'interrupted', 'allocate', request)
            self.assertEqual(committed, interrupted)
            self.assertEqual(covered(committed), {'east': 0, 'west': 2})
        with connect(self.path, readonly=True) as db:
            self.assertTrue(audit(db, HANDLERS)['verified'])

    def test_abrupt_process_exit_after_transfer_rolls_back_child_and_parent_debit(self):
        request = dict(actor='approve', portfolio='compute', exchange='move', child='east', authorization='approved')
        interrupted = self.crash_before_commit('approve-exchange', request)
        self.assertEqual(interrupted['status'], 'exchange_approved')
        with connect(self.path) as db:
            self.assertEqual(len(projection(db, 'command_journal')), self.commands)
            self.assertEqual([row['lot'] for row in projection(db, 'lots')], ['root'])
            self.assertEqual(projection(db, 'exchange_transfers'), [])
            self.assertEqual(projection(db, 'exchange_requests')[0]['state'], 'pending')
            self.assertEqual(preview(db, 'compute', 0), self.next_slot)
            committed = submit(db, HANDLERS, 'interrupted', 'approve-exchange', request)
            self.assertEqual(committed, interrupted)
            after = preview(db, 'compute', 0)
            self.assertEqual(covered(after), {'east': 4, 'west': 0})
            self.assertTrue(audit(db, HANDLERS)['verified'])
