#!/usr/local/opt/python@3.15/bin/python3.15
"""Source filing and read-only SATLA reference matching. No accounting writes or sends."""
from __future__ import annotations
import csv
from decimal import Decimal, InvalidOperation
import hashlib
import io
import json
import re
import subprocess
import sys
import urllib.request
import uuid
import zipfile
from email import policy
from email.parser import BytesParser
from pathlib import Path
from urllib.parse import urlencode
from xml.etree import ElementTree
import publish_ai_cloud_google_doc as drive
import naomi_po_intake as po
import naomi_security as security

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / '.private/naomi-accounting'
API = 'https://www.googleapis.com/drive/v3/files'
MAX_BYTES = 25 * 1024 * 1024
ACCOUNTING = '1dufONnvY8YHxyFbTX4B5Z__XrDOMSrsm'
INVOICES = '1zYU5sioH8rmOlkTpz-mVK7T6FYh64yk4'
REMITTANCES = '1Qgw3mA7hb3UTxySchaguIUU3qjx8Qu2J'


def list_files(token, query):
    rows, page = [], None
    while True:
        params = {'q':query, 'corpora':'drive', 'driveId':drive.DRIVE_ID,
                  'supportsAllDrives':'true', 'includeItemsFromAllDrives':'true',
                  'fields':'nextPageToken,files(id,name,mimeType,parents,md5Checksum,appProperties,modifiedTime,version,size)', 'pageSize':100}
        if page: params['pageToken'] = page
        data = drive.api_json('GET', API+'?'+urlencode(params), token)
        rows += data.get('files', [])
        page = data.get('nextPageToken')
        if not page: return rows


def ensure_folder(token, parent, name):
    rows = list_files(token, f"'{parent}' in parents and name='{drive.quote_query(name)}' and mimeType='application/vnd.google-apps.folder' and trashed=false")
    if len(rows) > 1: raise RuntimeError('ambiguous_destination_folder')
    if rows: return rows[0]['id']
    return drive.api_json('POST', API+'?supportsAllDrives=true', token,
                          {'name':name,'mimeType':'application/vnd.google-apps.folder','parents':[parent]})['id']


def setup():
    token = drive.get_access_token()
    root = ensure_folder(token, ACCOUNTING, 'Naomi Intake')
    folders = {'root':root, 'invoice':INVOICES, 'remittance':REMITTANCES}
    for kind, name in [('drop','Drop here'),('purchase_order','Purchase orders'),('receipt','Receipts'),('payment_confirmation','Payment confirmations'),
                       ('statement','Statements'),('review','Needs review'),('original','Original emails'),('filed','Filed drop originals')]:
        folders[kind] = ensure_folder(token, root, name)
    # All destinations inherit existing AI Cloud permissions; no sharing changes.
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = STATE/'sorter-config.tmp'
    tmp.write_text(json.dumps({'folders':folders}, indent=2)); tmp.replace(STATE/'sorter-config.json')
    return folders


def merchant(text):
    if re.search(r"\bbinn?y['’]?s\b", text, re.I): return 'Binnys'
    if re.search(r'\bwhole\s*foods\b|\bwfm\b', text, re.I): return 'Whole Foods'
    return None


def classify(text):
    """Conservative routing hints, never accounting classification/approval."""
    if security.suspect(text): return 'security_review'
    if re.search(r'password|verification code|security code|one.time code|oauth|sign.in code|2fa', text, re.I): return 'security_review'
    if re.search(r'remittance|remit advice|payment advice', text, re.I): return 'remittance'
    # Utility bills often contain prior payments and generic payment instructions.
    # A future debit notice is an outstanding bill, never settlement evidence.
    if (re.search(r'autopay|auto[ -]?draft', text, re.I)
            and re.search(r'will\s+be\s+(?:debited|drafted)|(?:debit|autopay|auto[ -]?draft)\s+(?:is\s+)?scheduled', text, re.I)
            and re.search(r'invoice|bill|total\s*due|amount\s*due', text, re.I)):
        return 'invoice'
    # An invoice's zero-received field is not evidence of a payment. Remove only
    # that exact field for routing; retain other payment language for review.
    payment_text = re.sub(r'\bpayment\s+received\s*:?\s*(?:USD\s*)?\$?\s*0(?:\.0{1,2})?(?![\d.,])(?:\s*USD\b)?', '', text, flags=re.I)
    if re.search(r'payment (?:confirmation|information|received|successful)|already paid|paid by ach|e.check', payment_text, re.I): return 'payment_confirmation'
    if re.search(r'\bstatement\b', text, re.I): return 'statement'
    if re.search(r'\breceipt\b', text, re.I): return 'receipt'
    if re.search(r'\binvoice\b', text, re.I): return 'invoice'
    return 'review'


