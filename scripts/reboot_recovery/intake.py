#!/usr/local/opt/python@3.15/bin/python3.15
"""Operator-only hold/resume for an approved restart window; never reboots."""
import argparse,json,os,pathlib,re,subprocess,time
ROOT=pathlib.Path('/Users/werkstatt/ai_workspace');HERE=ROOT/'.private'/'reboot-recovery-20261102'/'status'
PRIVATE=ROOT/'.private'/'reboot-recovery-20261102';JOURNAL=PRIVATE/'intake-state.json'
EXCLUDE={'com.koval.workspaceboard','com.koval.macmini-network-watchdog','com.koval.macmini-server-caffeinate','com.koval.recovery-backup','com.koval.server-health-auto-runner','com.koval.recovery-backup-upgrade'}
LABELS=[x['label'] for x in json.loads((HERE/'services.json').read_text()) if x['label'] not in EXCLUDE]
def run(*a,check=True):return subprocess.run(a,capture_output=True,text=True,check=check)
def save(d):
 JOURNAL.write_text(json.dumps(d,indent=2));JOURNAL.chmod(0o600)
 public=ROOT/'tmp/reboot-prep-20261102/drain-status.json'
 public.parent.mkdir(exist_ok=True)
 public.write_text(json.dumps({'active':d.get('active',False),'disabled_services':len(d.get('disabled',[])),'unloaded_services':len(d.get('unloaded',[])),'services_planned':len(d.get('states',{})),'updated_epoch':time.time(),'reboot_executed':False},indent=2));public.chmod(0o644)
def main():
 p=argparse.ArgumentParser();p.add_argument('action',choices=['plan','status','pause','resume']);p.add_argument('--business-checked',action='store_true');p.add_argument('--owner-authorized-before-login',action='store_true',help='Use only when the owner explicitly directs intake restoration before separate browser login recovery.');p.add_argument('--wait-seconds',type=int,default=120);p.add_argument('--stop-dispatcher',action='store_true');a=p.parse_args()
 if not 5<=a.wait_seconds<=900:raise SystemExit('Wait must be between 5 and 900 seconds.')
 if a.action=='plan':print(json.dumps({'services_to_hold':LABELS,'reboot_action':False,'currently_applied':False}));return
 if a.action=='status':
  if not JOURNAL.exists():print(json.dumps({'intake_held':False,'drain_started':False,'reboot_executed':False}));return
  try:d=json.loads(JOURNAL.read_text())
  except PermissionError:raise SystemExit('Administrator execution required to read authoritative intake hold state; rerun this status command with sudo.')
  loaded=[]
  for label in d.get('states',{}):
   r=run('/bin/launchctl','print','system/'+label,check=False)
   if r.returncode==0:loaded.append(label)
  print(json.dumps({'intake_held':d.get('active',False),'services_planned':len(d.get('states',{})),'services_still_loaded':loaded,'hold_fully_applied':d.get('active',False) and not loaded,'reboot_executed':False}));return
 if os.geteuid()!=0:raise SystemExit('Administrator execution required; no service changed.')
 os.umask(0o077)
 if a.action=='pause':
  existing=json.loads(JOURNAL.read_text()) if JOURNAL.exists() else {}
  if existing.get('active'):
   d=existing
  else:
   disabled=run('/bin/launchctl','print-disabled','system').stdout
   states={name:value=='true' for name,value in re.findall(r'"([^"]+)"\s*=>\s*(true|false)',disabled)}
   d={'active':True,'states':{x:states.get(x,False) for x in LABELS},'disabled':[],'unloaded':[]};save(d)
  for label in LABELS:
   run('/bin/launchctl','disable','system/'+label)
   if label not in d['disabled']:d['disabled'].append(label)
   save(d)
  for label in LABELS:
   if label=='com.koval.workspaceboard-automation' and a.stop_dispatcher:
    run('/usr/local/opt/python@3.15/bin/python3.15',str(pathlib.Path(__file__).resolve().with_name('stop_dispatcher.py')))
   deadline=time.monotonic()+a.wait_seconds
   while True:
    s=run('/bin/launchctl','print','system/'+label,check=False)
    if s.returncode:
     if label not in d['unloaded']:d['unloaded'].append(label);save(d)
     break
    if '\tstate = running' not in s.stdout:
     run('/bin/launchctl','bootout','system/'+label)
     if label not in d['unloaded']:d['unloaded'].append(label)
     save(d);break
    if time.monotonic()>=deadline:print(json.dumps({'ok':False,'busy_service':label,'intake_held':True,'reboot_permitted':False}));return
    time.sleep(2)
  print(json.dumps({'ok':True,'intake_held':True,'services_unloaded':len(d['unloaded']),'reboot_executed':False,'live_user_sessions_still_require_checkpoint':True}))
 else:
  if not (a.business_checked or a.owner_authorized_before_login):raise SystemExit('Business/browser authentication readback required before resume, unless the owner explicitly authorizes intake restoration before login recovery.')
  import urllib.request
  with urllib.request.urlopen('http://127.0.0.1:17878/api/status',timeout=10) as response:assert json.load(response).get('ok'),'Workspaceboard is not healthy'
  d=json.loads(JOURNAL.read_text());assert d.get('active'),'No active hold recorded'
  failures=[]
  for label,originally_disabled in d['states'].items():
   if originally_disabled:continue
   try:
    run('/bin/launchctl','enable','system/'+label)
    s=run('/bin/launchctl','print','system/'+label,check=False)
    if s.returncode:run('/bin/launchctl','bootstrap','system','/Library/LaunchDaemons/'+label+'.plist')
   except Exception:failures.append(label)
  d['resume_business_checked']=a.business_checked
  d['resume_owner_authorized_before_login']=a.owner_authorized_before_login
  if not failures:d['active']=False
  save(d)
  print(json.dumps({'ok':not failures,'intake_resumed':not failures,'failed_services':failures,'business_authentication_verified':a.business_checked,'owner_authorized_before_login':a.owner_authorized_before_login}))
if __name__=='__main__':
 try:main()
 except Exception as error:
  print(json.dumps({'ok':False,'error_type':type(error).__name__,'private_details_suppressed':True}));raise SystemExit(1)
