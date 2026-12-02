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
        headings = [body.index(label) for label in ("Occurrence", "Decision needed", "In your answer", "<summary>Evidence and next steps", "Verified", "Next step", "Source")]
        self.assertEqual(headings, sorted(headings))
        self.assertEqual(manifest["answers"], self.answers)
        self.assertIn('<table class="date-table">', body)
        self.assertNotIn("<details open", body)

    def test_two_dates_are_visible_and_longer_lists_stay_collapsed(self):
        self.brief["dates"].append({"date": "2026-12-03", "label": "Second reported date"})
        body = decision_manifest(self.brief, self.answers)["blocks"][0]["html"]
        self.assertNotIn("More occurrence dates", body)
        self.assertLess(body.index('datetime="2026-12-03"'), body.index("Decision needed"))
        self.brief["dates"].append({"date": "2026-12-05", "label": "Third reported date"})
        body = decision_manifest(self.brief, self.answers)["blocks"][0]["html"]
        self.assertIn("<details><summary>More occurrence dates</summary>", body)
        self.assertIn('datetime="2026-12-05"', body)
        self.assertNotIn("<details open", body)

    def test_missing_dates_and_missing_already_resolved_fail(self):
        with self.assertRaisesRegex(ValueError, "occurrence"):
            decision_manifest(self.brief | {"dates": []}, self.answers)
        with self.assertRaisesRegex(ValueError, "Already resolved"):
            decision_manifest(self.brief, {"choices": [{"value": "yes", "label": "Yes"}]})
