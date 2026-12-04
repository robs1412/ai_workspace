<?php
declare(strict_types=1);

// Additional read-only bindings for the P25 observer. Never return decision URLs or mail contents.
require_once '/Users/werkstatt/ops/bootstrap.php';
$key = $argv[1] ?? '';
if (!preg_match('/^p14-notice-(board|flow)-([1-9][0-9]*)$/D', $key, $id)) exit(2);
$stmt = get_event_pdo()->prepare("SELECT p.packet_json, delivered.proof_json AS delivery, h.id AS no_send, h.proof_json,
    (SELECT details_json FROM koval_crm.ai_task_flow_events
     WHERE dedupe_key=p.dedupe_key AND event='blocked_notice_opened' ORDER BY id LIMIT 1) AS origin
    FROM koval_crm.ai_task_flow_packets p LEFT JOIN koval_crm.ai_task_flow_handoff_entries h
    ON h.entry_uuid=CONCAT(p.dedupe_key,'-no-send') AND h.state='no_action_closed'
    AND h.task_flow_dedupe_key='ai-project-p14-queue-decisions-20261109'
    LEFT JOIN koval_crm.ai_task_flow_handoff_entries delivered
    ON delivered.entry_uuid=CONCAT(p.dedupe_key,'-sent') AND delivered.state='closed_with_proof'
    AND delivered.task_flow_dedupe_key='ai-project-p14-queue-decisions-20261109'
    WHERE p.dedupe_key=? AND p.archived_at IS NULL");
$stmt->execute([$key]);
$row = $stmt->fetch(PDO::FETCH_ASSOC);
if (!$row) exit(1);
$p = json_decode($row['packet_json'], true, flags: JSON_THROW_ON_ERROR);
$origin = json_decode($row['origin'] ?? 'null', true);
$proof = json_decode($row['proof_json'] ?? 'null', true);
$a = $p['blocked_decision_audit'] ?? [];
$sent = json_decode($row['delivery'] ?? 'null', true);
$decision = $p['decide_requests']['decision'] ?? [];
$bound = ($origin['source'] ?? '') === $id[1] && (string)($origin['event_id'] ?? '') === $id[2]
    && !empty($origin['subject']);
$sourceVersion = null;
if ($bound) {
    $sql = $id[1] === 'board'
        ? "SELECT work_state,taskflow_key,blocker_text,owner_question,proof_marker FROM koval_crm.workspaceboard_session_work_state WHERE session_id=?"
        : "SELECT status,source_ref,verification_readback,approval_gates FROM koval_crm.ai_task_flow_packets WHERE dedupe_key=? AND archived_at IS NULL";
    $current = get_event_pdo()->prepare($sql);
    $current->execute([$origin['subject']]);
    $sourceVersion = $current->fetch(PDO::FETCH_NUM) ?: null;
}
$bindings = [$origin, $sourceVersion, $p['source_ref'] ?? '', $p['requester'] ?? '',
    $p['approval_gates'] ?? '', $p['creator_decision_manifest'] ?? null,
    $p['decide_requests'] ?? [], $p['decide_recipient'] ?? ''];
$recipient = get_event_pdo()->prepare("SELECT COUNT(*) FROM koval_crm.vtiger_users
    WHERE user_name=? AND LOWER(email1)=LOWER(?) AND status='Active' AND deleted=0");
$recipient->execute([$p['decide_recipient'] ?? '', $a['recipient'] ?? '']);
echo json_encode(['source_verified'=>$bound && $sourceVersion !== null,
    'canonical_case'=>preg_match('/^p14-notice-(board|flow)-[1-9][0-9]*$/D', $p['canonical_case'] ?? '')
        && $p['canonical_case'] !== $key ? $p['canonical_case'] : null,
    'fingerprint'=>hash('sha256', json_encode($bindings, JSON_THROW_ON_ERROR)),
    'revision'=>$decision['request_id'] ?? null, 'status'=>$p['status'] ?? null,
    'recipient_bound'=>(int)$recipient->fetchColumn() === 1
        && !empty($decision['link']) && $decision['link'] === ($a['decision_link'] ?? null)
        && (int)($a['sent_uid'] ?? 0)>0 && preg_match('/^<[^<>\s]+@[^<>\s]+>$/D',$a['message_id'] ?? '')
        && !empty($a['sent_at']) && strtotime($a['sent_at']) !== false
        && ($sent['decision_request_id'] ?? null) === ($decision['request_id'] ?? '')
        && ($sent['decision_host'] ?? '') === 'decide.koval.lan'
        && ($sent['case_key'] ?? null) === $key && (int)($sent['exact_review_link_count'] ?? 0) === 1,
    'no_send'=>$bound && ($proof['case_key'] ?? '') === $key
        && ($proof['email_obligation'] ?? '') === 'not_applicable_no_action'
        && trim($proof['no_send_reason'] ?? '') !== '' ? (int)$row['no_send'] : null
], JSON_THROW_ON_ERROR), PHP_EOL;
