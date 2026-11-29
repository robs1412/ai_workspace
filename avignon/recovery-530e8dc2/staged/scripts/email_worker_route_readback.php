#!/usr/bin/env php
<?php
/** Exact, read-only canonical route lookup. Never installs tables or writes state. */
declare(strict_types=1);
require_once '/Users/werkstatt/ops/bootstrap.php';
try {
    $request = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
    $key = trim((string) ($request['dedupe_key'] ?? ''));
    if ($key === '') { throw new InvalidArgumentException('dedupe_key required'); }
    $stmt = get_event_pdo()->prepare('SELECT packet_json FROM koval_crm.ai_task_flow_packets WHERE dedupe_key = ? LIMIT 1');
    $stmt->execute([$key]);
    $raw = $stmt->fetchColumn();
    echo json_encode(['ok' => true, 'packet' => $raw === false ? null : json_decode($raw, true, flags: JSON_THROW_ON_ERROR)], JSON_THROW_ON_ERROR);
} catch (Throwable $error) {
    // Do not expose connection details or source content in errors.
    echo json_encode(['ok' => false, 'error' => get_class($error)]);
    exit(1);
}
