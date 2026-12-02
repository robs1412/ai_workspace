import base64
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from prepare_frank_decision_email import render_email


class FrankDecisionEmailTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        (self.state / "requests").mkdir()
        self.task = "p14-notice-board-100"
        self.id = str(uuid4())
        self.link = "https://decide.koval.lan/s/test"
        self.packet = {
            "decide_requests": {"decision": {"link": self.link, "request_id": self.id}},
            "email_context": "A verified source still needs your decision.",
        }

    def manifest(self, choices, **updates):
        record = {
            "request_id": self.id,
            "link": self.link,
            "caller_ref": self.task + ":single:decision",
            "recipient_id": "admin",
            "auth": "sso",
            "co_recipients": [],
            "watchers": ["dmytro", "claude"],
            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            "manifest": base64.urlsafe_b64encode(json.dumps({"answers": {"choices": choices}}).encode()).decode().rstrip("="),
        }
        (self.state / "requests" / (self.id + ".json")).write_text(json.dumps(record | updates))

    def render(self):
        return render_email(self.task, self.packet, self.state, lambda request: {"request_id": request, "status": "pending"})

    def test_exactly_one_link_and_dismissal_lives_on_page(self):
        self.manifest([{"value": "already_resolved", "label": "Already resolved"}])
        body = self.render()
        self.assertEqual(body.count("https://"), 1)
        self.assertIn(self.link, body)
        self.assertNotIn("Already resolved", body)
        self.packet["email_context"] += " https://example.com"
        with self.assertRaisesRegex(ValueError, "additional links"):
            self.render()

    def test_rejects_legacy_pair_or_page_without_dismissal(self):
        self.manifest([])
        with self.assertRaisesRegex(ValueError, "missing"):
            self.render()
        self.packet["decide_requests"]["dismiss"] = {}
        with self.assertRaisesRegex(ValueError, "single"):
            self.render()

    def test_recipient_bound_link_required(self):
        self.manifest([{"value": "already_resolved", "label": "Already resolved"}], recipient_id="sonat")
        with self.assertRaisesRegex(ValueError, "outside"):
            self.render()


if __name__ == "__main__":
    unittest.main()
