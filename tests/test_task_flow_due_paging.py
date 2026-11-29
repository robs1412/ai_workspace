import json
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


class TaskFlowDuePagingTests(unittest.TestCase):
    def test_tied_triggers_and_an_updated_worker_do_not_repeat_or_hide_rows(self):
        source = (ROOT / "scripts/task_flow_mysql_recorder.php").read_text()
        start = source.index("function task_flow_due_report")
        end = source.index("function task_flow_upcoming_report", start)
        fixture = """
const TASK_FLOW_DB = 'main', TASK_FLOW_PACKETS = 'queue', TASK_FLOW_TIMEZONE = 'America/Chicago';
function task_flow_install(PDO $pdo): void {}
function task_flow_recurrence_data($row): array {
    return ['parent_packet_id'=>'','cadence'=>'','summary'=>''];
}
$p = new PDO('sqlite::memory:');
$p->sqliteCreateFunction('regexp', fn($pattern, $value) => preg_match('/'.$pattern.'/', $value), 2);
$p->sqliteCreateFunction('json_value', fn($doc, $key) => null, 2);
$p->exec("create table queue (dedupe_key text primary key, due_or_trigger text,
            updated_at text, status text, archived_at text, packet_json text)");
$q = $p->prepare("insert into queue values(?, ?, '0', ?, null, '{}')");
foreach (['c','a','b','d','e'] as $key) $q->execute([$key,'2020-01-01 09:00:00','waiting']);
$q->execute(['done','2020-01-01 09:00:00','completed']);
$q->execute(['future','2100-01-01 09:00:00','scheduled']);
$a = task_flow_due_report($p,2,[]);
$p->exec("update queue set updated_at='9' where dedupe_key='b'");
$b = task_flow_due_report($p,2,$a['next_cursor']);
$p->exec("delete from queue where dedupe_key='d'");
$c = task_flow_due_report($p,2,$b['next_cursor']);
echo json_encode([array_column($a['items'],'dedupe_key'),array_column($b['items'],'dedupe_key'),
                  array_column($c['items'],'dedupe_key'),$c['next_cursor'],
                  array_key_exists('next_cursor',task_flow_due_report($p,2))]);
"""
        result = subprocess.run(["php", "-r", source[source.index("function task_flow_due_version"):source.index("// Dispatch changes")] + source[start:end] + fixture],
                                text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), [["a", "b"], ["c", "d"], ["e"], None, False])
