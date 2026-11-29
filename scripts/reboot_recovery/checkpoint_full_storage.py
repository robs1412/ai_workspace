#!/usr/local/opt/python@3.15/bin/python3.15
from playwright.sync_api import sync_playwright
import pathlib,json,os
os.umask(0o077);root=pathlib.Path('/Users/werkstatt/ai_workspace');folder=root/'.private'/'reboot-recovery-20261102';file=folder/'state-0.json';old=json.loads(file.read_text());origins=[x['origin'] for x in old.get('origins',[])];result={'origins_visited_for_snapshot':0,'navigation_failures':0}
with sync_playwright() as p:
 b=p.chromium.connect_over_cdp('http://127.0.0.1:9223',timeout=15000);context=b.contexts[0]
 for origin in origins:
  page=context.new_page()
  try:page.goto(origin+'/favicon.ico',wait_until='domcontentloaded',timeout=10000);result['origins_visited_for_snapshot']+=1
  except Exception:result['navigation_failures']+=1
  finally:page.close()
 state=context.storage_state(indexed_db=True);by_origin={x['origin']:x for x in old.get('origins',[])}
 for x in state.get('origins',[]):by_origin[x['origin']]={**by_origin.get(x['origin'],{}),**x}
 state['origins']=list(by_origin.values());file.write_text(json.dumps(state));file.chmod(0o600)
 result.update(cookies_saved=len(state.get('cookies',[])),origins_saved=len(state['origins']),indexed_databases_saved=sum(len(x.get('indexedDB',[])) for x in state['origins']))
(root/'.private'/'reboot-recovery-20261102'/'status'/'full-browser-checkpoint-status.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
