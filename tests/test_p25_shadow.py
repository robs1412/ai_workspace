from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts.p25_shadow import disposition, observe, open_ledger


class WakePolicy(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.row = dict(case='p14-notice-board-1', fingerprint='source-a', revision='revision-a',
                        coherent=True, source_verified=True, recorded_audit_matches=True, recipient_bound=True,
                        status='waiting_owner_decision', no_send=None, last_observed='pending',
                        checked_at=self.now.isoformat(), next_check_at=(self.now-timedelta(days=1)).isoformat())

    def test_pending_with_stale_next_check(self):
        self.assertEqual(disposition(self.row, None, self.now), 'suppress_pending')

    def test_stale_audit(self):
        self.assertEqual(disposition(self.row, None, self.now+timedelta(minutes=6)), 'await_verified_poll')

    def test_signed_transitions_override_future_check(self):
        for state in ('answered','expired','withdrawn','already_resolved'):
            row = self.row | dict(last_observed=state, next_check_at=(self.now+timedelta(days=1)).isoformat())
            self.assertEqual(disposition(row, None, self.now), 'review_'+state)

    def test_preexisting_answer_is_baseline(self):
        row = self.row | dict(last_observed='answered', checked_at=(self.now-timedelta(days=1)).isoformat())
        self.assertEqual(disposition(row, None, self.now, self.now), 'baseline_answered')

    def test_changed_evidence(self):
        self.assertEqual(disposition(self.row, 'source-b', self.now), 'review_revision')
        for field in ('recipient_bound','recorded_audit_matches'):
            self.assertEqual(disposition(self.row | {field:False}, None, self.now), 'verify_evidence')
        for field in ('source_verified','coherent'):
            self.assertEqual(disposition(self.row | {field:False}, None, self.now), 'verify_source')

    def test_no_send_and_due(self):
        row=self.row | dict(status='no_action_closed', no_send=12, revision=None, recorded_audit_matches=False)
        self.assertEqual(disposition(row,None,self.now),'filed_no_send')
        self.assertEqual(disposition(row | dict(no_send=None),None,self.now),'verify_evidence')
        row.update(status='waiting',no_send=None)
        self.assertEqual(disposition(row | dict(intake_selected=True),None,self.now),'review_due_intake')
        self.assertEqual(disposition(row,None,self.now),'verify_evidence')

    def test_due_alias_goes_to_canonical_reconciliation(self):
        row = self.row | dict(canonical_case='p14-notice-board-2', intake_selected=True)
        self.assertEqual(disposition(row, None, self.now), 'verify_canonical')

    def test_concurrent_claim_and_replay(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/'shadow.sqlite'
            open_ledger(path).close()
            def claim(_):
                db = open_ledger(path)
                try:
                    return observe(db,self.row | dict(last_observed='answered'),self.now)
                finally:
                    db.close()
            with ThreadPoolExecutor(4) as pool:
                results = list(pool.map(claim, range(4)))
            self.assertCountEqual(results,['review_answered']+['duplicate_claim']*3)
            db=open_ledger(path)
            self.assertEqual(observe(db,self.row | dict(fingerprint='changed',revision='new'),self.now),'review_revision')
            db.close()