def extract_text(data, name):
    if len(data) > MAX_BYTES: raise RuntimeError('document_size_limit')
    suffix = Path(name).suffix.lower()
    if suffix == '.pdf':
        # Isolate untrusted PDF parsing, with page and wall-time limits.
        code = "import sys,io;sys.path.insert(0,sys.argv[1]);from pypdf import PdfReader;r=PdfReader(io.BytesIO(sys.stdin.buffer.read()));print('\\n'.join(p.extract_text() or '' for p in r.pages[:100])[:200000])"
        try:
            result = subprocess.run([sys.executable,'-c',code,str(STATE/'python')],input=data,capture_output=True,timeout=40,env={'PATH':'/usr/bin:/bin'})
            return result.stdout.decode(errors='replace')[:200000] if result.returncode == 0 else ''
        except subprocess.TimeoutExpired: return ''
    if suffix == '.xlsx':
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                selected = [n for n in archive.namelist() if n == 'xl/sharedStrings.xml' or re.fullmatch(r'xl/worksheets/sheet\d+\.xml', n)]
                if sum(archive.getinfo(n).file_size for n in selected) > 10*1024*1024: return ''
                return ' '.join(t for n in selected for t in ElementTree.fromstring(archive.read(n)).itertext())[:200000]
        except (ValueError, zipfile.BadZipFile, ElementTree.ParseError): return ''
    if suffix in ('.txt','.csv','.html','.htm','.xml','.json','.eml'):
        return re.sub('<[^>]+>', ' ', data.decode('utf-8', errors='replace'))[:200000]
    return ''  # Scans/images/unknown formats remain reviewable originals, never guessed.


