<?php
declare(strict_types=1);

// Both event streams are append-only. Keep discovery and its cursor in one transaction.
const NOTICE_PROJECT = 'ai-project-p14-queue-decisions-20261109';
const BOARD_STATES = "event IN ('record_work_state','closed_unfinished_work_state_reconcile','superseded_ops_worker_dispatch')";
const BOARD_STATE = "CASE WHEN event='closed_unfinished_work_state_reconcile' THEN 'blocked' WHEN event='superseded_ops_worker_dispatch' THEN 'closed_with_proof' ELSE JSON_UNQUOTE(JSON_EXTRACT(details_json,'$.work_state')) END";

function noticeQuery(PDO $db, string $sql, array $params = []): PDOStatement {
    $stmt = $db->prepare($sql);
    $stmt->execute($params);
    return $stmt;
}

function noticeLog(PDO $db, string $key, string $event, array $details): void {
    noticeQuery($db, 'INSERT INTO ai_task_flow_events (dedupe_key,event,details_json) VALUES (?,?,?)',
        [$key,$event,json_encode($details, JSON_THROW_ON_ERROR)]);
}

function noticeStream(PDO $db, string $stream, int $cursor, string $before): array {
    if ($stream === 'board') {
        $table = 'workspaceboard_events';
        $subject = 'session_id';
        $filter = BOARD_STATES;
        $state = BOARD_STATE;
    } else {
        $table = 'ai_task_flow_events';
        $subject = 'dedupe_key';
        $filter = "status IS NOT NULL AND status <> ''";
        $state = 'status';
    }
    // Allow concurrent source transactions time to commit before advancing either stream.
    $rows = noticeQuery($db, "SELECT id,$subject AS subject,$state AS state FROM $table
        WHERE id>? AND $filter AND logged_at < ? ORDER BY id LIMIT 500", [$cursor,$before]);
    $opened = [];
    foreach ($rows->fetchAll(PDO::FETCH_ASSOC) as $row) {
        $cursor = (int)$row['id'];
        if ($row['state'] !== 'blocked' || !$row['subject']) continue;
        $prior = noticeQuery($db, "SELECT $state FROM $table WHERE $subject=? AND id<? AND $filter
            ORDER BY id DESC LIMIT 1", [$row['subject'],$cursor])->fetchColumn();
        if ($prior !== 'blocked') {
            $opened["p14-notice-$stream-$cursor"] = ['source'=>$stream,'event_id'=>$cursor,'subject'=>$row['subject']];
        }
    }
    return [$cursor,$opened];
}

function noticeOpenOnce(PDO $db, string $key, array $case, bool $preview=false): bool {
    $existing = noticeQuery($db, "SELECT id FROM ai_task_flow_events WHERE dedupe_key=? AND event='blocked_notice_opened' LIMIT 1", [$key]);
    if ($existing->fetchColumn() !== false) return false;
    if (!$preview) noticeLog($db, $key, 'blocked_notice_opened', $case + ['email_state'=>'not_sent', 'decision_outcome'=>null]);
    return true;
}

function noticeCurrentEpisode(PDO $db, string $session): ?int {
    // Read only the trailing run. A blocked heartbeat belongs to the first event in that run.
    $events = noticeQuery($db, 'SELECT id,' . BOARD_STATE . ' AS state FROM workspaceboard_events
        WHERE session_id=? AND ' . BOARD_STATES . ' ORDER BY id DESC', [$session]);
    $first = null;
    while ($event = $events->fetch(PDO::FETCH_ASSOC)) {
        if ($event['state'] !== 'blocked') break;
        $first = (int)$event['id'];
    }
    $events->closeCursor();
    return $first;
}

function noticeEnrollCurrent(PDO $db, bool $preview): array {
    $result = ['created'=>[], 'existing'=>[], 'needs_source_review'=>[]];
    $db->beginTransaction();
    try {
        if (!noticeQuery($db, 'SELECT dedupe_key FROM ai_task_flow_packets WHERE dedupe_key=? AND archived_at IS NULL FOR UPDATE', [NOTICE_PROJECT])->fetchColumn()) {
            throw new RuntimeException('Missing active P14 project');
        }
        $sessions = noticeQuery($db, "SELECT session_id FROM workspaceboard_session_work_state
            WHERE work_state='blocked' ORDER BY session_id")->fetchAll(PDO::FETCH_COLUMN);
        foreach ($sessions as $session) {
            $event = noticeCurrentEpisode($db, $session);
            if ($event === null) {
                $result['needs_source_review'][] = $session;
                continue;
            }
            $key = "p14-notice-board-$event";
            $case = ['source'=>'board','event_id'=>$event,'subject'=>$session];
            $fresh = noticeOpenOnce($db, $key, $case, $preview);
            $result[$fresh ? 'created' : 'existing'][$session] = $key;
        }
        if ($preview) $db->rollBack();
        else $db->commit();
    } catch (Throwable $error) {
        if ($db->inTransaction()) $db->rollBack();
        throw $error;
    }
    return $result;
}

function noticePoll(PDO $db, bool $preview): array {
    $db->beginTransaction();
    try {
        $project = noticeQuery($db, 'SELECT dedupe_key FROM ai_task_flow_packets WHERE dedupe_key=? AND archived_at IS NULL FOR UPDATE', [NOTICE_PROJECT])->fetchColumn();
        if (!$project) throw new RuntimeException('Missing active P14 project');
        $last = noticeQuery($db, "SELECT details_json FROM ai_task_flow_events WHERE dedupe_key=? AND event='blocked_notice_cursor' ORDER BY id DESC LIMIT 1", [$project])->fetchColumn();
        // Last event IDs strictly before Robert's rule, AI Manager input 8790. Avoid a retrospective mailing.
        $cursors = $last ? json_decode($last, true, 512, JSON_THROW_ON_ERROR) : ['board'=>218633,'flow'=>2778115];
        $next = $cursors;
        $opened = [];
        $before = (string)$db->query('SELECT NOW() - INTERVAL 1 MINUTE')->fetchColumn();
        foreach ($cursors as $stream=>$cursor) {
            [$next[$stream],$cases] = noticeStream($db, $stream, $cursor, $before);
            $opened += $cases;
        }
        if (!$preview) {
            foreach ($opened as $key=>$case) noticeOpenOnce($db, $key, $case);
            if (!$last || $cursors !== $next) noticeLog($db, $project, 'blocked_notice_cursor', $next);
        }
        $db->commit();
    } catch (Throwable $e) {
        $db->rollBack();
        throw $e;
    }
    $pending = noticeQuery($db, "SELECT n.dedupe_key FROM ai_task_flow_events n
        WHERE n.event='blocked_notice_opened' AND NOT EXISTS (
          SELECT 1 FROM ai_task_flow_handoff_entries h WHERE h.entry_uuid IN (n.dedupe_key, CONCAT(n.dedupe_key,'-sent'))
            AND h.task_flow_dedupe_key=? AND h.state='closed_with_proof'
            AND JSON_UNQUOTE(JSON_EXTRACT(h.proof_json,'$.sent_uid')) REGEXP '^[1-9][0-9]*$'
            AND JSON_UNQUOTE(JSON_EXTRACT(h.proof_json,'$.message_id')) REGEXP '^<[^<> ]+@[^<> ]+>$'
            AND JSON_UNQUOTE(JSON_EXTRACT(h.proof_json,'$.recipient')) LIKE '%@%'
            AND JSON_UNQUOTE(JSON_EXTRACT(h.proof_json,'$.decision_host')) = 'decide.koval.lan'
            AND JSON_UNQUOTE(JSON_EXTRACT(h.proof_json,'$.decision_url_sha256')) REGEXP '^[a-f0-9]{64}$')
          AND NOT EXISTS (SELECT 1 FROM ai_task_flow_handoff_entries x
            WHERE x.entry_uuid=CONCAT(n.dedupe_key,'-no-send') AND x.task_flow_dedupe_key=?
              AND x.state='no_action_closed' AND JSON_VALUE(x.proof_json,'$.case_key')=n.dedupe_key
              AND JSON_VALUE(x.proof_json,'$.email_obligation')='not_applicable_no_action'
              AND LENGTH(TRIM(JSON_VALUE(x.proof_json,'$.no_send_reason')))>0)
          AND NOT EXISTS (SELECT 1 FROM ai_task_flow_handoff_entries r
            WHERE r.entry_uuid=CONCAT(n.dedupe_key,'-review') AND r.task_flow_dedupe_key=?
              AND r.state='waiting' AND JSON_VALUE(r.proof_json,'$.case_key')=n.dedupe_key
              AND JSON_VALUE(r.proof_json,'$.notice_event_id')=n.id
              AND JSON_VALUE(r.proof_json,'$.email_obligation')='open'
              AND LENGTH(TRIM(JSON_VALUE(r.proof_json,'$.recovery_owner')))>0
              AND r.created_at > NOW() - INTERVAL 1 DAY
              AND CONVERT_TZ(STR_TO_DATE(LEFT(JSON_VALUE(r.proof_json,'$.next_check_at'),19),'%Y-%m-%dT%H:%i:%s'),
                  RIGHT(JSON_VALUE(r.proof_json,'$.next_check_at'),6),'+00:00') > UTC_TIMESTAMP())
          AND NOT EXISTS (SELECT 1 FROM ai_task_flow_events d WHERE d.dedupe_key=n.dedupe_key
            AND d.event='blocked_notice_worker_received' AND d.logged_at > NOW() - INTERVAL 1 DAY)
        ORDER BY n.id LIMIT 12", [NOTICE_PROJECT,NOTICE_PROJECT,NOTICE_PROJECT])->fetchAll(PDO::FETCH_COLUMN);
    // Match Workspaceboard's canonical AI Task Manager role, including a replacement session.
    $managers = noticeQuery($db, "SELECT session_id FROM workspaceboard_sessions
        WHERE workspace_key='ai' AND runtime_status='live'
          AND (LOWER(TRIM(title))='ai workspace task manager' OR LOWER(TRIM(display_name))='task manager')
        LIMIT 2")->fetchAll(PDO::FETCH_COLUMN);
    return ['cursors'=>$next,'opened'=>array_keys($opened),'pending'=>$pending,
        'manager'=>count($managers) === 1 ? $managers[0] : null];
}

function noticeAuditList(PDO $db): array {
    $rows = noticeQuery($db, "SELECT p.dedupe_key, p.packet_json, h.id, h.proof_json
        FROM ai_task_flow_handoff_entries h
        JOIN ai_task_flow_packets p ON h.entry_uuid=CONCAT(p.dedupe_key,'-sent')
        WHERE h.task_flow_dedupe_key=? AND h.state='closed_with_proof' AND p.archived_at IS NULL
          AND p.dedupe_key LIKE 'p14-notice-%'
          AND JSON_VALUE(p.packet_json,'$.decide_requests.decision.request_id') IS NOT NULL
          AND (JSON_VALUE(p.packet_json,'$.blocked_decision_audit.outcome.state') IS NULL
            OR JSON_VALUE(p.packet_json,'$.blocked_decision_audit.outcome.state')='pending')
          AND (JSON_VALUE(p.packet_json,'$.blocked_decision_audit.outcome.checked_at') IS NULL
            OR LEFT(JSON_VALUE(p.packet_json,'$.blocked_decision_audit.outcome.checked_at'),19)
                 < DATE_FORMAT(UTC_TIMESTAMP() - INTERVAL 5 MINUTE,'%Y-%m-%dT%H:%i:%s'))
        ORDER BY JSON_VALUE(p.packet_json,'$.blocked_decision_audit.outcome.checked_at'),h.id LIMIT 12", [NOTICE_PROJECT]);
    $cases=[];
    foreach ($rows as $row) {
        $packet=json_decode($row['packet_json'],true,512,JSON_THROW_ON_ERROR);
        $sent=json_decode($row['proof_json'],true,512,JSON_THROW_ON_ERROR);
        if (empty($sent['sent_uid']) || empty($sent['recipient']) || empty($sent['decision_url_sha256'])) continue;
        $cases[]=['case_key'=>$row['dedupe_key'],'sent_handoff'=>(int)$row['id'],
            'requests'=>$packet['decide_requests'],'recipient'=>$packet['decide_recipient'],
            'decision_url_sha256'=>$sent['decision_url_sha256']];
    }
    return $cases;
}

function noticeAuditRecord(PDO $db, array $data): array {
    $key=$data['case_key'];
    $outcome=$data['outcome'];
    if (!in_array($outcome['state'], ['pending','answered','already_resolved','expired','withdrawn'], true))
        throw new InvalidArgumentException('Unverified outcome');
    $db->beginTransaction();
    try {
        $row=noticeQuery($db,'SELECT packet_json FROM ai_task_flow_packets WHERE dedupe_key=? AND archived_at IS NULL FOR UPDATE',[$key])->fetch(PDO::FETCH_ASSOC);
        $packet=json_decode($row['packet_json']??'{}',true,512,JSON_THROW_ON_ERROR);
        $primary=$packet['decide_requests']['decision']??[];
        if (($primary['request_id']??null)!==$data['decision_request_id']
            || !in_array($outcome['request_id'],array_column($packet['decide_requests'],'request_id'),true))
            throw new RuntimeException('Decision revision changed');
        $old=$packet['blocked_decision_audit']??[];
        if (($old['decision_request_id']??null)===$primary['request_id']
            && !empty($old['outcome']['state']) && $old['outcome']['state']!=='pending') {
            $db->commit();
            return ['status'=>'recorded'];
        }
        $proofJson=noticeQuery($db,'SELECT proof_json FROM ai_task_flow_handoff_entries WHERE id=? AND entry_uuid=? AND task_flow_dedupe_key=? AND state=?',
            [$data['sent_handoff'],$key.'-sent',NOTICE_PROJECT,'closed_with_proof'])->fetchColumn();
        $sent=json_decode($proofJson?:'{}',true,512,JSON_THROW_ON_ERROR);
        if (!filter_var($sent['recipient']??null,FILTER_VALIDATE_EMAIL) || empty($sent['sent_uid']) || empty($sent['message_id'])
            || !hash_equals($sent['decision_url_sha256']??'',hash('sha256',$primary['link']))) throw new RuntimeException('Delivery receipt differs');
        $at=$sent['sent_at']??($packet['verified_legacy_sent_at']??null);
        $record=['decision_request_id'=>$primary['request_id'],'decision_link'=>$primary['link'],
            'sent_at'=>$at,'recipient'=>$sent['recipient'],'sent_uid'=>(int)$sent['sent_uid'],'message_id'=>$sent['message_id'],
            'sent_handoff'=>(int)$data['sent_handoff'],'outcome'=>$outcome];
        $packet['blocked_decision_audit']=$record;
        noticeQuery($db,'UPDATE ai_task_flow_packets SET packet_json=? WHERE dedupe_key=?',[json_encode($packet,JSON_THROW_ON_ERROR),$key]);
        if (($old['outcome']['state']??null)!==$outcome['state'] || ($old['decision_request_id']??null)!==$primary['request_id']) {
            // Keep the recipient-bound link in the canonical packet only.
            unset($record['decision_link']);
            noticeLog($db,$key,'blocked_decision_audit',$record);
        }
        $db->commit();
        return ['status'=>'recorded'];
    } catch (Throwable $e) {
        $db->rollBack();
        throw $e;
    }
}

function noticeMain(array $argv): void {
    require_once '/Users/werkstatt/ops/bootstrap.php';
    $db = get_event_pdo();
    $db->exec('USE koval_crm');
    $action = $argv[1] ?? '';
    if (in_array($action, ['poll','preview'], true)) {
        echo json_encode(noticePoll($db, $action === 'preview'), JSON_THROW_ON_ERROR), PHP_EOL;
    } elseif (in_array($action, ['enroll-current','preview-current'], true)) {
        echo json_encode(noticeEnrollCurrent($db, $action === 'preview-current'), JSON_THROW_ON_ERROR), PHP_EOL;
    } elseif ($action === 'audit-list') {
        echo json_encode(noticeAuditList($db), JSON_THROW_ON_ERROR), PHP_EOL;
    } elseif ($action === 'audit-record') {
        echo json_encode(noticeAuditRecord($db, json_decode(stream_get_contents(STDIN), true, 512, JSON_THROW_ON_ERROR)), JSON_THROW_ON_ERROR), PHP_EOL;
    } elseif ($action === 'received') {
        foreach (array_slice($argv, 2) as $key) {
            if (!preg_match('/^p14-notice-(board|flow)-[1-9][0-9]*$/D', $key)) throw new InvalidArgumentException('Invalid case');
            if (!noticeQuery($db, "SELECT id FROM ai_task_flow_events WHERE dedupe_key=? AND event='blocked_notice_opened' LIMIT 1", [$key])->fetchColumn()) throw new RuntimeException('Missing notice');
            noticeLog($db, $key, 'blocked_notice_worker_received', ['channel'=>'workspaceboard']);
        }
    } else {
        throw new InvalidArgumentException('Use poll, preview, enroll-current, preview-current, or received');
    }
}

if (realpath($argv[0]) === __FILE__) noticeMain($argv);
