from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from creator_decision_brief import decision_manifest


class CreatorDecisionBriefTest(unittest.TestCase):
    def setUp(self):
        self.brief = {
            "version": 1, "title": "Who can verify the report?", "dates": [{"date": "2026-12-01", "label": "Report date"}],
            "question": "Name the person who can check the report.", "verified": "The draft exists.",
            "needed": "Give the owner’s name.", "after": "We will verify the report.", "source": "OPS 123 <reference>",
        }
        self.answers = {"choices": [{"value": "already_resolved", "label": "Already resolved"}]}

    def test_signed_body_has_occurrence_and_ordered_sections(self):
        manifest = decision_manifest(self.brief, self.answers)
        body = manifest["blocks"][0]["html"]
        self.assertIn('datetime="2026-12-01">December 1, 2026', body)
        self.assertIn("&lt;reference&gt;", body)
        headings = [body.index(label) for label in ("When it happened", "Decision needed", "What we verified", "What to include", "What happens next", "Source")]
        self.assertEqual(headings, sorted(headings))
        self.assertEqual(manifest["answers"], self.answers)

    def test_missing_dates_and_missing_already_resolved_fail(self):
        with self.assertRaisesRegex(ValueError, "occurrence"):
            decision_manifest(self.brief | {"dates": []}, self.answers)
        with self.assertRaisesRegex(ValueError, "Already resolved"):
            decision_manifest(self.brief, {"choices": [{"value": "yes", "label": "Yes"}]})
