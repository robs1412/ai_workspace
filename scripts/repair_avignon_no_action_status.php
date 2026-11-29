#!/usr/bin/env php
<?php
declare(strict_types=1);
// Correct only the exact Avignon closeout-guard defect; no mailbox changes.
require_once '/Users/werkstatt/ops/bootstrap.php';
$apply = in_array('--apply', $argv, true);
try {
    $pdo = get_event_pdo();
    $pdo->setAttribute(PDO::ATTR_ERRMODE, PDO::ERRMODE_EXCEPTION);
    $pdo->beginTransaction();
    $rows = $pdo->query("SELECT dedupe_key,source_ref,status,verification_readback,packet_json
        FROM koval_crm.ai_task_flow_packets
        WHERE owner_lane LIKE '%avignon%' AND archived_at IS NULL AND status='blocked'
          AND COALESCE(source_ref,'')<>'' AND COALESCE(workspaceboard_session,'')=''
          AND verification_readback IN ('logged-no-action','filed-previously-logged-to-handled')
        ORDER BY dedupe_key FOR UPDATE")->fetchAll(PDO::FETCH_ASSOC);
    if (!$apply) {
        $pdo->rollBack();
        echo json_encode(['apply'=>false,'candidate_count'=>count($rows)]),PHP_EOL;
        exit;
    }
    $update = $pdo->prepare("UPDATE koval_crm.ai_task_flow_packets SET status='no_action_closed',
        packet_json=:packet WHERE dedupe_key=:key AND status='blocked'");
    $audit = $pdo->prepare("INSERT INTO koval_crm.ai_task_flow_events
        (event,dedupe_key,status,details_json) VALUES ('avignon_no_action_status_repair',:key,'no_action_closed',:details)");
    $changed = 0;
    foreach ($rows as $row) {
        $packet = json_decode($row['packet_json'],true,512,JSON_THROW_ON_ERROR);
        $before = $packet;
        $packet['status'] = 'no_action_closed';
        $packet['result_email_required'] = 'false';
        $packet['recurrence_enabled'] = 'false';
        $update->execute([':packet'=>json_encode($packet,JSON_THROW_ON_ERROR),':key'=>$row['dedupe_key']]);
        if ($update->rowCount() !== 1) throw new RuntimeException('Concurrent state mismatch');
        $audit->execute([':key'=>$row['dedupe_key'],':details'=>json_encode([
            'reason'=>'Source-linked Avignon no-action classification was incorrectly blocked by task-link/email closeout requirements.',
            'authorization'=>'Sonat chat 2026-09-10; AI Manager input 5616',
            'before_packet'=>$before,'before_status'=>$row['status'],
            'after_status'=>'no_action_closed','source_ref'=>$row['source_ref'],
            'verification_readback'=>$row['verification_readback'],
            'mailbox_changed'=>false],JSON_THROW_ON_ERROR)]);
        $changed++;
    }
    $pdo->commit();
    echo json_encode(['apply'=>true,'changed'=>$changed,'audit_events'=>$changed,'mailbox_changed'=>false]),PHP_EOL;
} catch (Throwable $e) {
    if (isset($pdo) && $pdo->inTransaction()) $pdo->rollBack();
    fwrite(STDERR,'Repair failed: '.get_class($e).' code '.$e->getCode().PHP_EOL);
    exit(1);
}
