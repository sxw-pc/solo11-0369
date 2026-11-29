"""Cross-slot coverage commitments over purchased western capacity.

Every case builds its own portfolio through the same command path as the CLI and then
reads the persisted state: coverage rows, commitment settlements, lot fragments and the
replayed audit.  Slot 0 is closed before the promise is signed, so later cross-region
exchanges and other tenants' readings keep arriving against an already-finalized slot.
"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from commitmatch.audit import audit
from commitmatch.lineage import lineage
from commitmatch.service import HANDLERS
from commitmatch.store import connect, projection
from tests.support import Case, InMemory, covered


class CommitmentCase(Case):
    """Western ordinary matching rights; an authorized eastern corridor."""

    def __init__(self, db, batches=('A', 'B')):
        super().__init__(db)
        self.register(first_slot=0)
        self.shape('small', 1)
        self.shape('large', 4)
        self.offer('west-small', 'small', 'west')
        self.offer('east-small', 'small', 'east')
        for tenant in ('alpha', 'beta'):
            self.enroll(tenant)
        self.corridor(start=0, end=3, limit=8)
        self.policy(effective=0, priorities=['beta', 'alpha'])
        for batch in batches:
            self.buy(purchase='batch-' + batch.lower(), lot=batch, offer='west-small', count=4,
                     start=0, end=3, order='receipt-' + batch.lower())

    def close_first_slot(self):
        self.record('slot0', 'alpha', slot=0, count=4, offer='west-small')
        closed = self.allocate(0)
        assert covered(closed) == {'slot0': 4}, closed
        assert closed['allocations'] == [{'usage': 'slot0', 'lot': 'A', 'units': 4}], closed
        return closed

    def issue(self, **changes):
        data = dict(actor='policy', commitment='cover-alpha', tenant='alpha', offer='west-small', units=4,
                    start=1, end=3, guarantee='fixed', sources=['A', 'B'], order='promise-a',
                    authorization='coverage-signoff', evidence='coverage-evidence')
        return self.call('issue-coverage', **(data | changes))

    def report_both(self, slot):
        for tenant in ('alpha', 'beta'):
            self.record(f'{slot}:{tenant}', tenant, slot=slot, count=4, offer='west-small')

    def propose_relocate(self, **changes):
        data = dict(actor='buy', exchange='relocate', source='A', target_offer='east-small', source_count=4,
                    target_count=4, effective=1, corridor='transfer', evidence='east-request')
        return self.call('propose-exchange', **(data | changes))

    def approve_relocate(self, **changes):
        return self.call('approve-exchange',
                         **(dict(actor='approve', exchange='relocate', child='east-right',
                                 authorization='east-signoff') | changes))


class CommitmentIssueTests(InMemory, unittest.TestCase):
    def test_issue_persists_guarantee_and_refuses_a_future_tenant_over_promise(self):
        c = CommitmentCase(self.db)
        c.close_first_slot()
        promised = c.issue()
        self.assertEqual(promised['status'], 'commitment_issued')
        self.assertEqual(promised['sources'], ['A', 'B'])
        stored = projection(c.db, 'coverage_commitments')[0]
        self.assertEqual((stored['guarantee'], stored['units'], stored['start_slot'], stored['end_slot']),
                         ('fixed', 4, 1, 3))
        self.assertEqual(stored['sources'], '["A", "B"]')
        # beta asks for 5 units starting in slot 2, *after* the alpha promise was
        # delivered.  Slot 1 is already clear, but a four-unit promise plus five on the
        # same western rights cannot both settle in slot 2, so the request is refused at
        # signing and nothing is written.
        denied = c.issue(commitment='cover-beta', tenant='beta', units=5, start=2, end=3, order='promise-b',
                         authorization='coverage-signoff-b', evidence='coverage-evidence-b')
        self.assertEqual((denied['code'], denied['slot']), ('commitment_slots_unsupported', 2))
        self.assertEqual(denied['shortfall'], {'cover-beta': 1})
        self.assertEqual(len(projection(c.db, 'coverage_commitments')), 1)

    def test_issue_is_limited_to_unclosed_slots_and_the_policy_owner(self):
        c = CommitmentCase(self.db)
        c.close_first_slot()
        self.assertEqual(c.issue(actor='buy')['code'], 'unauthorized')
        self.assertEqual(c.issue(actor='approve')['code'], 'unauthorized')
        self.assertEqual(c.issue(start=0)['code'], 'slot_already_finalized')
        self.assertEqual(c.issue(guarantee='flexible')['code'], 'invalid_choice')
        self.assertEqual(c.issue(tenant='gamma')['code'], 'unknown_meter')
        self.assertEqual(c.issue(sources=['A'])['status'], 'commitment_issued')
        self.assertEqual(c.issue()['code'], 'commitment_exists')


class CommitmentSettlementTests(InMemory, unittest.TestCase):
    def test_covered_slots_settle_to_the_promised_tenant_and_keep_slot_zero(self):
        c = CommitmentCase(self.db)
        first = c.close_first_slot()
        self.assertEqual(first['commitments'], [])
        self.assertEqual(c.issue()['status'], 'commitment_issued')
        history = projection(self.db, 'coverage')
        c.report_both(1)
        slot_one = c.allocate(1)
        # alpha is promised first even though beta ranks ahead under the policy.
        self.assertEqual(covered(slot_one), {'1:alpha': 4, '1:beta': 4})
        self.assertEqual(slot_one['commitments'], [{'commitment': 'cover-alpha', 'tenant': 'alpha',
                                                    'promised': 4, 'covered': 4, 'released': 0,
                                                    'allocations': [{'usage': '1:alpha', 'lot': 'A', 'units': 4}]}])
        c.report_both(2)
        slot_two = c.allocate(2)
        self.assertEqual(covered(slot_two), {'2:alpha': 4, '2:beta': 4})
        self.assertEqual({row['lot'] for row in slot_two['commitments'][0]['allocations']}, {'A'})
        # The finalized slot 0 receipt is untouched by the later promise.
        before = [row for row in history if row['slot'] == 0]
        after = [row for row in projection(self.db, 'coverage') if row['slot'] == 0]
        self.assertEqual(before, after)
        self.assertEqual(c.scalar("SELECT COUNT(*) FROM commitment_settlements WHERE slot=0"), 0)
        settled = {row['slot']: (row['covered'], row['released'])
                   for row in projection(self.db, 'commitment_settlements')}
        self.assertEqual(settled, {1: (4, 0), 2: (4, 0)})

    def test_short_actual_usage_releases_only_that_slots_promise(self):
        c = CommitmentCase(self.db)
        c.close_first_slot()
        c.issue()
        c.record('1:alpha', 'alpha', slot=1, count=1, offer='west-small')
        c.record('1:beta', 'beta', slot=1, count=4, offer='west-small')
        short = c.allocate(1)
        self.assertEqual(covered(short), {'1:alpha': 1, '1:beta': 4})
        self.assertEqual(short['commitments'][0]['covered'], 1)
        self.assertEqual(short['commitments'][0]['released'], 3)
        c.report_both(2)
        later = c.allocate(2)
        self.assertEqual(covered(later), {'2:alpha': 4, '2:beta': 4})
        self.assertEqual(later['commitments'][0]['released'], 0)

    def test_empty_promise_slot_releases_all_units_in_place(self):
        c = CommitmentCase(self.db)
        c.close_first_slot()
        c.issue()
        c.record('1:beta', 'beta', slot=1, count=4, offer='west-small')
        quiet = c.allocate(1)
        self.assertEqual(covered(quiet), {'1:beta': 4})
        self.assertEqual((quiet['commitments'][0]['covered'], quiet['commitments'][0]['released']), (0, 4))
        self.assertEqual(quiet['uncovered'], 0)


class CommitmentGuaranteeTests(InMemory, unittest.TestCase):
    def test_fixed_guarantee_refuses_the_exchange_and_both_batches_settle(self):
        c = CommitmentCase(self.db)
        c.close_first_slot()
        c.issue(sources=['A'], guarantee='fixed')
        c.propose_relocate()
        denied = c.approve_relocate()
        self.assertEqual(denied['code'], 'commitment_coverage_unavailable')
        self.assertEqual(denied['slot'], 1)
        self.assertEqual(projection(self.db, 'exchange_transfers'), [])
        self.assertEqual(projection(self.db, 'exchange_requests')[0]['state'], 'pending')
        for slot in (1, 2):
            c.report_both(slot)
            self.assertEqual(covered(c.allocate(slot)), {f'{slot}:alpha': 4, f'{slot}:beta': 4})

    def test_substitutable_guarantee_relocates_batch_a_and_moves_the_promise_to_b(self):
        c = CommitmentCase(self.db)
        c.close_first_slot()
        c.issue(sources=['A', 'B'], guarantee='substitutable')
        c.propose_relocate()
        approved = c.approve_relocate()
        self.assertEqual((approved['status'], approved['units'], approved['uncommitted']),
                         ('exchange_approved', 4, 0))
        for slot in (1, 2):
            c.report_both(slot)
            closed = c.allocate(slot)
            self.assertEqual(covered(closed), {f'{slot}:alpha': 4, f'{slot}:beta': 0})
            self.assertEqual(closed['commitments'][0]['allocations'],
                             [{'usage': f'{slot}:alpha', 'lot': 'B', 'units': 4}])
        transfer = projection(self.db, 'exchange_transfers')[0]
        self.assertEqual((transfer['source'], transfer['child'], transfer['units'], transfer['effective']),
                         ('A', 'east-right', 4, 1))
        east = lineage(self.db, 'compute', 'batch-a', 1)
        self.assertEqual([(row['lot'], row['region'], row['units']) for row in east['fragments']],
                         [('A', 'west', 0), ('east-right', 'east', 4)])
        self.assertEqual(east['exchanges'][0]['effective'], 1)
        self.assertEqual((east['committed_units'], east['commitments'][0]['settled_units']), (0, 0))

    def test_fixed_guarantee_set_allows_a_named_sibling_to_carry_the_promise(self):
        c = CommitmentCase(self.db)
        c.close_first_slot()
        c.issue(sources=['A', 'B'], guarantee='fixed')
        c.propose_relocate()
        self.assertEqual(c.approve_relocate()['status'], 'exchange_approved')
        for slot in (1, 2):
            c.report_both(slot)
            closed = c.allocate(slot)
            self.assertEqual(covered(closed), {f'{slot}:alpha': 4, f'{slot}:beta': 0})
            self.assertEqual(closed['commitments'][0]['allocations'],
                             [{'usage': f'{slot}:alpha', 'lot': 'B', 'units': 4}])

    def test_single_fixed_batch_can_only_be_signed_when_nothing_leaves(self):
        c = CommitmentCase(self.db, batches=('A',))
        c.close_first_slot()
        self.assertEqual(c.issue(sources=['A'], guarantee='fixed')['status'], 'commitment_issued')
        c.propose_relocate()
        self.assertEqual(c.approve_relocate()['code'], 'commitment_coverage_unavailable')
        self.assertEqual(len(projection(self.db, 'lots')), 1)
        for slot in (1, 2):
            c.report_both(slot)
            self.assertEqual(covered(c.allocate(slot)), {f'{slot}:alpha': 4, f'{slot}:beta': 0})

    def test_single_substitutable_batch_has_no_remaining_right_to_re_find(self):
        c = CommitmentCase(self.db, batches=('A',))
        c.close_first_slot()
        self.assertEqual(c.issue(sources=['A'], guarantee='substitutable')['status'], 'commitment_issued')
        c.propose_relocate()
        self.assertEqual(c.approve_relocate()['code'], 'commitment_coverage_unavailable')
        self.assertEqual(projection(self.db, 'exchange_transfers'), [])
        self.assertEqual(projection(self.db, 'lots')[0]['parent'], None)

    def test_single_batch_revision_releases_the_shortfall_per_slot(self):
        c = CommitmentCase(self.db, batches=('A',))
        c.close_first_slot()
        c.issue(sources=['A'])
        c.record('1:alpha', 'alpha', slot=1, count=1, offer='west-small')
        c.record('1:beta', 'beta', slot=1, count=4, offer='west-small')
        first = c.allocate(1)
        self.assertEqual(covered(first), {'1:alpha': 1, '1:beta': 3})
        c.report_both(2)
        second = c.allocate(2)
        self.assertEqual(covered(second), {'2:alpha': 4, '2:beta': 0})

    def test_batch_with_a_commitment_blocked_leg_rolls_back_both_exchanges(self):
        c = CommitmentCase(self.db)
        c.close_first_slot()
        c.issue(sources=['A'], guarantee='fixed')
        c.offer('west-large', 'large', 'west')
        c.call('propose-exchange', actor='buy', exchange='resize', source='B', target_offer='west-large',
               source_count=4, target_count=1, effective=1, corridor=None, evidence='resize-request')
        c.propose_relocate()
        blocked = c.call('approve-exchange-batch', actor='approve', batch='both', authorization='joint',
                         entries=[{'exchange': 'resize', 'child': 'b-large'},
                                  {'exchange': 'relocate', 'child': 'east-right'}])
        self.assertEqual((blocked['code'], blocked['exchange']), ('exchange_batch_blocked', 'relocate'))
        self.assertEqual(blocked['cause']['code'], 'commitment_coverage_unavailable')
        self.assertEqual(projection(self.db, 'exchange_transfers'), [])
        self.assertEqual(projection(self.db, 'exchange_batches'), [])
        self.assertEqual([row['state'] for row in projection(self.db, 'exchange_requests')],
                         ['pending', 'pending'])
        self.assertEqual(len(projection(self.db, 'lots')), 2)

    def test_audit_replays_the_new_commands_and_their_refusals(self):
        with TemporaryDirectory() as directory:
            location = Path(directory) / 'commitment.sqlite'
            with connect(location) as db:
                c = CommitmentCase(db)
                c.close_first_slot()
                c.issue()
                before_refusal = c.sequence
                c.issue(commitment='cover-beta', tenant='beta', units=5, start=2, end=3, order='promise-b',
                        authorization='signoff-b', evidence='evidence-b')  # recorded refusal
                c.propose_relocate()
                c.approve_relocate()
                for slot in (1, 2):
                    c.report_both(slot)
                    c.allocate(slot)
                before = projection(db, 'commitment_settlements')
                refused = c.db.execute('SELECT outcome FROM command_journal WHERE request_id=?',
                                       ('test:' + str(before_refusal + 1),)).fetchone()
            with connect(location, readonly=True) as db:
                report = audit(db, HANDLERS)
                self.assertTrue(report['verified'], report['differences'])
                self.assertIn('coverage_commitments', report['compared_business_tables'])
                self.assertIn('commitment_settlements', report['compared_business_tables'])
                self.assertEqual(projection(db, 'commitment_settlements'), before)
                self.assertIn('commitment_slots_unsupported', refused['outcome'])
