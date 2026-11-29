from pathlib import Path
import sys,json
sys.path.insert(0,'/Users/werkstatt/ai_workspace/scripts')
from publish_ai_cloud_google_doc import get_access_token
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
p=Path('/Users/werkstatt/ai_workspace/avignon/state')/(sys.argv[1] if len(sys.argv)>1 else 'recovery-wendella-20260911')
try:
 c=Credentials(get_access_token());d=build('drive','v3',credentials=c,cache_discovery=False)
 folder='0AP-Yf32mH4IHUk9PVA'
 fm=d.files().get(fileId=folder,supportsAllDrives=True,fields='id,name,driveId').execute()
 title=sys.argv[2] if len(sys.argv)>2 else 'Wendella - Latest Recorded Purchase - 2026-09-11'
 hits=d.files().list(q="'"+folder+"' in parents and name = '"+title+"' and trashed = false",supportsAllDrives=True,includeItemsFromAllDrives=True,fields='files(id,name,webViewLink)',pageSize=10).execute()['files']
 if len(hits)>1:raise RuntimeError('duplicate artifact titles')
 if hits: raise RuntimeError('existing artifact requires review before update')
 f=d.files().create(body={'name':title,'mimeType':'application/vnd.google-apps.document','parents':[folder]},supportsAllDrives=True,fields='id,name,webViewLink').execute()
 text=(p/'answer.txt').read_text();docs=build('docs','v1',credentials=c,cache_discovery=False)
 docs.documents().batchUpdate(documentId=f['id'],body={'requests':[{'insertText':{'location':{'index':1},'text':text}}]}).execute()
 actual=d.files().export(fileId=f['id'],mimeType='text/plain').execute().decode('utf-8-sig')
 ok=' '.join(actual.split())==' '.join(text.split())
 result={'artifact':f,'folder':fm,'readback_matches':ok}
 (p/'publication.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
 if not ok:sys.exit(1)
except Exception as e:
 print(json.dumps({'ok':False,'error_type':type(e).__name__,'http_status':getattr(getattr(e,'resp',None),'status',None)}));sys.exit(1)
