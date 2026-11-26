"""The isolated demo supports each independent original-evidence probe."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from commitmatch.audit import audit
from commitmatch.demo import demo
from commitmatch.lineage import lineage
from commitmatch.service import HANDLERS
from commitmatch.store import connect, initialize, snapshot


class AuditTests(unittest.TestCase):
    def test_rebuild_from_empty_keeps_original_db_bytes_and_outputs(self):
        with TemporaryDirectory() as directory:
            location = Path(directory) / 'offline.sqlite'
            with connect(location) as db:
                initialize(db)
                report = demo(db)
                self.assertEqual(demo(db), report)
                projections = snapshot(db)
            image = location.read_bytes()
            with connect(location, readonly=True) as db:
                result = audit(db, HANDLERS)
                self.assertTrue(result['verified'])
                self.assertEqual(result['commands'], len(report))
                self.assertTrue({'purchases', 'exchange_transfers', 'allocations', 'lot_retirements'} <=
                                set(result['compared_business_tables']))
                self.assertEqual(snapshot(db), projections)
                self.assertTrue(lineage(db, 'compute', 'order-a', 5)['conservation'])
            self.assertEqual(location.read_bytes(), image)

    def test_detect_original_and_derived_evidence_tampering(self):
        scenarios = [
            ('DELETE FROM lots', 'projection', 'lots'),
            ('DELETE FROM exchange_requests', 'projection', 'exchange_requests'),
            ('DELETE FROM coverage', 'projection', 'coverage'),
            ('DELETE FROM lot_retirements', 'projection', 'lot_retirements'),
            ('DELETE FROM command_journal WHERE sequence=1', 'sequence_gap', None),
            ('DELETE FROM command_journal WHERE sequence=(SELECT MAX(sequence) FROM command_journal)',
             'projection', 'journal_head'),
            ('''UPDATE command_journal SET outcome='{"status":"tampered"}' WHERE sequence=8''',
             'original_outcome', None),
        ]
        for mutation, kind, table in scenarios:
            with self.subTest(mutation=mutation), connect(':memory:') as db:
                initialize(db)
                demo(db)
                db.execute('PRAGMA foreign_keys = OFF')
                db.execute(mutation)
                report = audit(db, HANDLERS)
                self.assertFalse(report['verified'])
                self.assertIn((kind, table), {(row['kind'], row.get('table')) for row in report['differences']})
