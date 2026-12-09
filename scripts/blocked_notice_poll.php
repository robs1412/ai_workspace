<?php
declare(strict_types=1);

// Both event streams are append-only. Keep discovery and its cursor in one transaction.
const NOTICE_PROJECT = 'ai-project-p14-queue-decisions-20261109';
const BOARD_STATES = "event IN ('record_work_state','closed_unfinished_work_state_reconcile','superseded_ops_worker_dispatch')";
const BOARD_STATE = "CASE WHEN event='closed_unfinished_work_state_reconcile' THEN 'blocked' WHEN event='superseded_ops_worker_dispatch' THEN 'closed_with_proof' ELSE JSON_UNQUOTE(JSON_EXTRACT(details_json,'$.work_state')) END";

function noticeQuery(PDO $db, string $sql, array $params = []): PDOStatement {
    if (str_starts_with(ltrim($sql), 'SELECT') && str_contains($sql, 'ai_task_flow_events')
        && $db->getAttribute(PDO::ATTR_DRIVER_NAME) === 'mysql') {
        static $historyByConnection;
        $historyByConnection ??= new WeakMap();
        $historyByConnection[$db] ??= (bool) $db->query("SELECT 1 FROM information_schema.TABLES
            WHERE TABLE_SCHEMA = 'koval_crm' AND TABLE_NAME = 'ai_task_flow_events_history' AND TABLE_TYPE = 'VIEW'")->fetchColumn();
        if ($historyByConnection[$db]) {
            $sql = str_replace('ai_task_flow_events', 'koval_crm.ai_task_flow_events_history', $sql);
            $previous = $db->getAttribute(PDO::ATTR_EMULATE_PREPARES);
            $db->setAttribute(PDO::ATTR_EMULATE_PREPARES, true);
            try {
                $stmt = $db->prepare($sql);
            } finally {
                $db->setAttribute(PDO::ATTR_EMULATE_PREPARES, $previous);
            }
        }
    }
    $stmt ??= $db->prepare($sql);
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

function noticeAuditList(PDO $db, ?string $key = null): array {
    $filter = $key === null ? '' : ' AND p.dedupe_key = ?';
    $cadence = $key === null ? "AND (JSON_VALUE(p.packet_json,'$.blocked_decision_audit.outcome.checked_at') IS NULL
            OR LEFT(JSON_VALUE(p.packet_json,'$.blocked_decision_audit.outcome.checked_at'),19)
                 < DATE_FORMAT(UTC_TIMESTAMP() - INTERVAL 5 MINUTE,'%Y-%m-%dT%H:%i:%s'))" : '';
    $rows = noticeQuery($db, "SELECT p.dedupe_key, p.packet_json, h.id, h.proof_json
        FROM ai_task_flow_handoff_entries h
        JOIN ai_task_flow_packets p ON h.entry_uuid=CONCAT(p.dedupe_key,'-sent')
        WHERE h.task_flow_dedupe_key=? AND h.state='closed_with_proof' AND p.archived_at IS NULL
          AND p.dedupe_key LIKE 'p14-notice-%'
          AND JSON_VALUE(p.packet_json,'$.decide_requests.decision.request_id') IS NOT NULL
          AND (JSON_VALUE(p.packet_json,'$.blocked_decision_audit.outcome.state') IS NULL
            OR JSON_VALUE(p.packet_json,'$.blocked_decision_audit.outcome.state')='pending')
          $cadence $filter
        ORDER BY JSON_VALUE(p.packet_json,'$.blocked_decision_audit.outcome.checked_at'),h.id LIMIT 12",
        $key === null ? [NOTICE_PROJECT] : [NOTICE_PROJECT,$key]);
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

function noticeDecisionOrigin(PDO $db, string $key): array {
    $json=noticeQuery($db,"SELECT details_json FROM ai_task_flow_events
        WHERE dedupe_key=? AND event='blocked_notice_opened' ORDER BY id LIMIT 1",[$key])->fetchColumn();
    return $json ? json_decode($json,true,512,JSON_THROW_ON_ERROR) : [];
}

function noticeUpdateDecisionPacket(PDO $db, string $key, array $packet, string $status, string $note): void {
    $packet['status']=$status;
    $packet['next_update']=$note;
    noticeQuery($db,'UPDATE ai_task_flow_packets SET status=?,next_update=?,packet_json=? WHERE dedupe_key=?',
        [$status,$note,json_encode($packet,JSON_THROW_ON_ERROR),$key]);
    noticeQuery($db,'INSERT INTO ai_task_flow_events (dedupe_key,event,status,details_json) VALUES (?,?,?,?)',
        [$key,'creator_decision_work_state',$status,json_encode(['next_update'=>$note],JSON_THROW_ON_ERROR)]);
}

function noticeLinkDecisionWait(PDO $db, string $case, array $record, string $note): void {
    $origin=noticeDecisionOrigin($db,$case);
    $source=$origin['source']??null;
    $subject=$origin['subject']??'';
    $state=$record['outcome']['state'];
    $pending=$state==='pending';
    $answered=in_array($state,['answered','already_resolved'],true);
    $sentAt=strtotime($record['sent_at']);
    $check=(new DateTimeImmutable($pending ? '+1 day' : '+5 minutes',new DateTimeZone('America/Chicago')))
        ->format('Y-m-d H:i:s');
    $marker=['case_key'=>$case,'request_id'=>$record['decision_request_id'],'sent_handoff'=>$record['sent_handoff']];
    $taskKey=$source==='flow' ? $subject : '';
    $task=$taskKey ? noticeQuery($db,'SELECT * FROM ai_task_flow_packets
        WHERE dedupe_key=? AND archived_at IS NULL FOR UPDATE',[$taskKey])->fetch(PDO::FETCH_ASSOC) : null;
    $session=$source==='board' ? $subject : ($task['workspaceboard_session']??'');
    $board=$session ? noticeQuery($db,'SELECT * FROM workspaceboard_session_work_state
        WHERE session_id=? FOR UPDATE',[$session])->fetch(PDO::FETCH_ASSOC) : null;
    $episode=$board && $board['work_state']==='blocked' ? noticeCurrentEpisode($db,$session) : null;
    $event=$episode ? noticeQuery($db,'SELECT UNIX_TIMESTAMP(logged_at) FROM workspaceboard_events WHERE id=?',[$episode])->fetchColumn() : null;
    $matchingBoard=$board && ($source==='board' ? (int)$episode===(int)$origin['event_id']
        : $board['taskflow_key']===$taskKey) && $event && (int)$event<=$sentAt;
    if ($source==='board' && $board) {
        $taskKey=$board['taskflow_key'];
        $opened=noticeQuery($db,'SELECT details_json FROM workspaceboard_events WHERE id=? AND session_id=?',
            [$origin['event_id'],$session])->fetchColumn();
        $openedKey=$opened ? (json_decode($opened,true,512,JSON_THROW_ON_ERROR)['taskflow_key']??'') : '';
        $matchingBoard=$matchingBoard && ($openedKey==='' || $openedKey===$taskKey);
        $task=$taskKey ? noticeQuery($db,'SELECT * FROM ai_task_flow_packets
            WHERE dedupe_key=? AND archived_at IS NULL FOR UPDATE',[$taskKey])->fetch(PDO::FETCH_ASSOC) : null;
    }
    $matchingTask=false;
    if ($task && $taskKey!==$case) {
        $taskPacket=json_decode($task['packet_json'],true,512,JSON_THROW_ON_ERROR);
        $existing=$taskPacket['awaiting_decision']??null;
        $taskEvent=noticeQuery($db,"SELECT id,status,UNIX_TIMESTAMP(logged_at) AS epoch FROM ai_task_flow_events
            WHERE dedupe_key=? AND status IS NOT NULL AND status<>'' ORDER BY id DESC LIMIT 1",[$taskKey])->fetch(PDO::FETCH_ASSOC);
        $matchingTask=($source==='flow' || ($matchingBoard && $task['workspaceboard_session']===$session))
            && $taskEvent && $taskEvent['status']==='blocked' && (int)$taskEvent['epoch']<=$sentAt;
        if ($source==='flow' && $matchingTask) {
            // A later blocked heartbeat stays in the same episode; a new block does not.
            $prior=noticeQuery($db,"SELECT id FROM ai_task_flow_events WHERE dedupe_key=? AND id>?
                AND status IS NOT NULL AND status NOT IN ('','blocked') LIMIT 1",[$taskKey,$origin['event_id']])->fetchColumn();
            $matchingTask=(int)$taskEvent['id']>=(int)$origin['event_id'] && $prior===false;
        }
        if (($pending || $answered) && $matchingTask && $task['status']==='blocked') {
            if ($pending) $taskPacket['awaiting_decision']=$marker;
            else unset($taskPacket['awaiting_decision']);
            $taskPacket['next_check_at']=$check;
            noticeUpdateDecisionPacket($db,$taskKey,$taskPacket,$pending ? 'waiting_owner_decision' : 'waiting',$note);
        } elseif (!$pending && $existing===$marker && $task['status']==='waiting_owner_decision') {
            unset($taskPacket['awaiting_decision']);
            $taskPacket['next_check_at']=$check;
            noticeUpdateDecisionPacket($db,$taskKey,$taskPacket,'waiting',$note);
        }
    }
    if (!$board) return;
    $details=json_decode($board['details_json']?:'{}',true,512,JSON_THROW_ON_ERROR);
    if (($pending || $answered) && $matchingBoard && ($source==='board' || $matchingTask)) {
        if ($pending) $details['awaiting_decision']=$marker;
        else unset($details['awaiting_decision']);
        $details['decision_prior_blocker']=['text'=>$board['blocker_text'],'question'=>$board['owner_question'],
            'escalation_persona'=>$board['escalation_persona']];
    } elseif (!$pending && ($details['awaiting_decision']??null)===$marker && $board['work_state']==='waiting') {
        unset($details['awaiting_decision']);
    } else {
        return;
    }
    noticeQuery($db,"UPDATE workspaceboard_session_work_state SET work_state='waiting',proof_marker=?,blocker_text='',
        owner_question='',escalation_persona='',next_check_at=?,closed_at=NULL,details_json=? WHERE session_id=?",
        [$note,$check,json_encode($details,JSON_THROW_ON_ERROR),$session]);
    noticeQuery($db,"INSERT INTO workspaceboard_events (event,session_id,details_json) VALUES ('record_work_state',?,?)",
        [$session,json_encode(['session_id'=>$session,'work_state'=>'waiting','taskflow_key'=>$board['taskflow_key'],
            'title'=>$board['title'],'workspace_key'=>$board['workspace_key'],'owner_label'=>$board['owner_label'],
            'output_channel'=>$board['output_channel'],'proof_marker'=>$note,'blocker_text'=>'','owner_question'=>'',
            'escalation_persona'=>'','next_check_at'=>$check,'details'=>$details],JSON_THROW_ON_ERROR)]);
}

function noticeAuditRecord(PDO $db, array $data): array {
    $key=$data['case_key'];
    $outcome=$data['outcome'];
    if (!in_array($outcome['state'], ['pending','answered','already_resolved','expired','withdrawn'], true))
        throw new InvalidArgumentException('Unverified outcome');
    $db->beginTransaction();
    try {
        $row=noticeQuery($db,'SELECT status,packet_json FROM ai_task_flow_packets WHERE dedupe_key=? AND archived_at IS NULL FOR UPDATE',[$key])->fetch(PDO::FETCH_ASSOC);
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
        $validDelivery = is_string($at) && preg_match('/^\d{4}-\d{2}-\d{2}T[0-9:]+(?:Z|[+-]\d{2}:\d{2})$/D',$at)
            && strtotime($at)!==false && (int)$sent['sent_uid']>0 && preg_match('/^<[^<>\s]+@[^<>\s]+>$/D',$sent['message_id']);
        $pending=$outcome['state']==='pending';
        $note = $pending ? 'Awaiting decision. Verified Sent (H'.$record['sent_handoff'].').' :
            (in_array($outcome['state'],['answered','already_resolved'],true)
                ? 'Decision received. The source owner must verify the reply and approval conditions before acting.'
                : 'Decision '.$outcome['state'].'. The source owner must review the next step.');
        if ($validDelivery && $pending && in_array($row['status'],['blocked','waiting','review_ready','captured','working'],true)) {
            noticeUpdateDecisionPacket($db,$key,$packet,'waiting_owner_decision',$note);
        } elseif (!$pending && $row['status']==='waiting_owner_decision') {
            noticeUpdateDecisionPacket($db,$key,$packet,'waiting',$note);
        } else {
            noticeQuery($db,'UPDATE ai_task_flow_packets SET packet_json=? WHERE dedupe_key=?',[json_encode($packet,JSON_THROW_ON_ERROR),$key]);
        }
        if ($validDelivery && !in_array($row['status'],['closed_with_proof','no_action_closed','completed'],true)) {
            noticeLinkDecisionWait($db,$key,$record,$note);
        }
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
        echo json_encode(noticeAuditList($db, $argv[2] ?? null), JSON_THROW_ON_ERROR), PHP_EOL;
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
