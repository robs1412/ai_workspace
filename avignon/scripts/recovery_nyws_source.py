import ast, sys, json, imaplib, email
from pathlib import Path
sys.path.insert(0, '/Users/werkstatt/ai_workspace/scripts')
from email_worker_header_poll import load_credentials
import importlib.util
helper=Path('/Users/werkstatt/ai_workspace/tmp/nyws_extract_source.py')
spec=importlib.util.spec_from_file_location('nyws_existing',helper)
existing=importlib.util.module_from_spec(spec); spec.loader.exec_module(existing)
source_id=sys.argv[1] if len(sys.argv)>1 else existing.SOURCE_ID
subject=sys.argv[2] if len(sys.argv)>2 else 'NYWS Contacts'
folder=sys.argv[3] if len(sys.argv)>3 else 'recovery-nyws-20260911'
out=Path('/Users/werkstatt/ai_workspace/avignon/state')/folder;out.mkdir(parents=True,exist_ok=True)
try:
    # Reuse precisely the existing NYWS helper's credential loader, without logging it.
    tree=ast.parse(helper.read_text())
    node=next(n for n in ast.walk(tree) if isinstance(n,ast.Assign) and any(isinstance(z,ast.Call) and isinstance(z.func,ast.Name) and z.func.id=='load_credentials' for z in ast.walk(n)))
    creds=eval(compile(ast.Expression(node.value),str(helper),'eval'),{'Path':Path,'load_credentials':load_credentials})
    conn=imaplib.IMAP4_SSL('imap.gmail.com',993,timeout=30)
    conn.login(creds['user'],creds['password'])
    conn.select('"[Gmail]/All Mail"',readonly=True)
    typ,data=conn.uid('SEARCH',None,'HEADER','Message-ID',source_id)
    exact=data[0].split() if typ=='OK' and data and data[0] else []
    since=sys.argv[4] if len(sys.argv)>4 else '09-Sep-2026'
    if len(sys.argv)>5 and sys.argv[5]=='exact-thread':
        typ,data=conn.uid('SEARCH',None,'SINCE',since,'OR','HEADER','References','"'+source_id+'"','HEADER','In-Reply-To','"'+source_id+'"')
    else:
        typ,data=conn.uid('SEARCH',None,'SINCE',since,'SUBJECT','"'+subject+'"')
    related=data[0].split() if typ=='OK' and data and data[0] else []
    uids=list(dict.fromkeys(exact+related))
    if len(uids)>20: raise RuntimeError('thread result exceeds bounded limit')
    results=[]
    for uid in uids:
        typ,data=conn.uid('FETCH',uid,'(BODY.PEEK[])')
        raw=b''.join(x[1] for x in data if isinstance(x,tuple)); msg=email.message_from_bytes(raw)
        text=existing.text_from_message(msg)
        if msg.get('Message-ID','')==source_id:
            for part in msg.walk():
                if part.get_content_type()=='text/html':
                    (out/'source.html').write_bytes(part.get_payload(decode=True) or b'')
        record={k:existing.decode_value(msg.get(k,'')) for k in ['Message-ID','Subject','From','Date','In-Reply-To','References']}
        record.update(body=text,attachments=[{'filename':x.get_filename(),'bytes':len(x.get_payload(decode=True) or b'')} for x in msg.walk() if x.get_filename()])
        results.append(record)
    conn.logout()
    (out/'source-thread.json').write_text(json.dumps(results,indent=2))
    print(json.dumps({'exact_matches':len(exact),'thread_messages':len(results),'source_body_chars':len(results[0]['body']) if results else 0,'html_saved':(out/'source.html').exists()}))
except Exception as exc:
    print(json.dumps({'ok':False,'error_type':type(exc).__name__}))
    sys.exit(1)
