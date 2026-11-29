<?php
declare(strict_types=1);
ini_set("serialize_precision", "-1");

// Run from the DIST checkout with one or more warehouse invoice numbers.
// Compares live warehouse totals with the saved, verified QBO invoice lines.
require 'lib/DistData.php';

$numbers = array_slice($argv, 1);
if (!$numbers || array_filter($numbers, static fn(string $id): bool => !ctype_digit($id))) {
    fwrite(STDERR, "Usage: php dist_qbo_reconcile_wh.php WH_INVOICE [WH_INVOICE ...]\n");
    exit(2);
}
$db = dist_db();
$stmt = $db->prepare("
    SELECT ih.QB_amount, l.qbo_doc_number, l.qbo_total, l.response_json
    FROM koval_distillery.invoice_history ih
    JOIN koval_crm.distribution_qbo_invoice_links l ON l.invoice_number = ih.invoice_number
    WHERE ih.invoice_number = ? AND ih.deleted = 0 AND ih.status = 1 AND l.status = 'created'
");
$cents = static fn(mixed $value): int => (int) round((float)$value * 100);
$failed = false;
foreach ($numbers as $number) {
    $stmt->bind_param('s', $number);
    $stmt->execute();
    $link = $stmt->get_result()->fetch_assoc();
    $header = dist_wh_invoice_header($db, $number);
    if (!$link || !$header) {
        echo json_encode(['wh' => $number, 'error' => 'No finalized WH invoice with a created QBO link']), PHP_EOL;
        $failed = true;
        continue;
    }
    $qbo = json_decode($link['response_json'] ?? '', true);
    $charges = ['176' => [], '185' => [], '198' => []];
    foreach ($qbo['Line'] ?? [] as $line) {
        $item = $line['SalesItemLineDetail']['ItemRef']['value'] ?? '';
        if (array_key_exists($item, $charges)) {
            $charges[$item][] = $cents($line['Amount'] ?? 0);
        }
    }
    $warehouseLines = dist_wh_invoice_lines($db, $number);
    $warehouse = $cents(dist_wh_invoice_totals($header, $warehouseLines)['total']);
    $adjusted = $warehouse + array_sum(array_map('array_sum', $charges));
    $total = $cents($link['qbo_total']);
    $capitol = (int)$header['accountid'] === 78845;
    $accountId = (int)$header['accountid'];
    $accountStmt = $db->prepare('SELECT enabled FROM koval_crm.account_self_distribution WHERE account_id = ? LIMIT 1');
    $accountStmt->bind_param('i', $accountId);
    $accountStmt->execute();
    $accountRow = $accountStmt->get_result()->fetch_assoc();
    $selfDistribution = (int)($accountRow['enabled'] ?? 0) === 1;
    $accountStmt->close();
    $liters = 0.0;
    $validVolume = true;
    foreach ($warehouseLines as $line) {
        $bottles = (float)($line['Bottles'] ?? 0);
        $size = (float)($line['Bottle Size'] ?? 0);
        if ($bottles <= 0 || $size <= 0) {
            $validVolume = false;
        }
        $liters += $bottles * $size / 1000;
    }
    $expectedSpirit = $cents($liters * 0.8586);
    $expectedAdmin = $cents($liters * 0.02906);
    $ok = $charges['176'] === ($selfDistribution ? [] : [1500])
        && count($charges['185']) === (int)$capitol
        && count($charges['198']) === (int)$capitol
        && (!$capitol || ($validVolume && $liters > 0
            && $charges['185'] === [$expectedSpirit]
            && $charges['198'] === [$expectedAdmin]))
        && isset($qbo['TotalAmt'])
        && $cents($qbo['TotalAmt']) === $total
        && $cents($link['QB_amount']) === $total
        && $adjusted === $total;
    echo json_encode([
        'wh' => $number,
        'po' => $header['po_number'],
        'qbo' => $link['qbo_doc_number'],
        'warehouse_total' => $warehouse / 100,
        'packaging' => array_sum($charges['176']) / 100,
        'self_distribution' => $selfDistribution,
        'wi_spirit' => array_sum($charges['185']) / 100,
        'wi_admin' => array_sum($charges['198']) / 100,
        'wi_liters' => $capitol ? $liters : null,
        'wi_expected_spirit' => $capitol ? $expectedSpirit / 100 : null,
        'wi_expected_admin' => $capitol ? $expectedAdmin / 100 : null,
        'qbo_total' => $total / 100,
        'unexplained_delta' => ($total - $adjusted) / 100,
        'reconciled' => $ok,
    ]), PHP_EOL;
    $failed = $failed || !$ok;
}
exit($failed ? 1 : 0);
