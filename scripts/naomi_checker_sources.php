<?php
declare(strict_types=1);
if(PHP_SAPI!=='cli'){http_response_code(404);exit;}
require_once '/Users/werkstatt/ops/bootstrap.php';
try{
 if(($argv[1]??'')==='work'){
  $s=get_event_pdo()->query("SELECT dedupe_key,status,scheduled_action,updated_at FROM koval_crm.ai_task_flow_packets WHERE (dedupe_key LIKE 'naomi-%' OR responsible_worker_or_persona LIKE '%Naomi%') ORDER BY updated_at DESC LIMIT 40");
  echo json_encode($s->fetchAll(PDO::FETCH_ASSOC),JSON_THROW_ON_ERROR).PHP_EOL;exit;
 }
 $s=get_event_pdo()->query("SELECT dedupe_key,status FROM koval_crm.ai_task_flow_packets WHERE dedupe_key LIKE 'naomi-accounting-pickup-%' ORDER BY updated_at DESC LIMIT 20");
 echo json_encode($s->fetchAll(PDO::FETCH_ASSOC),JSON_THROW_ON_ERROR).PHP_EOL;
}catch(Throwable $e){fwrite(STDERR,"Naomi source status lookup failed.\n");exit(1);}
