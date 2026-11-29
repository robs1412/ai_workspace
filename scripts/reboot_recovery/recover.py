#!/usr/local/opt/python@3.15/bin/python3.15
"""Readiness checks and explicit post-reboot restoration; never reboots the Mac."""
import argparse,json,os,pathlib,signal,subprocess,time,urllib.request
ROOT=pathlib.Path('/Users/werkstatt/ai_workspace');HERE=ROOT/'.private'/'reboot-recovery-20261102'/'status'
PRIVATE=ROOT/'.private'/'reboot-recovery-20261102';PYTHON='/usr/local/opt/python@3.15/bin/python3.15'
def boot():return subprocess.check_output(['sysctl','-n','kern.boottime'],text=True).strip()
def after_reboot():
 if boot()==json.loads((HERE/'boot-baseline.json').read_text())['boot']:raise SystemExit('Post-reboot action refused before reboot; existing workers preserved.')
def get(url):
 with urllib.request.urlopen(url,timeout=8) as r:return json.load(r)
def browser_worker():
 from playwright.sync_api import sync_playwright
 stop=False
 def end(*_):
  nonlocal stop;stop=True
 signal.signal(signal.SIGTERM,end);signal.signal(signal.SIGINT,end)
 with sync_playwright() as p:
  b=p.chromium.launch(headless=True,args=['--remote-debugging-port=9223','--remote-debugging-address=127.0.0.1'])
  starts=json.loads((PRIVATE/'browser-start-pages.json').read_text())
  for f in sorted(PRIVATE.glob('state-*.json')):
   context=b.new_context(storage_state=json.loads(f.read_text()))
   for url in starts:
    page=context.new_page()
    try:page.goto(url,wait_until='domcontentloaded',timeout=20000)
    except Exception:pass
  (HERE/'browser-restored.json').write_text(json.dumps({'pid':os.getpid(),'contexts':len(b.contexts),'authentication_requires_readback':True}))
  while not stop and b.is_connected():time.sleep(1)
  b.close()
def start_app_servers():
 after_reboot()
 if os.geteuid()!=0:raise SystemExit('Administrator execution required to restore both existing app-server accounts.')
 results=[]
 for row in json.loads((PRIVATE/'app-servers.json').read_text()):
  binary=pathlib.Path(row['binary']);assert binary.is_file()
  r=subprocess.run(['/usr/bin/sudo','-H','-u',row['user'],'--',str(binary),'app-server','daemon','start'],capture_output=True,text=True,timeout=90)
  results.append({'account':row['user'],'start_command_succeeded':r.returncode==0})
 (HERE/'app-servers-restored.json').write_text(json.dumps(results,indent=2));print(json.dumps({'accounts':results,'authentication_settings_changed':False}))
