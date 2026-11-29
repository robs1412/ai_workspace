from pathlib import Path
import sys,json
sys.path.insert(0,'/Users/werkstatt/ai_workspace/scripts')
from publish_ai_cloud_google_doc import get_access_token
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
p=Path('/Users/werkstatt/ai_workspace/avignon/state/recovery-nyws-20260911')
try:
 c=Credentials(get_access_token()); drive=build('drive','v3',credentials=c,cache_discovery=False)
 ids=['1NrTqdFsNlM1W8ElRQTr5tvinY3oB2ZZYtwWXSWmCzvQ','1RMkgO8iDwOB0itUpWioI-xn7pYurO8PKylVLou8eqQ4']
 meta=[drive.files().get(fileId=i,supportsAllDrives=True,fields='id,name,modifiedTime,webViewLink,parents,driveId,trashed').execute() for i in ids]
 sheets=build('sheets','v4',credentials=c,cache_discovery=False)
 sm=sheets.spreadsheets().get(spreadsheetId=ids[0],fields='sheets.properties').execute()
 title=sm['sheets'][0]['properties']['title']
 rows=sheets.spreadsheets().values().get(spreadsheetId=ids[0],range="'"+title.replace("'","''")+"'!A1:G150").execute()
 (p/'live-sheet.json').write_text(json.dumps(rows,indent=2))
 doc=drive.files().export(fileId=ids[1],mimeType='text/plain').execute();(p/'live-context.txt').write_bytes(doc)
 (p/'live-drive-metadata.json').write_text(json.dumps(meta,indent=2))
 print(json.dumps({'metadata':meta,'sheet_range':rows['range'],'sheet_rows':len(rows.get('values',[])),'header':rows.get('values',[[]])[0],'doc_bytes':len(doc)}))
except Exception as e:
 print(json.dumps({'ok':False,'error_type':type(e).__name__,'http_status':getattr(getattr(e,'resp',None),'status',None)}));sys.exit(1)
