<?php
declare(strict_types=1);

// Only a final workflow handoff can release a specific, unchanged message.
function naomi_can_file(array $packet, array $handoff, string $id, string $digest): bool
{
    if (!in_array($packet['status'] ?? '', ['completed','closed_with_proof'], true)
        || !empty($packet['archived_at']) || ($handoff['state'] ?? '') !== 'completed'
        || empty($packet['dedupe_key']) || ($handoff['task_flow_dedupe_key'] ?? '') !== $packet['dedupe_key']) return false;
    $proof = json_decode($handoff['proof_json'] ?? '', true);
    $mail = $proof['filing'][$id] ?? null;
    if (!is_array($mail) || ($mail['gmail_id'] ?? null) !== $id || ($mail['sha256'] ?? null) !== $digest
        || ($mail['reply_required'] ?? null) !== false || ($mail['security_cleared'] ?? null) !== true
        || ($mail['open_items'] ?? null) !== 0 || ($mail['all_steps_verified'] ?? null) !== true
        || empty($mail['required_results']) || !is_array($mail['required_results'])) return false;
    if (!isset($mail['required_results']['QBO']) && !isset($mail['required_results']['BID'])) return false;
    foreach ($mail['required_results'] as $system => $result) {
        if (!is_string($system) || empty($result['record_id']) || ($result['verified'] ?? null) !== true) return false;
    }
    return true;
}

function naomi_filing_ready(PDO $db, array $row): bool
{
    $key = $row['taskflow_key'] ?? '';
    if (!$key || !str_starts_with($key,'naomi-accounting-pickup-')) return false;
    $q=$db->prepare("SELECT p.status,p.archived_at,p.dedupe_key,h.task_flow_dedupe_key,h.state,h.proof_json
        FROM koval_crm.ai_task_flow_packets p JOIN koval_crm.ai_task_flow_handoff_entries h
        ON h.task_flow_dedupe_key=p.dedupe_key WHERE p.dedupe_key=? AND p.intake_channel='naomi-accounting-poll'
        ORDER BY h.id DESC LIMIT 1");
    $q->execute([$key]);
    $record=$q->fetch(PDO::FETCH_ASSOC);
    return $record && naomi_can_file($record,$record,$row['gmail_id'],$row['sha256']);
}
