#!/usr/bin/env php
<?php
declare(strict_types=1);
if (PHP_SAPI !== 'cli') { http_response_code(403); exit; }
require_once __DIR__.'/naomi_filing_gate.php';
umask(0077);
ob_start();
try {
    $rows = json_decode(stream_get_contents(STDIN), true, flags: JSON_THROW_ON_ERROR);
    if (!is_array($rows) || count($rows) > 100) throw new RuntimeException('Invalid batch');
    $root = dirname(__DIR__) . '/.private/naomi-accounting';
    $control = json_decode(file_get_contents($root . '/intake-control.json'), true, flags: JSON_THROW_ON_ERROR);
    if (($control['email_paused'] ?? true) !== false || !empty($control['paused'])) {
        ob_end_clean(); echo json_encode(['ok'=>true,'results'=>[],'paused'=>true]), PHP_EOL; exit;
    }
    require '/Users/werkstatt/ops/bootstrap.php';
    $pdo = get_event_pdo();
    $pdo->setAttribute(PDO::ATTR_EMULATE_PREPARES, true);
    $eligible=[];
    foreach ($rows as $row) {
        $id = $row['gmail_id'] ?? '';
        if (!is_string($id) || !preg_match('/^[a-f0-9]+$/D', $id)) continue;
        $file = $root . '/' . $id . '.eml';
        if (!is_file($file) || !hash_equals(hash_file('sha256', $file), (string)($row['sha256'] ?? ''))) continue;
        if (naomi_filing_ready($pdo,$row)) $eligible[]=$row;
    }
    if (!$eligible) { ob_end_clean(); echo json_encode(['ok'=>true,'results'=>[]]), PHP_EOL; exit; }
    $config = require '/Users/werkstatt/Gmailconnector/gmail/config.php';
    require '/Users/werkstatt/Gmailconnector/gmail/lib/GmailApi.php';
    require_once '/Users/werkstatt/Gmailconnector/gmail/lib/NaomiOAuth.php';
    $gmail = NaomiOAuth::connect($config);
    if (($gmail->getProfile()['emailAddress'] ?? '') !== 'accounting@kovaldistillery.com') throw new RuntimeException('Wrong mailbox');
    $result = [];
    foreach ($eligible as $row) {
        if (!naomi_filing_ready($pdo,$row)) continue;
        $id = $row['gmail_id'];
        $before = $gmail->getMessageMetadata($id);
        $changed = in_array('INBOX', $before['labelIds'] ?? [], true);
        if ($changed) $gmail->archiveMessage($id);
        $after = $gmail->getMessageMetadata($id);
        if (in_array('INBOX', $after['labelIds'] ?? [], true)) throw new RuntimeException('Archive readback failed');
        $proof = ['gmail_id'=>$id,'archived'=>true,'changed'=>$changed,'verified_at'=>date(DATE_ATOM),'taskflow_key'=>$row['taskflow_key']??null,'handoff_id'=>$row['handoff_id']??null];
        file_put_contents($root . '/archive-log.jsonl', json_encode($proof) . "\n", FILE_APPEND | LOCK_EX);
        $result[] = $proof;
    }
    ob_end_clean(); echo json_encode(['ok'=>true,'results'=>$result]), "\n";
} catch (Throwable $e) {
    ob_end_clean(); fwrite(STDERR, "Archive failed; inspect exact source and durable intake proof. Retry is safe; credentials withheld.\n"); exit(1);
}
