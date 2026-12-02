<?php
declare(strict_types=1);
require __DIR__.'/../scripts/blocked_notice_poll.php';

$db = new PDO('sqlite::memory:');
$db->sqliteCreateFunction('JSON_UNQUOTE', fn($s) => $s, 1);
$db->exec('CREATE TABLE workspaceboard_events (id INTEGER PRIMARY KEY, session_id TEXT, event TEXT, logged_at TEXT, details_json TEXT)');
$db->exec('CREATE TABLE ai_task_flow_events (id INTEGER PRIMARY KEY, dedupe_key TEXT, event TEXT, logged_at TEXT, status TEXT)');
$board = $db->prepare("INSERT INTO workspaceboard_events VALUES (?, ?, ?, '2026-12-01', ?)");
$flow = $db->prepare("INSERT INTO ai_task_flow_events VALUES (?, ?, 'fixture', '2026-12-01', ?)");
$states = ['blocked','blocked','waiting','blocked','blocked','working','blocked'];
foreach ($states as $i=>$state) {
    $board->execute([$i+1,'s',$i===6 ? 'closed_unfinished_work_state_reconcile' : 'record_work_state',
        $i===6 ? '{}' : json_encode(['work_state'=>$state])]);
    $flow->execute([$i+1,'t',$state]);
}
$flow->execute([8,'other',null]);
$board->execute([8,'other','sync_sessions','{}']);
foreach (['board','flow'] as $source) {
    [$cursor,$cases] = noticeStream($db,$source,1,'2026-12-02');
    if ($cursor!==7 || array_keys($cases)!==["p14-notice-$source-4","p14-notice-$source-7"]) {
        throw new RuntimeException("Heartbeat, cutover or reentry regression on $source");
    }
    if (noticeStream($db,$source,$cursor,'2026-12-02')!==[7,[]]) throw new RuntimeException('Replayed event');
    if (noticeStream($db,$source,0,'2026-11-30')!==[0,[]]) throw new RuntimeException('Ignored settling time');
    if (count(noticeStream($db,$source,0,'2026-12-02')[1])!==3) throw new RuntimeException('Missing initial block');
}
echo "Board and Task Flow transition fixtures passed.\n";
if (noticeCurrentEpisode($db,'s')!==7 || noticeCurrentEpisode($db,'unknown')!==null) throw new RuntimeException('Current episode mismatch');
$board->execute([9,'s','record_work_state','{"work_state":"blocked"}']);
if (noticeCurrentEpisode($db,'s')!==7) throw new RuntimeException('Heartbeat split episode');
$board->execute([10,'s','superseded_ops_worker_dispatch','{}']);
if (noticeCurrentEpisode($db,'s')!==null) throw new RuntimeException('Recovered dispatch still open');
$board->execute([11,'s','closed_unfinished_work_state_reconcile','{}']);
if (noticeCurrentEpisode($db,'s')!==11) throw new RuntimeException('New occurrence after recovery missed');

class NoticeFixtureDb extends PDO {
    public function prepare(string $query, array $options = []): PDOStatement|false {
        return parent::prepare(str_replace('FOR UPDATE','',$query),$options);
    }
}
$db=new NoticeFixtureDb('sqlite::memory:');
$db->sqliteCreateFunction('JSON_UNQUOTE', fn($s) => $s, 1);
$db->sqliteCreateFunction('UNIX_TIMESTAMP', fn($s) => strtotime($s.'Z'), 1);
$db->exec("CREATE TABLE ai_task_flow_packets (dedupe_key TEXT PRIMARY KEY, status TEXT, next_update TEXT,
    workspaceboard_session TEXT, packet_json TEXT, archived_at TEXT)");
$db->exec("CREATE TABLE ai_task_flow_events (id INTEGER PRIMARY KEY, dedupe_key TEXT, event TEXT, status TEXT,
    logged_at TEXT DEFAULT '2026-12-01 10:00:00', details_json TEXT)");
$db->exec("CREATE TABLE ai_task_flow_handoff_entries (id INTEGER PRIMARY KEY,entry_uuid TEXT,task_flow_dedupe_key TEXT,state TEXT,proof_json TEXT)");
$db->exec("CREATE TABLE workspaceboard_events (id INTEGER PRIMARY KEY, session_id TEXT, event TEXT,
    logged_at TEXT DEFAULT '2026-12-01 10:00:00', details_json TEXT)");
$db->exec("CREATE TABLE workspaceboard_session_work_state (session_id TEXT PRIMARY KEY, workspace_key TEXT, title TEXT,
    owner_label TEXT, output_channel TEXT, work_state TEXT, taskflow_key TEXT, details_json TEXT, closed_at TEXT,
    blocker_text TEXT, owner_question TEXT, escalation_persona TEXT, next_check_at TEXT, proof_marker TEXT)");
$case='p14-notice-board-1';
$link='https://decide.koval.lan/s/fixture';
$request='test-request';
$packet=['decide_requests'=>['decision'=>['request_id'=>$request,'link'=>$link]],'approval_gates'=>'Named owner only'];
noticeQuery($db,"INSERT INTO ai_task_flow_packets VALUES (?, 'waiting', '', '', ?, NULL)",[$case,json_encode($packet)]);
$db->exec("INSERT INTO ai_task_flow_packets VALUES ('task', 'blocked', '', 's', '{\"approval_gates\":\"Named owner only\"}', NULL)");
$db->exec("INSERT INTO workspaceboard_session_work_state VALUES ('s','portal','Fixture','Portal','Workspaceboard',
    'blocked','task','{}',NULL,'Missing approval','Can the owner decide?','Task Manager',NULL,NULL)");
