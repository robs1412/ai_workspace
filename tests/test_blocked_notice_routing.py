import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import task_flow_due_runner as runner


class RetiredIntakeTests(unittest.TestCase):
    def test_retires_only_project_work(self):
        for key in ("ai-project-p14-queue-decisions-20261109", "p14-intake-dispatch-abc",
                    "p14-notice-board-123", "p14-notice-flow-456",
                    "taskflow-ops-ai-worker-pickup-388243-2026-12-06"):
            self.assertTrue(runner.is_retired_p14_item({"dedupe_key": key}))
        self.assertFalse(runner.is_retired_p14_item({"dedupe_key": "taskflow-ops-ai-worker-pickup-378314"}))

    def test_retired_items_cannot_reenter_via_queue_or_paging(self):
        row = {"dedupe_key": "p14-intake-dispatch-abc", "scheduler_route_candidate": True}
        self.assertEqual(runner.fair_worker_page([], [row], "2026-12-06"), ([], []))
        with patch.object(runner, "load_task_flow_report", return_value={"items": [row]}):
            result = runner.route_unscheduled_items_to_worker(None, None, None, 1, None)
        self.assertFalse(result["routed"])