def launch_browser():
 after_reboot()
 try:get('http://127.0.0.1:9223/json/version');print(json.dumps({'browser_already_running':True}));return
 except Exception:pass
 py=ROOT/'.venv-drive-review/bin/python'
 child=subprocess.Popen([str(py),str(pathlib.Path(__file__).resolve()),'_browser-worker'],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
 deadline=time.monotonic()+40
 while time.monotonic()<deadline:
  if child.poll() is not None:raise SystemExit('Browser restoration exited; check checkpoint and browser installation. No secrets logged.')
  if (HERE/'browser-restored.json').exists():print((HERE/'browser-restored.json').read_text());return
  time.sleep(1)
 print(json.dumps({'browser_pid':child.pid,'restoration_still_starting':True}))
def start_manual(previews=False):
 after_reboot();results=[]
 for row in json.loads((PRIVATE/'manual-start.json').read_text()):
  if row['optional'] and not previews:continue
  args=row['argv'];already=False
  for line in subprocess.check_output(['ps','-axo','pid=,comm='],text=True).splitlines():
   parts=line.split(None,1)
   if len(parts)!=2 or 'python' not in parts[1].lower():continue
   q=subprocess.run(['ps','-p',parts[0],'-o','args='],capture_output=True,text=True)
   import shlex
   try:current=shlex.split(q.stdout)
   except ValueError:continue
   if current[1:]==args[1:]:already=True;break
  if already:results.append({'role':row['role'],'already_running':True});continue
  waiting_for_socket=False
  if '--socket' in args:
   socket=pathlib.Path(args[args.index('--socket')+1])
   if not socket.exists():
    if row['role']!='idle_runtime_maintenance.py' or not socket.parent.is_dir():results.append({'role':row['role'],'blocked':'maintenance socket directory not available; not started'});continue
    status=get('http://127.0.0.1:17878/api/status')
    if status.get('ok') is not True or not status.get('monitoring_sessions') or any(x.get('terminal_available') is True for x in status.get('managed_sessions',[])):
     results.append({'role':row['role'],'blocked':'missing socket with live terminals or unavailable protection metadata; not started'});continue
    waiting_for_socket=True
  child=subprocess.Popen(args,cwd=row['cwd'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
  time.sleep(.5);results.append({'role':row['role'],'pid':child.pid,'running':child.poll() is None,'waiting_for_first_worker_socket':waiting_for_socket})
 (HERE/'manual-restored.json').write_text(json.dumps(results,indent=2));print(json.dumps(results))
def start_dsdlink():
 after_reboot()
 try:get('http://127.0.0.1:9224/json/version');print(json.dumps({'dsdlink_browser_already_running':True,'authentication_requires_readback':True}));return
 except Exception:pass
 receipt=ROOT/'tmp/reboot-prep-20261102/dsdlink-browser.json'
 started=time.time()
 child=subprocess.Popen([str(ROOT/'.venv-drive-review/bin/python'),str(pathlib.Path(__file__).resolve().with_name('dsdlink_browser.py'))],cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
 deadline=time.monotonic()+50
 while time.monotonic()<deadline:
  if child.poll() is not None:raise SystemExit('DSDLink browser did not restore; normal login recovery required.')
  if receipt.exists() and receipt.stat().st_mtime>=started:
   result=json.loads(receipt.read_text());print(json.dumps(result));return
  time.sleep(1)
 print(json.dumps({'dsdlink_browser_pid':child.pid,'restoration_still_starting':True}))
def check():
 states=list(PRIVATE.glob('state-*.json'));assert states,'Browser checkpoint missing'
 assert PRIVATE.stat().st_mode&0o077==0
 for p in states:assert p.stat().st_mode&0o077==0;json.loads(p.read_text())
 plans=json.loads((PRIVATE/'manual-start.json').read_text())
 for r in plans:
  assert r['argv'][0]==PYTHON
  if r['role']!='preview-http':assert pathlib.Path(r['argv'][1]).exists()
 print(json.dumps({'private_checkpoint_valid':True,'browser_contexts':len(states),'manual_roles':len(plans),'post_reboot_actions_guarded':True,'reboot_action_present':False}))
def verify():
 result={'same_boot_as_checkpoint':boot()==json.loads((HERE/'boot-baseline.json').read_text())['boot'],'python315':subprocess.check_output([PYTHON,'--version'],text=True).strip(),'services':[]}
 for row in json.loads((HERE/'services.json').read_text()):
  r=subprocess.run(['launchctl','print','system/'+row['label']],capture_output=True,text=True)
  result['services'].append({'label':row['label'],'loaded':r.returncode==0,'last_exit':[l.strip() for l in r.stdout.splitlines() if 'last exit code =' in l]})
 try:result['workspaceboard_ok']=get('http://127.0.0.1:17878/api/status').get('ok') is True
 except Exception:result['workspaceboard_ok']=False
 try:get('http://127.0.0.1:9223/json/version');result['browser_endpoint_ready']=True
 except Exception:result['browser_endpoint_ready']=False
 result['business_authentication_verified']=False
 (HERE/'verification.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
def main():
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['check','verify','start-manual','restore-browser','start-app-servers','start-dsdlink','_browser-worker']);parser.add_argument('--include-previews',action='store_true');a=parser.parse_args()
 if a.action=='check':check()
 elif a.action=='verify':verify()
 elif a.action=='start-manual':start_manual(a.include_previews)
 elif a.action=='restore-browser':launch_browser()
 elif a.action=='start-app-servers':start_app_servers()
 elif a.action=='start-dsdlink':start_dsdlink()
 else:after_reboot();browser_worker()
if __name__=='__main__':
 try:main()
 except Exception as error:
  print(json.dumps({'ok':False,'error_type':type(error).__name__,'private_details_suppressed':True}));raise SystemExit(1)
