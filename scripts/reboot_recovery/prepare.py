#!/usr/local/opt/python@3.15/bin/python3.15
"""Refresh checkpoints without pausing services, changing FileVault, or rebooting."""
import json,pathlib,subprocess,shutil,os
ROOT=pathlib.Path('/Users/werkstatt/ai_workspace');CODE=pathlib.Path(__file__).resolve().parent;STATE=ROOT/'.private'/'reboot-recovery-20261102'/'status';PRIVATE=ROOT/'.private'/'reboot-recovery-20261102';PYTHON='/usr/local/opt/python@3.15/bin/python3.15'
def main():
 os.umask(0o077)
 for f in PRIVATE.glob('state-*.json'):shutil.copy2(f,PRIVATE/('previous-'+f.name))
 commands=[[PYTHON,str(CODE/'build_checkpoint.py')],[str(ROOT/'.venv-drive-review/bin/python'),str(CODE/'checkpoint_browser.py')],['node',str(CODE/'checkpoint_local_storage.cjs')],[str(ROOT/'.venv-drive-review/bin/python'),str(CODE/'checkpoint_full_storage.py')],[PYTHON,str(CODE/'recover.py'),'check']]
 try:
  for command in commands:
   r=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=180)
   if r.returncode:raise RuntimeError('Checkpoint phase failed')
 except Exception:
  for f in PRIVATE.glob('previous-state-*.json'):shutil.copy2(f,PRIVATE/f.name.removeprefix('previous-'))
  raise SystemExit('Checkpoint refresh failed; prior private browser state restored. No reboot or pause performed.') from None
 progress=ROOT/'tmp/reboot-prep-20261102/drain-status.json'
 hold=json.loads(progress.read_text()) if progress.exists() else {}
 result={'ok':True,'checkpoint_refreshed':True,'services_changed_by_refresh':False,'intake_hold_active':hold.get('active',False),'reboot_performed':False}
 (STATE/'checkpoint-refresh.json').write_text(json.dumps(result));print(json.dumps(result))
if __name__=='__main__':
 try:main()
 except Exception as error:
  print(json.dumps({'ok':False,'error_type':type(error).__name__,'private_details_suppressed':True}));raise SystemExit(1)
