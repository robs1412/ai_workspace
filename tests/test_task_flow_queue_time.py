import json
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TaskFlowQueueTimeTest(unittest.TestCase):
    def test_offset_and_local_triggers(self):
        # Exercise the recorder's function without running its DB-writing CLI.
        source = (ROOT / "scripts/task_flow_mysql_recorder.php").read_text()
        definitions = source.split("<?php", 1)[1].split("\n$command = $argv[1] ?? '';", 1)[0]
        cases = {
            "2026-11-29T15:00:00Z": "2026-11-29 09:00:00",
            "2026-09-18T09:00:00-05:00": "2026-09-18 09:00:00",
            "2026-09-15T00:54:35.554Z": "2026-09-14 19:54:36",
            "2026-09-29T15:50:06.844208+00:00": "2026-09-29 10:50:07",
            "2026-03-08T08:00:00Z": "2026-03-08 03:00:00",
            "2026-02-30T09:00:00-06:00": "2026-02-30T09:00:00-06:00",
            "2026-13-19T09:00:00Z": "2026-13-19T09:00:00Z",
            "2026-11-29 09:00:00": "2026-11-29 09:00:00",
            "after owner confirmation": "after owner confirmation",
            "": "",
        }
        harness = """
$cases = json_decode(stream_get_contents(STDIN), true);
echo json_encode(array_map('task_flow_queue_time', $cases));
"""
        result = subprocess.run(
            ["php", "-r", definitions + harness],
            input=json.dumps(list(cases)),
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(result.stdout), list(cases.values()))
