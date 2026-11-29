#!/usr/local/opt/python@3.15/bin/python3.15
"""Publish intake health to BID and route audited owner requests. Never post or pay."""
import json
import re
import subprocess
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
STATE=ROOT/'.private/naomi-accounting'
CLI=Path('/Users/werkstatt/bid/tools/naomi_checker.php')

def command(args, payload=None):
    result=subprocess.run(['/usr/local/bin/php',*map(str,args)],input=json.dumps(payload or {}),text=True,capture_output=True,timeout=45)
    if result.returncode:
        raise RuntimeError('bid_checker_command_failed')
    return json.loads(result.stdout)

def source_rows():
    rows=[]
    config=json.loads((STATE/'sorter-config.json').read_text())
    for batch in command([ROOT/'scripts/naomi_checker_sources.php']):
        key=batch['dedupe_key']
        if not re.fullmatch('naomi-accounting-pickup-[a-f0-9]{20}',key):continue
        path=STATE/('pickup-'+key.removeprefix('naomi-accounting-pickup-')+'.json')
        if not path.exists():continue
        packet=json.loads(path.read_text())
        for source in packet.get('sources',[]):
            if source.get('status')=='security_review' or source.get('filing_status')=='private_security_review':continue
            docs=[{'classification':d.get('classification','review'),'url':d.get('source_url','')} for d in source.get('documents',[]) if not d.get('requires_private_review')]
            route='email' if source.get('kind')=='gmail' else ('drop' if source.get('input_folder')==config.get('folders',{}).get('drop') else 'drive')
            rows.append({'key':key,'source_key':source.get('key',key),'route':route,'captured_at':packet.get('captured_at',''),'status':batch['status'],'name':source.get('name','Source document'),
                         'sender':source.get('sender','Drive upload'),'date':source.get('date',source.get('modified_at','')),'documents':docs})
    return rows

def route_request(request, now):
    approval=request['action']=='approve'
    if approval and request.get('proposal_status')!='approved':
        raise RuntimeError('approval_no_longer_current')
    key='naomi-bid-'+request['action']+'-'+str(request['id'])
    if approval:
        p=json.loads(request['payload_json'])
        action='Post the exact Robert-approved QBO bill proposal '+str(request['proposal_id'])+' and verify readback.'
        details=('Read current BID proposal '+str(request['proposal_id'])+' and request '+str(request['id'])+' through /Users/werkstatt/bid/tools/naomi_checker.php snapshot. '
                 'Verify approved status, decision_by=1, and fingerprint '+request['fingerprint']+' immediately before posting. '
                 'Approved proposal: '+json.dumps(p)+'. Recheck live QBO company, vendor, invoice duplicate, amount, account, and BID holds before writing. '
                 'Use qbo-ap-ar-running-intake skill and current BID controls. Approval covers one exact bill only; no payment, bank action, email or other QBO objects. '
                 'If already posted, link and verify the existing bill; do not duplicate. If any detail differs, stop for revised proposal. '
                 'Record bill ID, balance, account and source link in existing BID intake controls plus Task Flow/DB handoff. '
                 'After live readback, call tools/naomi_checker.php finish-bill with proposal_id, fingerprint and proof containing company_id, qbo_bill_id, balance and verified_at to mark the proposal posted. Keep posting distinct from payment.')
        gate='Robert approved only the exact immutable BID proposal snapshot. No payment, bank action or external send.'
    else:
        action='Review current Naomi sources now and prepare bill proposals in BID.'
        details=('Read docs/email-workers/naomi-accounting.md, current BID intake controls and latest private pickup packets. '
                 'Coordinate active Naomi pickup workers and reuse existing source tasks; do not duplicate work or invoices. '
                 'For each real invoice, verify source, company/vendor IDs, reference, amount, currency, dates, expense account ID, live QBO duplicate count and BID holds. '
                 'Publish exact proposals using /Users/werkstatt/bid/tools/naomi_checker.php prepare with the documented schema. '
                 'Statements, bank activity, remittances and payment confirmations are review/matching work only, not new bills. '
                 'Show missing facts as exceptions in existing BID controls. Reconcile every attachment across mailbox and all Naomi Intake folders, including Payment confirmations and Needs review; carry unresolved sources forward. State cutoff, reviewed and unresolved counts, and label partial reviews partial. Prepared proposals alone do not prove complete intake. Do not wait for the next daily review. Record DB handoff with live BID links.')
        gate='Prepare review proposals only. No QBO posting, payment, bank action or external send.'
    packet={'dedupe_key':key,'source_ref':'BID Naomi checker request '+str(request['id']),'intake_channel':'bid-naomi-checker',
            'requester':request['actor_label'],'owner_lane':'bid','responsible_worker_or_persona':'Naomi / finance worker',
            'status':'scheduled','ops_portal_or_domain_task':'OPS 378246; OPS 378173','due_or_trigger':now.strftime('%Y-%m-%d %H:%M:%S'),
            'scheduled_action':action,'next_update':details,'approval_gates':gate,'requested_deliverable':'BID proposal or verified exact bill readback, with source link',
            'source_links':'https://bid.koval.lan/naomi_dashboard.php',
            'papers_projection':'https://bid.koval.lan/naomi_dashboard.php','result_email_required':'false',
            'verification_readback':'Audited BID request '+str(request['id'])+' by user '+str(request['actor_id'])+'; routing is not completed processing.'}
    command([ROOT/'scripts/task_flow_mysql_recorder.php','record'],{'event':'bid_naomi_request_routed','packet':packet})
    command([CLI,'complete'],{'id':request['id'],'task_flow_key':key})

def run(status):
    sources=source_rows()
    work=command([ROOT/'scripts/naomi_checker_sources.php','work'])
    command([CLI,'publish'],{'poll':status,'sources':sources,'work':work})
    count=0
    for request in command([CLI,'pending']):
        # Do not consume a fresh-check request while a source channel is failing.
        if request['action']=='check' and not status.get('ok'):continue
        route_request(request,datetime.now(ZoneInfo('America/Chicago')));count+=1
    return {'ok':True,'sources':len(sources),'requests_routed':count}

if __name__=='__main__':
    try:print(json.dumps(run(json.loads((STATE/'poll-status.json').read_text()))))
    except Exception as error:print(json.dumps({'ok':False,'error_type':type(error).__name__}));raise SystemExit(1)
