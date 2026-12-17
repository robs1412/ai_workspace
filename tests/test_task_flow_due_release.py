import fcntl
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import task_flow_due_runner as runner


class DueReleaseTests(unittest.TestCase):
    def test_timeout_retries_the_same_page_without_advancing_cursor(self):
        cursor = {"due": "2026-11-16 11:04:18", "key": "case"}
        with mock.patch.object(runner.subprocess, "run", side_effect=[
            subprocess.TimeoutExpired("due-page", 20),
            mock.Mock(stdout='{"ok":true,"items":[],"next_cursor":null}'),
        ]) as read:
            runner.load_due_page(Path("recorder"), 100, cursor)
            first, retry = read.call_args_list
            self.assertEqual(first.args, retry.args)
            self.assertEqual(retry.args[0][-2:], [cursor["due"], cursor["key"]])

    def test_recovery_requires_a_turn_after_the_exact_prompt(self):
        pending = "• Previous work\n› Review-123 follow up"
        self.assertFalse(runner.recovery_turn_started(pending, "Review-123"))
        self.assertFalse(runner.recovery_turn_started(pending + "\n› other\n• Ran", "Review-123"))
        self.assertTrue(runner.recovery_turn_started(pending + "\n• Working", "Review-123"))

    def test_recovery_separates_live_blockers_and_skipped_due_work(self):
        blocked = {"session_id": "b", "work_state": {"blocker_text": "Missing receipt"}}
        future = {"session_id": "f", "work_state": {"blocker_text": "Waiting",
                  "next_check_at": "2099-01-01T00:00:00Z"}}
        live = {"session_id": "w", "status": "working", "runtime_status": "live"}
        board = {"managed_sessions": [live, blocked, future], "blocked_sessions": [blocked, future]}
        items = [{"dedupe_key": key, "due_or_trigger": "2026-12-17 08:00:00",
                  "workspaceboard_session": key} for key in ("b", "f", "w", "closed", "p14-old")]
        handoff = {"items": [{"items": [row["dedupe_key"] for row in items],
                              "reason": "existing_worker_requires_followthrough:old"}]}
        queues = runner.recovery_candidates(board, items, handoff, time.time())
        self.assertEqual(list(queues["decision_driver_session"]), ["b"])
        self.assertEqual(list(queues["task_manager_session"]), ["closed"])

    def test_unverified_monitor_delivery_is_not_repeated_or_counted_as_success(self):
        board = {"managed_sessions": [], "blocked_sessions": [
            {"session_id": "b", "work_state": {"blocker_text": "Missing receipt"}}],
            "decision_driver_session": {"session_id": "driver", "runtime_status": "live",
                                        "terminal_available": True}}
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(
                runner.urllib.request, "urlopen") as fetch, mock.patch.object(
                runner, "post_json", side_effect=TimeoutError) as send:
            fetch.return_value.__enter__.return_value.read.return_value = json.dumps(board)
            result = runner.recover_skipped_work(Path(temp), [], {})
            self.assertFalse(result["decision_driver_session"]["verified_delivery"])
            runner.recover_skipped_work(Path(temp), [], {})
            send.assert_called_once()

    def test_catchup_is_internal_and_historical_work_has_an_owner(self):
        def row(key, day):
            return dict(dedupe_key=key, due_or_trigger=f'2026-11-{day} 10:00:00',
                        owner_lane='finance', workspaceboard_session='')
        head = [row('oldest', 20)]
        page = head + [row('expired', 23), row('scheduled', 29)]
        fresh, held = runner.fair_worker_page(head, page, '2026-11-28 23:00:00')
        self.assertEqual(fresh, [page[2]])
        self.assertEqual([(r['key'],r['owner']) for r in held], [('expired','finance')])

    def test_second_live_poll_cannot_route_or_send(self):
        with tempfile.TemporaryDirectory() as temp:
            with (Path(temp)/'task-flow-due-runner.lock').open('w') as held:
                fcntl.flock(held, fcntl.LOCK_EX)
                result = subprocess.run([sys.executable, runner.__file__, '--state-dir', temp, '--notify-robert'],
                                        capture_output=True, text=True, check=True, timeout=8)
                self.assertEqual(json.loads(result.stdout)['skipped'], 'another_due_poll_is_running')

    def test_notifications_only_see_the_legacy_window(self):
        def item(key, due):
            return dict(dedupe_key=key, due_or_trigger=due, owner_lane='Robert', workspaceboard_session='',
                        scheduled_action='Review approval')
        head = item('original', '2026-11-10 09:00:00')
        future = item('newly_due', '2026-11-29 09:00:00')
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(sys, 'argv', ['runner', '--state-dir', temp,
                '--no-watchdog','--no-ops-overdue-alert','--notify-robert']), \
                mock.patch.object(runner, 'load_due', return_value={'items':[head]}), \
                mock.patch.object(runner, 'load_due_page', return_value={'items':[future], 'next_cursor':None}), \
                mock.patch.object(runner.shared_task_flow, 'append_event'), \
                mock.patch.object(runner, 'execute_due_action', return_value={}) as action, \
                mock.patch.object(runner, 'route_due_items_to_worker', return_value={}) as workers, \
                mock.patch.object(runner, 'route_unscheduled_items_to_worker', return_value={}), \
                mock.patch.object(runner, 'notify_robert', return_value={}) as notify, mock.patch('builtins.print'):
            (Path(temp)/'task-flow-due-paging.json').write_text(json.dumps(
                {'activated_at_central':'2026-11-28 23:00:00','review_task':'review'}))
            self.assertEqual(runner.main(), 0)
            self.assertEqual(workers.call_args.args[2], [head, future])
            self.assertEqual(notify.call_args.args[2], [head])
            self.assertEqual(action.call_args.args[2], head)

    def test_dispatch_preserves_scope_and_rejects_a_stale_source_version(self):
        code=(ROOT/'scripts/task_flow_mysql_recorder.php').read_text()
        definitions=code[code.index('function task_flow_due_version'):code.index('function task_flow_record(PDO')]
        fixture=r"""
const TASK_FLOW_DB='main', TASK_FLOW_PACKETS='packets', TASK_FLOW_EVENTS='events', TASK_FLOW_TIMEZONE='America/Chicago';
function task_flow_string(array $a,string $k):string {return $a[$k]??'';}
class Fixture extends PDO {
    public function prepare(string $q,array $opts=[]):PDOStatement|false {return parent::prepare(str_replace(' FOR UPDATE','',$q),$opts);}
}
$p=new Fixture('sqlite::memory:');
$p->exec('create table packets(dedupe_key text primary key, status text, archived_at text, approval_gates text, workspaceboard_session text, due_or_trigger text, packet_json text,next_update text,verification_readback text)');
$p->exec('create table events(event text,dedupe_key text,status text,details_json text)');
$source=['status'=>'waiting','due_or_trigger'=>'original','workspaceboard_session'=>'','approval_gates'=>'review first',
         'source_cases'=>[1,2],'completion_or_blocker_email'=>'existing proof','verification_readback'=>'business receipt','requester'=>'owner'];
$p->prepare("insert into packets values('k','waiting',NULL,'review first','','original',?,'','')")->execute([json_encode($source)]);
$row=$p->query('select * from packets')->fetch(PDO::FETCH_ASSOC);
$in=['dedupe_key'=>'k','status'=>'working','workspaceboard_session'=>'new-worker','due_or_trigger'=>'next','next_update'=>'follow up','verification_readback'=>'worker accepted','due_source_version'=>task_flow_due_version($row)];
task_flow_record_due_transition($p,$in,'task_flow_due_worker_routed');
task_flow_record_due_transition($p,array_replace($in,['workspaceboard_session'=>'stale-worker']),'task_flow_due_worker_routed');
$packet=json_decode($p->query('select packet_json from packets')->fetchColumn(),true);
echo json_encode([$packet,$p->query('select event from events')->fetchAll(PDO::FETCH_COLUMN)]);
"""
        proc=subprocess.run(['php','-r',definitions+fixture],text=True,capture_output=True,check=True)
        packet,events=json.loads(proc.stdout)
        self.assertEqual([packet['requester'],packet['source_cases'],packet['approval_gates'],packet['completion_or_blocker_email']],
                         ['owner',[1,2],'review first','existing proof'])
        self.assertEqual(packet['last_due_dispatch']['previous_verification'],'business receipt')
        self.assertEqual(packet['workspaceboard_session'],'new-worker')
        self.assertEqual(events,['task_flow_due_worker_routed','due_dispatch_source_changed'])
