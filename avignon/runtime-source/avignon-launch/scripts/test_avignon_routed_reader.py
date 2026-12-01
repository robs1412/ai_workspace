import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch


def load_overview():
    # Isolate the offline reader from calendar, mailbox, and runtime dependencies.
    source = Path(__file__).with_name("avignon_morning_overview.py")
    spec = importlib.util.spec_from_file_location("staged_avignon_overview", source)
    overview = importlib.util.module_from_spec(spec)
    paths = ModuleType("frank_paths")
    for name in ("ai_workspace_root", "avignon_sent_log", "machine_label",
                 "frank_google_calendar_client_file", "frank_google_calendar_token_file"):
        setattr(paths, name, Mock())
    paths.SONAT_EMAIL = "sonat@example.invalid"
    modules = {"frank_paths": paths, "frank_google_calendar": Mock()}
    with patch.dict(sys.modules, modules), patch.object(sys, "path", sys.path.copy()):
        spec.loader.exec_module(overview)
    return overview


DAY = datetime(2026, 11, 30)
HEADER = "Avignon routed task report - 2026-11-30\n\nTotal email-derived decision/task records: "
BODY = (HEADER + "1\n\n1. Example\n   Subjects: Example\n   Latest classification: routed\n"
        "   Latest decision: recorded\n   Messages recorded: 1\n   Archived/handled seen: yes")


class RoutedReaderTests(unittest.TestCase):
    def setUp(self):
        self.reader = load_overview()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "fixture report.txt"
        self.path.write_text(BODY, encoding="utf-8")

    def receipt(self, **changes):
        return json.dumps(dict({"ok": True, "mailbox": "avignon", "record_count": 1,
                                "draft_path": str(self.path)}, **changes))

    def test_writer_receipt_and_legacy_path(self):
        for output in (self.receipt(), str(self.path)):
            with self.subTest(output=output):
                self.assertEqual(self.reader.read_routed_task_draft("log\n" + output + "\n", DAY), (BODY, None))

    def test_zero_records(self):
        body = HEADER + "0\n\nNo decision/task records were found in Avignon's automation log."
        self.path.write_text(body, encoding="utf-8")
        self.assertEqual(self.reader.read_routed_task_draft(self.receipt(record_count=0), DAY), (body, None))

    def test_rejected_outputs(self):
        for output in ("", "{broken", "{}", "[]", self.receipt(ok=False), self.receipt(mailbox="frank"),
                       self.receipt(draft_path=None), self.receipt(draft_path=" "),
                       self.receipt(draft_path=str(self.path.parent)), self.receipt(draft_path=str(self.path) + ".missing"),
                       self.receipt(record_count=False), self.receipt(record_count=2)):
            with self.subTest(output=output):
                self.assert_rejected(output)

    def test_incomplete_and_invalid_files(self):
        for body in (b"", b"\xff", b"partial", HEADER.encode() + b"0", BODY[:-4].encode(),
                     BODY.replace("Subjects:", "Missing:").encode(), BODY.replace("11-30", "11-29").encode()):
            with self.subTest(body=body):
                self.path.write_bytes(body)
                self.assert_rejected(str(self.path))

    def assert_rejected(self, output):
        report, error = self.reader.read_routed_task_draft(output, DAY)
        self.assertEqual(report, "")
        self.assertTrue(error)


if __name__ == "__main__":
    unittest.main()
