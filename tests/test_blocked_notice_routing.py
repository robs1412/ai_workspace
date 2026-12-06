import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import task_flow_due_runner as runner


class NoticeRoutingTests(unittest.TestCase):
    def setUp(self):
        self.pending = ["p14-notice-board-42", "p14-notice-flow-50"]
        self.batch = {"pending": self.pending, "manager": "existing-worker", "recent_dispatch": False}
        self.live_manager = {"id": "replacement-worker", "terminal_available": True}
        self.helper = Path("blocked_notice_poll.php")

    def run_batch(self, delivered=False, dry_run=False):
        with mock.patch.object(runner, "resolve_php", return_value="php"), \
             mock.patch.object(runner.subprocess, "run") as command, \
             mock.patch.object(runner.urllib.request, "urlopen", return_value=io.BytesIO(
                 json.dumps({"ok": True, "task_manager_session": self.live_manager}).encode())), \
             mock.patch.object(runner, "post_json") as post:
            self.command, self.post = command, post
            command.return_value.stdout = json.dumps(self.batch)
            post.return_value = {"prompt_delivery": {"ok": delivered, "delivered": delivered}}
            runner.poll_blocked_notices(self.helper, dry_run)

    def test_preview_has_no_side_effect(self):
        self.run_batch(dry_run=True)
        self.assertEqual(self.command.call_args.args[0][-1], "preview")
        self.post.assert_not_called()

    def test_failed_delivery_retains_cases(self):
        with self.assertRaises(RuntimeError):
            self.run_batch()
        self.assertEqual(self.command.call_count, 2)
        self.assertEqual(self.command.call_args.args[0][2:], ["attempted", *self.pending])

    def test_unavailable_manager_retains_cases(self):
        self.live_manager["terminal_available"] = False
        with self.assertRaises(RuntimeError):
            self.run_batch()
        self.post.assert_not_called()

    def test_small_batch_waits_after_dispatch(self):
        self.batch["recent_dispatch"] = True
        self.run_batch()
        self.post.assert_not_called()
        self.assertEqual(self.command.call_count, 1)

    def test_full_batch_can_dispatch_immediately(self):
        self.batch.update(recent_dispatch=True, pending=[f"p14-notice-board-{i}" for i in range(1, 13)])
        self.run_batch(delivered=True)
        self.post.assert_called_once()

    def test_empty_queue_does_not_contact_anyone(self):
        self.batch["pending"] = []
        self.run_batch()
        self.post.assert_not_called()

    def test_confirmed_routing_only_acknowledges_internal_delivery(self):
        self.run_batch(delivered=True)
        self.assertEqual(self.command.call_args.args[0][2:], ["received", *self.pending])
        self.assertEqual(self.post.call_args.args[1]["session_id"], "replacement-worker")
        self.assertIn("case key plus '-sent'", self.post.call_args.args[1]["message"])
