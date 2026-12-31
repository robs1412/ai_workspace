<?php
require dirname(__DIR__).'/scripts/naomi_filing_gate.php';
$p=['status'=>'completed','dedupe_key'=>'k'];
$proof=['gmail_id'=>'abc','sha256'=>'digest','reply_required'=>false,'security_cleared'=>true,'open_items'=>0,'all_steps_verified'=>true,'required_results'=>['QBO'=>['record_id'=>2,'verified'=>true],'BID'=>['record_id'=>1,'verified'=>true]]];
function allowed($p,$mail) {
    return naomi_can_file($p,['state'=>'completed','task_flow_dedupe_key'=>'k','proof_json'=>json_encode(['filing'=>['abc'=>$mail]])],'abc','digest');
}
if (!allowed($p,$proof) || allowed(['status'=>'waiting']+$p,$proof)) exit(1);
foreach ($proof as $k=>$v) {
    $bad=$proof;unset($bad[$k]);
    if (allowed($p,$bad)) exit(2);
}
foreach (['reply_required'=>true,'open_items'=>1,'sha256'=>'changed','security_cleared'=>false] as $k=>$v)
    if (allowed($p,[$k=>$v]+$proof)) exit(3);
$proof['required_results']['BID']['verified']=false;
if (allowed($p,$proof)) exit(4);
echo "Filing checks passed\n";
