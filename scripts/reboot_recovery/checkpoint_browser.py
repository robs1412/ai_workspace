import os,pathlib,json,subprocess,urllib.parse
from playwright.sync_api import sync_playwright
ROOT=pathlib.Path('/Users/werkstatt/ai_workspace');os.umask(0o077)
private=ROOT/'.private'/'reboot-recovery-20261102';private.mkdir(mode=0o700,exist_ok=True);private.chmod(0o700)
assert subprocess.run(['git','check-ignore','-q',str(private)],cwd=ROOT).returncode==0,'Private checkpoint must be git-ignored'
report={'contexts_saved':0,'cookies_saved':0,'origins_saved':0,'private_permissions':True,'unsaved_forms_not_preserved':True};safe_hosts=set()
with sync_playwright() as p:
 b=p.chromium.connect_over_cdp('http://127.0.0.1:9223',timeout=15000)
 for i,context in enumerate(b.contexts):
  state=context.storage_state(indexed_db=True)
  path=private/f'state-{i}.json'
  with path.open('w') as f:json.dump(state,f)
  path.chmod(0o600)
  report['contexts_saved']+=1;report['cookies_saved']+=len(state.get('cookies',[]));report['origins_saved']+=len(state.get('origins',[]))
  for page in context.pages:
   parsed=urllib.parse.urlsplit(page.url)
   if parsed.scheme=='https' and parsed.hostname and parsed.hostname not in ['accounts.google.com']:
    safe_hosts.add('https://'+parsed.hostname+'/')
 # Stop only this local driver connection, leaving the existing browser running.
(private/'browser-start-pages.json').write_text(json.dumps(sorted(safe_hosts)));(private/'browser-start-pages.json').chmod(0o600)
report['start_page_host_count']=len(safe_hosts)
(ROOT/'.private/reboot-recovery-20261102/status/browser-checkpoint-status.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
