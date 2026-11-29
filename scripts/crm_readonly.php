#!/usr/bin/env php
<?php
declare(strict_types=1);
/** Fixed, bounded CRM reads for Robert's Codex lane. Never accepts SQL or a database target. */
function crm_safe_text(?string $text): string {
    $text=strip_tags($text ?? '');
    if (preg_match('/password|api[ _-]?key|access[ _-]?token|refresh[ _-]?token|client[ _-]?secret|verification code|one.time code|BEGIN .*PRIVATE KEY/i',$text)) return '[Sensitive text withheld; inspect original privately]';
    $text=preg_replace('~https?://\S+~i','[link in original]', $text);
    return mb_substr($text,0,1500);
}
function crm_link(string $kind,int $id): string {
    $base='https://www.koval-distillery.com/portal/#/';
    return match($kind) {
        'account'=>$base.'relationship-management/account/view/'.$id,
        'contact'=>$base.'relationship-management/contact/view/'.$id,
        'project'=>$base.'project-management/project/view/'.$id,
        'activity'=>'https://www.koval-distillery.com/ops/tasks.php?task_id='.$id,
        'order'=>'https://www.koval-distillery.com/order/review-order.php?id='.$id,
        default=>throw new InvalidArgumentException('Unknown link type'),
    };
}
function crm_request(array $input): array {
    $action=$input['action'] ?? 'catalog';
    if (!in_array($action,['catalog','search','account'],true)) throw new InvalidArgumentException('Use catalog, search, or account.');
    if (array_diff(array_keys($input),['action','query','account_id','limit','search_by'])) throw new InvalidArgumentException('Unsupported request fields.');
    if (!in_array($input['search_by'] ?? 'auto',['auto','account','contact'],true)) throw new InvalidArgumentException('Invalid search_by');
    $limit=$input['limit'] ?? 20;
    if (!is_int($limit) || $limit<1 || $limit>50) throw new InvalidArgumentException('Limit must be 1 to 50.');
    if ($action==='account' && (!is_int($input['account_id'] ?? null) || $input['account_id']<1)) throw new InvalidArgumentException('A positive exact account_id is required.');
    if ($action==='search' && (!is_string($input['query'] ?? null) || mb_strlen(trim($input['query']))<2 || mb_strlen($input['query'])>120)) throw new InvalidArgumentException('Search needs 2 to 120 characters.');
    return [$action,$limit];
}
function crm_fetch(PDO $pdo,string $sql,array $params=[]): array {
    if (!preg_match('/^SELECT\s/i',$sql)) throw new LogicException('Read-only query required');
    $s=$pdo->prepare($sql);$s->execute($params);return $s->fetchAll(PDO::FETCH_ASSOC);
}
function crm_section(PDO $pdo,string $sql,array $params,int $limit,string $kind,string $idColumn): array {
    try {
        $rows=crm_fetch($pdo,$sql,$params);$more=count($rows)>$limit;$rows=array_slice($rows,0,$limit);
        foreach($rows as &$row) {
            $row['source_url']=crm_link($kind,(int)$row[$idColumn]);
            foreach($row as $key=>&$value) if(is_string($value) && $key!=='source_url') $value=crm_safe_text($value);
        }
        return ['status'=>'ok','rows'=>$rows,'returned'=>count($rows),'has_more'=>$more];
    } catch(PDOException $e) { return ['status'=>'unavailable','rows'=>[],'reason'=>'Source query unavailable; do not infer no records.']; }
}
function crm_run(array $input): array {
    [$action,$limit]=crm_request($input);
    require_once '/Users/werkstatt/ops/bootstrap.php';
    $pdo=get_event_pdo();$pdo->setAttribute(PDO::ATTR_ERRMODE,PDO::ERRMODE_EXCEPTION);
    $pdo->exec('SET SESSION max_statement_time=10');
    $pdo->exec('SET TRANSACTION READ ONLY');
    $pdo->exec('START TRANSACTION WITH CONSISTENT SNAPSHOT');
    try {
        $result=['ok'=>true,'source'=>'existing application database connection','source_mode'=>'live_query',
                 'queried_at_utc'=>gmdate('c'),'backup_snapshot_at'=>null,
                 'freshness_note'=>'Query time is not a backup date. Row modification and source-pull dates describe individual records, not bank settlement or external sync freshness.',
                 'read_only_transaction'=>true,'action'=>$action];
        if($action==='catalog') {
            $tables=['vtiger_account','vtiger_contactdetails','contact2account','vtiger_activity','vtiger_seactivityrel','vtiger_project','order_orders','order_confirmed_orders','order_satla_portal_invoice_readbacks','account_self_distribution'];
            $placeholders=implode(',',array_fill(0,count($tables),'?'));
            $result['tables']=crm_fetch($pdo,"SELECT TABLE_NAME AS table_name,TABLE_ROWS AS estimated_rows,ENGINE AS engine FROM information_schema.TABLES WHERE TABLE_SCHEMA='koval_crm' AND TABLE_NAME IN ($placeholders) ORDER BY TABLE_NAME",$tables);
            $result['coverage']=['account_name_and_contact_search','account_profile','linked_business_contacts','recent_account_activities','open_account_tasks','linked_projects','review_orders','SATLA_source_readbacks'];
            $result['limitations']=['Allowlisted CRM context, not arbitrary SQL or every database table.','Backup environment identity and snapshot timestamp are not yet verified.','Financial balances and settlement must use live QBO/BID/bank domain evidence.'];
        } elseif($action==='search') {
            $query=trim($input['query']);$like='%'.strtr($query,['!'=>'!!','%'=>'!%','_'=>'!_']).'%';$n=$limit+1;
            $select="SELECT a.accountid,a.accountname,a.account_type,b.bill_city,b.bill_state,b.bill_street,e.modifiedtime AS record_modified_at FROM koval_crm.vtiger_account a JOIN koval_crm.vtiger_crmentity e ON e.crmid=a.accountid AND e.deleted=0 LEFT JOIN koval_crm.vtiger_accountbillads b ON b.accountaddressid=a.accountid";
            $by=$input['search_by'] ?? 'auto';
            $result['accounts']=['status'=>'ok','rows'=>[],'returned'=>0,'has_more'=>false];
            if($by!=='contact') $result['accounts']=crm_section($pdo,$select." WHERE a.accountname LIKE ? ESCAPE '!' ORDER BY (a.accountname=?) DESC,a.accountname,a.accountid LIMIT $n",[$like,$query],$limit,'account','accountid');
            $result['search_scope']='account name';
            if($by==='contact' || ($by==='auto' && $result['accounts']['status']==='ok' && !$result['accounts']['rows'])) {
                $result['search_scope']='contact name/email, maximum 51 matching contacts';
                $contacts=crm_fetch($pdo,"SELECT c.contactid,c.accountid FROM koval_crm.vtiger_contactdetails c JOIN koval_crm.vtiger_crmentity e ON e.crmid=c.contactid AND e.deleted=0 WHERE c.email LIKE ? ESCAPE '!' OR CONCAT(c.firstname,' ',c.lastname) LIKE ? ESCAPE '!' ORDER BY c.contactid LIMIT 51",[$like,$like]);
                $ids=array_values(array_unique(array_filter(array_column($contacts,'accountid'))));
                if($contacts) {
                    $marks=implode(',',array_fill(0,count($contacts),'?'));
                    $linked=crm_fetch($pdo,"SELECT DISTINCT account_id FROM koval_crm.contact2account WHERE contact_id IN ($marks) LIMIT 101",array_column($contacts,'contactid'));
                    $ids=array_values(array_unique(array_merge($ids,array_column($linked,'account_id'))));
                }
                $result['contact_match_limit_reached']=count($contacts)===51;
                if($ids) {
                    $marks=implode(',',array_fill(0,count($ids),'?'));
                    $result['accounts']=crm_section($pdo,$select." WHERE a.accountid IN ($marks) ORDER BY a.accountname,a.accountid LIMIT $n",$ids,$limit,'account','accountid');
                }
            }
            $result['selection_rule']='Choose by exact store/address/account ID. Multiple matches are not permission to guess.';
        } else {
            $id=$input['account_id'];$n=$limit+1;
            $result['account']=crm_section($pdo,"SELECT a.accountid,a.accountname,a.account_type,a.phone,a.email1,b.bill_street,b.bill_city,b.bill_state,b.bill_code,e.description AS notes,e.modifiedtime AS record_modified_at,COALESCE(sd.enabled,0) AS self_distribution_enabled FROM koval_crm.vtiger_account a JOIN koval_crm.vtiger_crmentity e ON e.crmid=a.accountid AND e.deleted=0 LEFT JOIN koval_crm.vtiger_accountbillads b ON b.accountaddressid=a.accountid LEFT JOIN koval_crm.account_self_distribution sd ON sd.account_id=a.accountid WHERE a.accountid=? LIMIT 2",[$id],1,'account','accountid');
            if($result['account']['status']!=='ok' || !$result['account']['rows']) {$result['ok']=false;$result['reason']='Exact active account unavailable';return $result;}
            $result['contacts']=crm_section($pdo,"SELECT c.contactid,c.firstname,c.lastname,c.title,c.email,c.phone,e.modifiedtime AS record_modified_at FROM koval_crm.vtiger_contactdetails c JOIN koval_crm.vtiger_crmentity e ON e.crmid=c.contactid AND e.deleted=0 WHERE c.accountid=? OR EXISTS(SELECT 1 FROM koval_crm.contact2account ca WHERE ca.contact_id=c.contactid AND ca.account_id=?) ORDER BY e.modifiedtime DESC,c.contactid DESC LIMIT $n",[$id,$id],$limit,'contact','contactid');
            $activity="SELECT a.activityid,a.subject,a.activitytype,a.status,a.eventstatus,a.date_start,a.due_date,e.description AS notes,e.modifiedtime AS record_modified_at FROM koval_crm.vtiger_activity a JOIN koval_crm.vtiger_crmentity e ON e.crmid=a.activityid AND e.deleted=0 WHERE EXISTS(SELECT 1 FROM koval_crm.vtiger_seactivityrel rel WHERE rel.activityid=a.activityid AND rel.crmid=?) AND (COALESCE(a.is_private,0)=0 OR e.smownerid=1)";
            $result['activities']=crm_section($pdo,$activity." ORDER BY a.date_start DESC,a.activityid DESC LIMIT $n",[$id],$limit,'activity','activityid');
            $result['open_tasks']=crm_section($pdo,$activity." AND a.activitytype='Task' AND COALESCE(a.status,'') NOT IN ('Completed','Cancelled','Canceled') ORDER BY a.due_date,a.activityid LIMIT $n",[$id],$limit,'activity','activityid');
            $result['projects']=crm_section($pdo,"SELECT p.projectid,p.projectname,p.projectstatus,p.startdate,p.targetenddate,p.description,e.modifiedtime AS record_modified_at FROM koval_crm.vtiger_project p JOIN koval_crm.vtiger_crmentity e ON e.crmid=p.projectid AND e.deleted=0 WHERE p.linktoaccountscontacts=? ORDER BY e.modifiedtime DESC LIMIT $n",[$id],$limit,'project','projectid');
            $result['orders']=crm_section($pdo,"SELECT id,po_number,status,three_pl_status,source_surface,requested_ship_date AS expected_by_date,total,created_at,updated_at AS record_modified_at FROM koval_crm.order_orders WHERE account_id=? AND COALESCE(is_setup_test,0)=0 ORDER BY created_at DESC,id DESC LIMIT $n",[$id],$limit,'order','id');
            try {
                $rows=crm_fetch($pdo,"SELECT r.portal_invoice_number,r.po_number,r.billed_total,r.paid_total,r.portal_status,r.source_pulled_at,co.review_order_id FROM koval_crm.order_satla_portal_invoice_readbacks r JOIN koval_crm.order_confirmed_orders co ON co.id=r.confirmed_order_id WHERE co.account_id=? ORDER BY r.source_pulled_at DESC,r.portal_invoice_number DESC LIMIT $n",[$id]);
                $more=count($rows)>$limit;$rows=array_slice($rows,0,$limit);
                foreach($rows as &$row) $row['source_url']='https://www.koval-distillery.com/order/invoice-payments.php';
                $result['satla_readbacks']=['status'=>'ok','rows'=>$rows,'has_more'=>$more,'note'=>'Source portal markers only; not QBO balances or bank-settlement proof.'];
            } catch(PDOException $e) {$result['satla_readbacks']=['status'=>'unavailable','reason'=>'Readback query unavailable'];}
        }
        return $result;
    } finally {if($pdo->inTransaction())$pdo->rollBack();}
}
if(realpath($_SERVER['SCRIPT_FILENAME'] ?? '')===__FILE__) {
    if(PHP_SAPI!=='cli'){http_response_code(403);exit;}
    ob_start();
    try {
        $raw=stream_get_contents(STDIN,8193);
        if(strlen($raw)>8192)throw new InvalidArgumentException('Request too large');
        $input=json_decode($raw,true,32,JSON_THROW_ON_ERROR);
        if(!is_array($input))throw new InvalidArgumentException('JSON object required');
        $result=crm_run($input);ob_end_clean();echo json_encode($result,JSON_THROW_ON_ERROR|JSON_PRETTY_PRINT).PHP_EOL;
        exit($result['ok']?0:1);
    } catch(Throwable $e) {ob_end_clean();fwrite(STDERR,json_encode(['ok'=>false,'error'=>$e instanceof InvalidArgumentException?$e->getMessage():'Read-only query unavailable; no database writes performed.']).PHP_EOL);exit(1);}
}
