import pathlib,json,subprocess,shlex,plistlib,datetime,urllib.request,os
ROOT=pathlib.Path('/Users/werkstatt/ai_workspace');OUT=ROOT/'.private'/'reboot-recovery-20261102'/'status';private=ROOT/'.private'/'reboot-recovery-20261102';private.mkdir(mode=0o700,exist_ok=True);os.umask(0o077)
plans=[]
for row in json.loads((OUT/'manual-roles.json').read_text()):
 pid=row['pid'];p=subprocess.run(['ps','-p',str(pid),'-o','args='],capture_output=True,text=True)
 if p.returncode:continue
 args=shlex.split(p.stdout)
 if row['role']=='qbo_build_063026_comparative_financials.py':continue
 cwd=subprocess.run(['lsof','-a','-p',str(pid),'-d','cwd','-Fn'],capture_output=True,text=True)
 workdir=next((l[1:] for l in cwd.stdout.splitlines() if l.startswith('n')),str(ROOT))
 plans.append({'role':row['role'],'argv':['/usr/local/opt/python@3.15/bin/python3.15',*args[1:]],'cwd':workdir,'optional':row['role']=='preview-http'})
p=private/'manual-start.json'
if p.exists():
 existing=json.loads(p.read_text());known={(x['role'],tuple(x['argv'])) for x in plans};plans += [x for x in existing if (x['role'],tuple(x['argv'])) not in known]
p.write_text(json.dumps(plans));p.chmod(0o600)
s=json.load(urllib.request.urlopen('http://127.0.0.1:17878/api/status',timeout=15));(OUT/'status.json').write_text(json.dumps(s));tasks=[]
for row in s.get('managed_sessions',[]):
 if row.get('runtime_status')!='live':continue
 w=row.get('work_state') or {};w=w if isinstance(w,dict) else {}
 tasks.append({'session_id':row['id'],'title':row.get('title'),'workspace':row.get('workspace_key'),'state':w.get('state',row.get('status')),'taskflow_key':w.get('taskflow_key'),'proof_present':bool(w.get('proof_marker')),'next_check_at':w.get('next_check_at')})
(OUT/'active-checkpoint.json').write_text(json.dumps({'captured_at':datetime.datetime.now().astimezone().isoformat(),'live_runtime_rows':tasks,'note':'Frozen planning snapshot; must refresh and checkpoint active turns immediately before approved restart.'},indent=2))
services=[]
for p in sorted(pathlib.Path('/Library/LaunchDaemons').glob('com.koval*.plist')):
 d=plistlib.loads(p.read_bytes());services.append({'label':d['Label'],'run_at_load':bool(d.get('RunAtLoad')),'periodic':d.get('StartInterval'),'calendar':bool(d.get('StartCalendarInterval'))})
(OUT/'services.json').write_text(json.dumps(services,indent=2));print(json.dumps({'task_rows_checkpointed':len(tasks),'automatic_services':len(services),'manual_start_roles':len(plans),'optional_preview_servers':sum(x['optional'] for x in plans)}))
