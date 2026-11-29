<?php
declare(strict_types=1);
require '/Users/werkstatt/ops/bootstrap.php';
$root = '/Users/werkstatt/ai_workspace/avignon';
$result = json_decode(file_get_contents($root.'/state/recovery-maria-20260915/staged-result.json'), true, flags: JSON_THROW_ON_ERROR);
$key = 'avignon-direct-owner-sonat-CALbLtzyXVqtmpUGHOJ7RZnxUOe5Y5AC5EUTxFMJQcXusuoCidQ-mail-gmail-com';
$pdo = get_event_pdo();
$q = $pdo->prepare('SELECT status,packet_json FROM koval_crm.ai_task_flow_packets WHERE dedupe_key=?');
$q->execute([$key]);
$current = $q->fetch(PDO::FETCH_ASSOC);
if (!$current || !in_array($current['status'], ['review_ready','blocked'], true)) { throw new RuntimeException('Concurrent task status changed; review before writing.'); }
$packet = json_decode($current['packet_json'], true, flags: JSON_THROW_ON_ERROR);
$packet['status']='blocked';
$packet['workspaceboard_session']='a129cd8a';
$packet['blocker_text']=$result['blocker_text'];
$packet['owner_question']=$result['owner_question'];
$packet['output_channel']='email';
$packet['escalation_persona']='Avignon';
$packet['next_update']='Coordinator6e7f8b17: route approved mailbox operator to verify current Sent/source thread and deliver staged answer if undelivered. No source closeout without delivery proof.';
$packet['recovery_delivery']=$result;
$packet['verification_readback'].=' '.$result['verification_marker'].': exact source question recovered from handoff3765; concise answer staged; live mailbox delivery unverified.';
function record_payload(string $script, array $payload): void {
    $proc=proc_open(['php',$script,'record'],[0=>['pipe','r'],1=>['pipe','w'],2=>['pipe','w']],$pipes);
    fwrite($pipes[0],json_encode($payload,JSON_UNESCAPED_SLASHES));fclose($pipes[0]);
    $out=stream_get_contents($pipes[1]);fclose($pipes[1]);
    $err=stream_get_contents($pipes[2]);fclose($pipes[2]);
    $code=proc_close($proc); if($code!==0) throw new RuntimeException('Recorder failed: '.$code);
    echo $out;
}
record_payload('/Users/werkstatt/ai_workspace/scripts/task_flow_mysql_recorder.php',['event'=>'maria_recovery_delivery_access_blocked','packet'=>$packet]);
record_payload('/Users/werkstatt/ai_workspace/scripts/handoff_mysql_recorder.php',[
 'workspace'=>'avignon','repo_path'=>$root,'task_flow_dedupe_key'=>$key,'workspaceboard_session'=>'a129cd8a','state'=>'blocked','author'=>'Avignon','agent'=>'a129cd8a',
 'summary'=>'Maria activity answer staged for Sonat in original August26 thread. Verified workbook remains responsive to the question; handoff3765 supplies source wording and reconciled counts. Current Sent duplicate check and delivery cannot be verified through available approved access. No new email sent or source filed.',
 'next_step'=>$packet['next_update'],'blocker'=>$result['blocker_text'],'proof'=>$result,
 'metadata'=>['coordinator_session'=>'6e7f8b17','classification'=>'routed-needs-owner-question','output_channel'=>'email','escalation_persona'=>'Avignon','owner_question'=>$result['owner_question']],
 'sources'=>[['type'=>'message_id','value'=>$result['source_ref']],['type'=>'artifact','value'=>$result['artifact_url'],'url'=>$result['artifact_url'],'label'=>'Verified Maria activity workbook']]
]);
$q->execute([$key]);$readback=$q->fetch(PDO::FETCH_ASSOC);$read=json_decode($readback['packet_json'],true);
echo json_encode(['verified_status'=>$readback['status'],'workspaceboard_session'=>$read['workspaceboard_session'],'marker'=>$read['recovery_delivery']['verification_marker']],JSON_UNESCAPED_SLASHES),PHP_EOL;
