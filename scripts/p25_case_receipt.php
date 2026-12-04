<?php
declare(strict_types=1);

// Read only: display the current packet revision alongside its recorded audit.
require_once '/Users/werkstatt/ops/bootstrap.php';
$key = $argv[1] ?? '';
if (!preg_match('/^p14-notice-[a-zA-Z0-9_-]{1,110}$/D', $key)) {
    fwrite(STDERR, "Usage: php scripts/p25_case_receipt.php P14_NOTICE_KEY\n");
    exit(2);
}
$stmt = get_event_pdo()->prepare("SELECT p.packet_json, p.status, h.id AS receipt_id, h.proof_json
    FROM koval_crm.ai_task_flow_packets p
    LEFT JOIN koval_crm.ai_task_flow_handoff_entries h ON h.entry_uuid=CONCAT(p.dedupe_key,'-sent')
        AND h.task_flow_dedupe_key='ai-project-p14-queue-decisions-20261109' AND h.state='closed_with_proof'
    WHERE p.dedupe_key=? AND p.archived_at IS NULL");
$stmt->execute([$key]);
$row = $stmt->fetch(PDO::FETCH_ASSOC);
if (!$row) {
    fwrite(STDERR, "No active packet for the supplied key.\n");
    exit(1);
}
$packet = json_decode($row['packet_json'], true, 512, JSON_THROW_ON_ERROR);
$sent = json_decode($row['proof_json'] ?? '{}', true, 512, JSON_THROW_ON_ERROR);
$current = $packet['decide_requests']['decision'] ?? [];
$audit = $packet['blocked_decision_audit'] ?? [];
$revision = $current['request_id'] ?? null;
$matches = $revision && !empty($current['link']) && !empty($sent['sent_uid']) && !empty($sent['message_id'])
    && !empty($sent['recipient']) && hash_equals($sent['decision_url_sha256'] ?? '', hash('sha256', $current['link']))
    && ($audit['decision_request_id'] ?? null) === $revision
    && (int)($audit['sent_handoff'] ?? 0) === (int)$row['receipt_id']
    && ($audit['recipient'] ?? null) === $sent['recipient']
    && ($audit['message_id'] ?? null) === $sent['message_id']
    && (int)($audit['sent_uid'] ?? 0) === (int)$sent['sent_uid'];
echo json_encode(['case'=>$key, 'source'=>$packet['source_ref'] ?? null, 'status'=>$row['status'],
    'owner'=>$packet['responsible_worker_or_persona'] ?? $packet['owner_lane'] ?? null,
    'revision'=>$revision, 'sent_handoff'=>$row['receipt_id'], 'recorded_audit_matches'=>$matches,
    'last_observed'=>$matches ? ($audit['outcome']['state'] ?? null) : null,
    'checked_at'=>$matches ? ($audit['outcome']['checked_at'] ?? null) : null,
    'next_check_at'=>$packet['next_check_at'] ?? null], JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES), PHP_EOL;
