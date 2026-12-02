from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import blocked_decision_audit as audit


class DecisionAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        state = Path(self.tmp.name)
        (state / "requests").mkdir()
        self.id = str(uuid4())
        self.link = "https://decide.koval.lan/s/review"
        self.ref = "p14-notice-test:decision"
        self.case = {"recipient": "admin", "requests": {"decision": {"request_id": self.id, "link": self.link}}}
        (state / "requests" / (self.id + ".json")).write_text(json.dumps(
            {"request_id": self.id, "link": self.link, "auth": "sso", "recipient_id": "admin", "caller_ref": self.ref}))
        override = patch.object(audit, "STATE", state)
        override.start()
        self.addCleanup(override.stop)

    def test_pending_and_signed_dismissal(self):
        self.assertEqual(audit.outcome(self.case, lambda i: {"request_id": i, "status": "pending"})["state"], "pending")
        answer = {"request_id": self.id, "answered_by": "admin", "status": "answered", "caller_ref": self.ref,
                  "answer": {"choice": "already_resolved", "fields": {"sensitive": "do not project"}},
                  "signed_at": "2026-12-02T10:30:00Z"}
        result = audit.outcome(self.case, lambda _: answer)
        self.assertEqual(result["state"], "already_resolved")
        self.assertNotIn("fields", result)
        with self.assertRaisesRegex(ValueError, "actor or source"):
            audit.outcome(self.case, lambda _: answer | {"answered_by": "someone-else"})

    def test_delivery_link_change_requires_reconciliation(self):
        case = self.case | {"decision_url_sha256": "0" * 64}
        self.assertEqual(audit.audit_case(case), {"status": "retry"})


if __name__ == "__main__":
    unittest.main()