$db->exec("INSERT INTO workspaceboard_events (session_id,event,details_json) VALUES ('s','record_work_state','{\"work_state\":\"blocked\"}')");
$db->exec("INSERT INTO ai_task_flow_events (dedupe_key,event,status) VALUES ('task','fixture','blocked')");
noticeOpenOnce($db,$case,['source'=>'board','subject'=>'s','event_id'=>1]);
$receipt=['recipient'=>'fixture@example.com','sent_uid'=>42,'message_id'=>'<first@example.com>','sent_at'=>'2026-12-01T11:00:00Z',
    'decision_url_sha256'=>hash('sha256',$link)];
$input=['case_key'=>$case,'decision_request_id'=>$request,'sent_handoff'=>1,'outcome'=>['state'=>'pending','request_id'=>$request]];
function expectState(PDO $db, string $noticeStatus, string $taskStatus, string $boardStatus, bool $badge): void {
    global $case;
    $board=$db->query('SELECT work_state,details_json FROM workspaceboard_session_work_state')->fetch(PDO::FETCH_ASSOC);
    $status=$db->prepare('SELECT status FROM ai_task_flow_packets WHERE dedupe_key=?');
    $status->execute([$case]);
    if ($status->fetchColumn()!==$noticeStatus || $board['work_state']!==$boardStatus
        || isset(json_decode($board['details_json'],true)['awaiting_decision'])!==$badge
        || $db->query("SELECT status FROM ai_task_flow_packets WHERE dedupe_key='task'")->fetchColumn()!==$taskStatus) {
        throw new RuntimeException('Unexpected decision state');
    }
}
expectState($db,'waiting','blocked','blocked',false);
try {
    noticeAuditRecord($db,$input);
    throw new LogicException('Missing Sent proof accepted');
} catch (RuntimeException $error) {
    if ($error->getMessage()!=='Delivery receipt differs') throw $error;
}
noticeQuery($db,"INSERT INTO ai_task_flow_handoff_entries VALUES (1,?,?,'closed_with_proof',?)",
    [$case.'-sent',NOTICE_PROJECT,json_encode($receipt)]);
noticeAuditRecord($db,$input);
expectState($db,'waiting_owner_decision','waiting_owner_decision','waiting',true);
$events=$db->query('SELECT COUNT(*) FROM workspaceboard_events')->fetchColumn();
noticeAuditRecord($db,$input);
if ($events!==$db->query('SELECT COUNT(*) FROM workspaceboard_events')->fetchColumn()) throw new RuntimeException('Duplicate transition');
$answer=$input;
$answer['outcome']['state']='answered';
noticeAuditRecord($db,$answer);
expectState($db,'waiting','waiting','waiting',false);
$packet=json_decode($db->query("SELECT packet_json FROM ai_task_flow_packets WHERE dedupe_key='task'")->fetchColumn(),true);
if ($packet['approval_gates']!=='Named owner only') throw new RuntimeException('Approval gate changed');

// An old receipt must never clear a newer block.
$db->exec("UPDATE ai_task_flow_packets SET status='blocked' WHERE dedupe_key='task'");
$db->exec("UPDATE workspaceboard_session_work_state SET work_state='blocked'");
$db->exec("INSERT INTO workspaceboard_events (session_id,event,logged_at,details_json)
    VALUES ('s','record_work_state','2026-12-01 12:00:00','{\"work_state\":\"blocked\"}')");
noticeLinkDecisionWait($db,$case,['outcome'=>$input['outcome'],'sent_at'=>$receipt['sent_at'],
    'decision_request_id'=>$request,'sent_handoff'=>1],'Awaiting decision');
expectState($db,'waiting','blocked','blocked',false);
echo "Verified Sent, replay, signed reply, approval gate and newer-block fixtures passed.\n";

// A notice opened by the Task Flow stream also updates its exact linked worker.
$db->exec("DELETE FROM ai_task_flow_events WHERE dedupe_key='task'");
$db->exec("INSERT INTO ai_task_flow_events (id,dedupe_key,event,status,logged_at) VALUES (100,'task','fixture','blocked','2026-12-01 12:00:00')");
$case='p14-notice-flow-100';
noticeOpenOnce($db,$case,['source'=>'flow','subject'=>'task','event_id'=>100]);
$flowPacket=['decide_requests'=>['decision'=>['request_id'=>$request,'link'=>$link]]];
noticeQuery($db,"INSERT INTO ai_task_flow_packets VALUES (?, 'waiting', '', '', ?, NULL)",[$case,json_encode($flowPacket)]);
$receipt['sent_at']='2026-12-01T13:00:00Z';
noticeQuery($db,"INSERT INTO ai_task_flow_handoff_entries VALUES (2,?,?,'closed_with_proof',?)",
    [$case.'-sent',NOTICE_PROJECT,json_encode($receipt)]);
$input['case_key']=$case;
$input['sent_handoff']=2;
noticeAuditRecord($db,$input);
expectState($db,'waiting_owner_decision','waiting_owner_decision','waiting',true);
$input['outcome']['state']='expired';
noticeAuditRecord($db,$input);
expectState($db,'waiting','waiting','waiting',false);
echo "Task Flow source and expiry fixtures passed.\n";