def structured_lines(data, name):
    """Extract invoice/amount columns without treating bank/trace IDs as invoices."""
    rows = []
    if Path(name).suffix.lower() == '.csv':
        rows = list(csv.reader(io.StringIO(data.decode('utf-8-sig', errors='replace'))))
    elif Path(name).suffix.lower() == '.xlsx':
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                ns = {'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
                names = [n for n in archive.namelist() if n == 'xl/sharedStrings.xml' or re.fullmatch(r'xl/worksheets/sheet\d+\.xml',n)]
                if sum(archive.getinfo(n).file_size for n in names)>10*1024*1024: return []
                strings = []
                if 'xl/sharedStrings.xml' in names:
                    strings = [''.join(e.itertext()) for e in ElementTree.fromstring(archive.read('xl/sharedStrings.xml'))]
                for name in names:
                    if not name.startswith('xl/worksheets/'): continue
                    for row in ElementTree.fromstring(archive.read(name)).findall('.//s:row',ns):
                        values=[]
                        for cell in row.findall('s:c',ns):
                            letters=re.match('[A-Z]+',cell.get('r','A'))[0]; col=0
                            for letter in letters: col=col*26+ord(letter)-64
                            if col>300: return []
                            while len(values)<col: values.append('')
                            value=cell.find('s:v',ns)
                            text=value.text or '' if value is not None else ''
                            if cell.get('t')=='s': text=strings[int(text)]
                            elif cell.get('t')=='inlineStr':
                                inline = cell.find('s:is',ns)
                                text = ''.join(inline.itertext()) if inline is not None else ''
                            values[col-1]=text
                        rows.append(values)
        except (ValueError, IndexError, zipfile.BadZipFile, ElementTree.ParseError): return []
    header=None; result=[]
    ref_names={'invoicenumber','supplierinvoicenumber','invoiceno','invoice'}
    for row in rows:
        normalized=[re.sub('[^a-z0-9]','',v.lower()) for v in row]
        if ref_names.intersection(normalized): header=normalized; continue
        if not header: continue
        mapped=dict(zip(header,row))
        ref=next((mapped[k].strip() for k in ('supplierinvoicenumber','invoicenumber','invoiceno','invoice') if mapped.get(k)), '')
        if not re.fullmatch('[A-Za-z0-9-]{4,31}',ref) or not re.search(r'\d',ref): continue
        result.append({'reference':ref,'invoice_amount':mapped.get('invoiceamount'),
                       'payment_amount':mapped.get('paymentamount'), 'retailer':merchant(mapped.get('retailername',''))})
    return result[:150]


def references(text):
    # Exact reference matching only; broad number matches are insufficient proof.
    labeled = re.findall(r'\b(?:invoice|inv)(?:\s*(?:number|no\.?))?\s*[:#-]?\s*([A-Z0-9][A-Z0-9-]{3,30})\b', text, re.I)
    # Remittance tables may put the reference beneath a column header.
    tokens = re.findall(r'(?<![A-Za-z0-9])(?:[A-Z]{1,5}-)?\d{5,12}(?![A-Za-z0-9])', text)
    return sorted(set(x for x in labeled+tokens if re.search(r'\d',x)))[:150]


def match_remittance(text, retailer, lines=None):
    lines = lines or []
    refs = sorted({r['reference'] for r in lines}) if lines else references(text)
    result = {'retailer':retailer,'purpose':'internal SATLA records only',
              'status':'needs_review','reference_matches':[], 'unmatched_candidates':refs,
              'settlement_verified':False, 'accounting_mutations':0}
    if not retailer or not refs: return result
    response = subprocess.run(['/usr/local/bin/php',str(ROOT/'scripts/naomi_remittance_lookup.php')],
                              input=json.dumps({'references':refs}),text=True,capture_output=True,timeout=40)
    if response.returncode: result['lookup_status']='unavailable'; return result
    rows = json.loads(response.stdout)['rows']
    matched = [r for r in rows if merchant(r['customer_name']) == retailer]
    result['reference_matches'] = matched
    found = {r['portal_invoice_number'] for r in matched}
    result['unmatched_candidates'] = [r for r in refs if r not in found]
    line_results=[]
    for line in lines:
        candidates=[r for r in matched if r['portal_invoice_number']==line['reference']]
        outcome={**line,'status':'unmatched'}
        if len(candidates)==1:
            outcome['status']='reference_match_amount_unverified'
            if line.get('invoice_amount'):
                try:
                    amount=Decimal(re.sub(r'[$, ]','',line['invoice_amount']))
                    billed=Decimal(str(candidates[0]['billed_total']))
                    outcome['status']='reference_and_invoice_amount_match' if amount==billed else 'invoice_amount_mismatch'
                except InvalidOperation: pass
        elif len(candidates)>1: outcome['status']='ambiguous_reference'
        line_results.append(outcome)
    result['lines']=line_results
    result['status'] = 'reference_matches_need_amount_review' if matched else 'unmatched'
    if line_results and all(r['status']=='reference_and_invoice_amount_match' for r in line_results):
        result['status']='invoice_references_and_amounts_match_payment_unverified' 
    # A reference match does not allocate remitted amounts or prove settlement.
    return result


class Sorter:
    def __init__(self):
        self.token = drive.get_access_token()
        self.folders = json.loads((STATE/'sorter-config.json').read_text())['folders']

    def upload(self, data, name, folder, namespace='document'):
        if len(data) > MAX_BYTES: raise RuntimeError('document_size_limit')
        digest = hashlib.sha256(data).hexdigest()
        key = hashlib.sha256((namespace+':'+digest).encode()).hexdigest()
        prior = list_files(self.token, "trashed=false and appProperties has { key='naomiKey' and value='"+key+"' }")
        if len(prior) > 1: raise RuntimeError('duplicate_managed_document')
        if prior:
            item = prior[0]
            if item.get('md5Checksum') != hashlib.md5(data).hexdigest(): raise RuntimeError('existing_file_checksum_changed')
            return {'file_id':item['id'],'source_url':'https://drive.google.com/file/d/'+item['id']+'/view','sha256':digest,'duplicate':True}
        safe_name = re.sub(r'[\x00-\x1f/\\]', '_', name)[:160] or 'document'
        metadata = {'name':safe_name,'parents':[folder], 'appProperties':{'naomiKey':key,'naomiManaged':'true'}}
        boundary = 'naomi_'+uuid.uuid4().hex
        body = ('--'+boundary+'\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n'+json.dumps(metadata)+'\r\n--'+boundary+'\r\nContent-Type: application/octet-stream\r\n\r\n').encode()+data+('\r\n--'+boundary+'--\r\n').encode()
        request = urllib.request.Request('https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&supportsAllDrives=true',data=body,
                    headers={'Authorization':'Bearer '+self.token,'Content-Type':'multipart/related; boundary='+boundary},method='POST')
        with urllib.request.urlopen(request,timeout=60) as response: item=json.load(response)
        check = drive.api_json('GET',API+'/'+item['id']+'?supportsAllDrives=true&fields=id,parents,md5Checksum',self.token)
        if folder not in check.get('parents',[]) or check.get('md5Checksum') != hashlib.md5(data).hexdigest(): raise RuntimeError('upload_readback_failed')
        return {'file_id':item['id'],'source_url':'https://drive.google.com/file/d/'+item['id']+'/view','sha256':digest,'duplicate':False}

    def file_document(self, data, name, context):
        text = extract_text(data,name)
        lines = structured_lines(data,name)
        classification = classify(context+'\n'+name+'\n'+text)
        if lines and re.search(r'remittance|payment amount|paymentamount|transactionamounteft',text,re.I):
            classification = 'remittance'
        if classification == 'security_review': return {'classification':classification,'requires_private_review':True}
        po_hint = po.identify(context+'\n'+name+'\n'+text)
        if po_hint and classification not in ('remittance','payment_confirmation','statement','receipt'):
            classification = 'purchase_order'
        else:
            po_hint = None
        # Unsupported content always needs review even if its filename suggests an invoice.
        kind = classification if text.strip() else 'review'
        record = self.upload(data,name,self.folders[kind])
        record.update({'classification':kind,'text_extracted':bool(text.strip()),'needs_review':kind=='review'})
        if po_hint: record['purchase_order'] = po_hint
        if classification == 'remittance':
            retailer = merchant(context+'\n'+text) or next((r['retailer'] for r in lines if r['retailer']), None)
            matching = match_remittance(context+'\n'+text,retailer,lines)
            record['remittance'] = matching
            report = ('SATLA remittance reference matching — INTERNAL RECORDS ONLY\n'
                      'Invoice handling belongs to SATLA. No invoice creation/send, accounting posting, or paid-status update.\n'
                      'Reference matches require line amount/deduction review; advice is not bank settlement.\n'
                      +'Original: '+record['source_url']+'\n'+json.dumps(matching,indent=2))
            record['matching_report'] = self.upload(report.encode(),name+' - matching.txt',self.folders['remittance'],'match-report')
        return record

    def finish_drop(self, row):
        if row.get('input_folder') != self.folders['drop']: return 'not_drop'
        if row.get('filing_status') != 'filed_for_review' or any(d.get('requires_private_review') for d in row.get('documents',[])):
            return 'needs_review_in_drop'
        fid=row['file_id']
        meta=drive.api_json('GET',API+'/'+fid+'?supportsAllDrives=true&fields=id,parents,md5Checksum,version',self.token)
        if self.folders['drop'] not in meta.get('parents',[]): return 'already_filed'
        if str(meta.get('md5Checksum') or meta.get('version')) != row['version_key']: return 'changed_left_in_drop'
        params=urlencode({'supportsAllDrives':'true','addParents':self.folders['filed'],'removeParents':self.folders['drop']})
        drive.api_json('PATCH',API+'/'+fid+'?'+params,self.token,{})
        check=drive.api_json('GET',API+'/'+fid+'?supportsAllDrives=true&fields=parents',self.token)
        if self.folders['filed'] not in check.get('parents',[]) or self.folders['drop'] in check.get('parents',[]):
            raise RuntimeError('drop_move_readback_failed')
        return 'filed'

    def process(self, row):
        if row.get('status') == 'security_review': return {**row,'filing_status':'private_security_review'}
        docs=[]
        if row['kind']=='gmail':
            gid=row['gmail_id']
            if not re.fullmatch('[a-f0-9]+',gid): raise RuntimeError('invalid_gmail_id')
            raw=(STATE/(gid+'.eml')).read_bytes()
            reason=security.scan(raw)
            if reason: return {**row,'filing_status':'private_security_review','hold_reason':reason}
            message=BytesParser(policy=policy.default).parsebytes(raw)
            body=message.get_body(preferencelist=('plain','html'))
            content=body.get_content() if body else ''
            if not isinstance(content,str): content=''
            context=str(message.get('subject',''))+'\n'+str(message.get('from',''))+'\n'+content[:100000]
            if classify(context)=='security_review': return {**row,'filing_status':'private_security_review'}
            parts=list(message.iter_attachments())
            for part in parts:
                name=part.get_filename()
                data=part.get_payload(decode=True)
                reason=security.scan(data)
                if reason or not name: return {**row,'filing_status':'private_security_review','hold_reason':reason or 'unknown_attachment'}
                text=extract_text(data,name)
                if not text.strip() or classify(name+'\n'+text)=='security_review':
                    return {**row,'filing_status':'private_security_review'}
            original=self.upload(raw,gid+' - original.eml',self.folders['original'],'email')
            for part in parts:
                name=part.get_filename()
                if not name: continue
                data=part.get_payload(decode=True)
                if data is None: continue
                docs.append(self.file_document(data,name,context))
            if not docs:
                docs.append(self.file_document(content.encode(),gid+' - message.txt',context))
        else:
            fid=row['file_id']
            meta=drive.api_json('GET',API+'/'+fid+'?supportsAllDrives=true&fields=id,name,mimeType,size,md5Checksum,version',self.token)
            # Reject an input changed between listing and capture.
            if str(meta.get('md5Checksum') or meta.get('version')) != row['version_key']: raise RuntimeError('drive_source_changed')
            if int(meta.get('size',0)) > MAX_BYTES: raise RuntimeError('document_size_limit')
            export = meta['mimeType'].startswith('application/vnd.google-apps.')
            if export and meta['mimeType']!='application/vnd.google-apps.document':
                return {**row,'filing_status':'unsupported_native_file_needs_review','documents':[]}
            url=API+'/'+fid+('/export?mimeType=text%2Fplain' if export else '?alt=media&supportsAllDrives=true')
            request=urllib.request.Request(url,headers={'Authorization':'Bearer '+self.token})
            with urllib.request.urlopen(request,timeout=60) as response: data=response.read(MAX_BYTES+1)
            if not export and meta.get('md5Checksum') != hashlib.md5(data).hexdigest(): raise RuntimeError('download_checksum_failed')
            name=meta['name']+('.txt' if export else '')
            reason=security.scan(data)
            if reason: return {**row,'filing_status':'private_security_review','hold_reason':reason}
            text=extract_text(data,name)
            if not text.strip() or classify(name+'\n'+text)=='security_review':
                return {**row,'filing_status':'private_security_review'}
            original={'source_url':row['source_url']}
            docs.append(self.file_document(data,name,meta['name']))
        return {**row,'filing_status':'filed_for_review','original':original,'documents':docs,
                'records_only':any('remittance' in d for d in docs)}


if __name__=='__main__':
    if sys.argv[1:] == ['--setup']:
        try: print(json.dumps({'ok':True,'folders':setup()}))
        except Exception as error: print(json.dumps({'ok':False,'error_type':type(error).__name__}));sys.exit(1)
    else: raise SystemExit('Use --setup; normal execution is through the accounting poll.')
