#!/usr/local/opt/python@3.15/bin/python3.15
"""Gracefully stop only the metadata/routing controller for the approved drain."""
import json,os,pathlib,pwd,re,shlex,signal,subprocess,time
label='com.koval.workspaceboard-automation'
def table():
 out={}
 for line in subprocess.check_output(['ps','-axo','pid=,ppid=,uid=,state=,comm='],text=True).splitlines():
  p=line.split(None,4)
  if len(p)==5:out[int(p[0])]=p
 return out
def main():
 r=subprocess.run(['launchctl','print','system/'+label],capture_output=True,text=True)
 if r.returncode:return
 m=re.search(r'^\s+pid = (\d+)',r.stdout,re.M)
 if not m:print(json.dumps({'controller_idle':True}));return
 pid=int(m.group(1));a=shlex.split(subprocess.check_output(['ps','-p',str(pid),'-o','args='],text=True));assert any(x.endswith('/run_workspaceboard_automation.sh') for x in a)
 rows=table();targets={pid}
 while True:
  new=targets|{p for p,v in rows.items() if int(v[1]) in targets}
  if new==targets:break
  targets=new
 allowed_uid=pwd.getpwnam('admin').pw_uid
 assert all(int(rows[p][2])==allowed_uid for p in targets)
 assert all(pathlib.Path(rows[p][4]).name in ['zsh','sh','bash','php'] for p in targets),'Unexpected active child; no termination performed'
 def alive():return [p for p,v in table().items() if p in targets and not v[3].startswith('Z')]
 for sig,delay in [(signal.SIGINT,8),(signal.SIGTERM,8)]:
  for p in sorted(alive()):
   try:os.kill(p,sig)
   except ProcessLookupError:pass
  end=time.monotonic()+delay
  while alive() and time.monotonic()<end:time.sleep(.25)
  if not alive():break
 assert not alive(),'Graceful stop timed out; no force kill performed'
 print(json.dumps({'controller_exited':True,'processes_stopped':len(targets),'force_kill':False}))
if __name__=='__main__':
 try:main()
 except Exception as e:print(json.dumps({'ok':False,'error_type':type(e).__name__}));raise SystemExit(1)
