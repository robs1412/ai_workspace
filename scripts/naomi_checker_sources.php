<?php
declare(strict_types=1);

if (PHP_SAPI !== 'cli') {
    http_response_code(404);
    exit;
}

require_once '/Users/werkstatt/ops/bootstrap.php';

try {
    if (($argv[1] ?? '') === 'work') {
        $sql = <<<'SQL'
SET STATEMENT max_statement_time=8 FOR
SELECT dedupe_key, status, scheduled_action, updated_at
FROM koval_crm.ai_task_flow_packets
WHERE dedupe_key LIKE 'naomi-%' OR responsible_worker_or_persona LIKE '%Naomi%'
ORDER BY updated_at DESC
LIMIT 40
SQL;
    } else {
        $sql = <<<'SQL'
SET STATEMENT max_statement_time=8 FOR
SELECT dedupe_key, status
FROM koval_crm.ai_task_flow_packets
WHERE dedupe_key LIKE 'naomi-accounting-pickup-%'
ORDER BY updated_at DESC
LIMIT 20
SQL;
    }

    $rows = get_event_pdo()->query($sql)->fetchAll(PDO::FETCH_ASSOC);
    echo json_encode($rows, JSON_THROW_ON_ERROR) . PHP_EOL;
} catch (Throwable $e) {
    fwrite(STDERR, "Naomi source status lookup failed.\n");
    exit(1);
}
