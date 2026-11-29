from pathlib import Path
import sys, json, hashlib
sys.path.insert(0, '/Users/werkstatt/ai_workspace/avignon/.recovery-google-sdk')
sys.path.insert(0, '/Users/werkstatt/ai_workspace/scripts')
import publish_ai_cloud_google_doc as existing
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

root = Path('/Users/werkstatt/ai_workspace/avignon')
out = root / 'state/recovery-barrel-20260911'
out.mkdir(parents=True, exist_ok=True)
try:
    service = build('drive', 'v3', credentials=Credentials(existing.get_access_token()), cache_discovery=False)
    results = []
    for label, docid, local in [
        ('source', '1PN1q_gOKMPZTr-zVS6p9P5powlmtrn_bpcHz1DNP2lc', root / '.private/drive-exports/barrel-prospecting-1PN1/barrel_prospecting_updated_source.txt'),
        ('review', '1ONUOmNYJL6tUnkvwkzOio10GojiAdncGEIXBrBP6OOw', root / 'reports/avignon-barrel-prospecting-rebuild-review-1PN1-2026-08-19.md')]:
        meta = service.files().get(fileId=docid, supportsAllDrives=True, fields='id,name,modifiedTime,webViewLink,parents,driveId,trashed').execute()
        data = service.files().export(fileId=docid, mimeType='text/plain').execute()
        (out / (label + '.txt')).write_bytes(data)
        text = data.decode('utf-8-sig').replace('\r\n','\n').strip()
        old = local.read_text(encoding='utf-8-sig').replace('\r\n','\n').strip()
        results.append(dict(label=label, **meta, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), matches_prior_export=text==old, subject_blocks=text.count('SUBJECT'), heading=text.splitlines()[0]))
    (out / 'verification.json').write_text(json.dumps(results, indent=2))
    print(json.dumps(results))
except Exception as exc:
    print(json.dumps({'ok':False,'error_type':type(exc).__name__, 'http_status':getattr(getattr(exc,'resp',None),'status',None)}))
    sys.exit(1)
