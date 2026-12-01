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
