#!/usr/bin/env php
<?php
declare(strict_types=1);

// Read-only, exact-key projection. Never emit connection errors or packet bodies.
try {
    require_once '/Users/werkstatt/ops/bootstrap.php';
    $stmt = get_event_pdo()->prepare(
        'SELECT dedupe_key, status, workspaceboard_session, packet_json, archived_at
         FROM koval_crm.ai_task_flow_packets WHERE dedupe_key = ? LIMIT 1'
    );
    $stmt->execute(['taskflow-recovery-accountability-20260911']);
    $row = $stmt->fetch(PDO::FETCH_ASSOC);
    if (!$row || !empty($row['archived_at'])) {
        echo "{}\n";
        exit(0);
    }
    $packet = json_decode((string) $row['packet_json'], true, 512, JSON_THROW_ON_ERROR);
    echo json_encode([
        'dedupe_key' => $row['dedupe_key'],
        'status' => $row['status'],
        'workspaceboard_session' => $row['workspaceboard_session'],
        'supervisor_session' => $packet['supervisor_session'] ?? null,
        'recovery_session_ids' => $packet['recovery_session_ids'] ?? null,
        'next_check_at' => $packet['next_check_at'] ?? null,
    ], JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES) . PHP_EOL;
} catch (Throwable $error) {
    echo "{}\n";
    exit(1);
}
