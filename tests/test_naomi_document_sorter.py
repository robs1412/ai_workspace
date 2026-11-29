import io
import json
import sys
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import naomi_document_sorter as s

class SorterTests(unittest.TestCase):
    def test_remittance_wins_over_invoice_mentions(self):
        self.assertEqual(s.classify("Binny's remittance advice for invoice 12345"),'remittance')
    def test_payment_confirmation_not_new_invoice(self):
        self.assertEqual(s.classify('Payment confirmation for invoice 12345 already paid'),'payment_confirmation')
    def test_zero_received_invoice_is_not_payment_confirmation(self):
        for value in ('0.00 USD', '$0.00', 'USD 0.00', '0'):
            with self.subTest(value=value):
                self.assertEqual(s.classify('INVOICE 6251841401\nPayment Received:'+value+'\nAmount Due:332.07 USD'), 'invoice')
    def test_nonzero_received_still_requires_payment_review(self):
        for value in ('0.01 USD', '100.00 USD', '0.005 USD'):
            self.assertEqual(s.classify('Invoice 123\nPayment Received:'+value), 'payment_confirmation')
    def test_zero_received_does_not_hide_separate_payment_confirmation(self):
        self.assertEqual(s.classify('Invoice 123 Payment Received:0.00 USD\nPayment confirmation attached'), 'payment_confirmation')
    def test_future_autopay_bill_is_not_payment_confirmation(self):
        source = ('WATER SEWER TAX BILL\nTOTALDUE $8248.74\n'
                  'Previous Balance $8553.52 Payments $8553.52\n'
                  'You are enrolled in AutoPay. This amount will be debited on Nov-03-2026.\n'
                  'Payment information')
        self.assertEqual(s.classify(source), 'invoice')
        self.assertEqual(s.classify('Invoice AutoPay scheduled November 3. Previous payment received 8553.52'), 'invoice')

    def test_statement_not_bill(self):
        self.assertEqual(s.classify('Statement: invoices 12345 and 12346'),'statement')
    def test_security_not_cloud_filed(self):
        self.assertEqual(s.classify('Your verification code for invoice portal'),'security_review')
    def test_csv_uses_invoice_column_not_bank_trace(self):
        rows=s.structured_lines(b'TraceNumber,InvoiceNumber,InvoiceAmount,RetailerName\n999999999,12345,42.00,Whole Foods\n','r.csv')
        self.assertEqual(rows[0]['reference'],'12345');self.assertEqual(rows[0]['retailer'],'Whole Foods')
    def test_xlsx_preserves_sparse_columns(self):
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as z:
            z.writestr('xl/worksheets/sheet1.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row><c r="A1" t="inlineStr"><is><t>Invoice Number</t></is></c><c r="C1" t="inlineStr"><is><t>Invoice Amount</t></is></c></row><row><c r="A2"><v>12345</v></c><c r="C2"><v>42.00</v></c></row></sheetData></worksheet>')
        row=s.structured_lines(out.getvalue(),'a.xlsx')[0]
        self.assertEqual(row['invoice_amount'],'42.00')
    def response(self, customer='Whole Foods', amount='42.00'):
        return SimpleNamespace(returncode=0,stdout=json.dumps({'rows':[{'portal_invoice_number':'12345','customer_name':customer,'billed_total':amount}]}))
    def test_exact_reference_and_amount_not_settlement(self):
        with patch.object(s.subprocess,'run',return_value=self.response()):
            r=s.match_remittance('Whole Foods remittance','Whole Foods',[{'reference':'12345','invoice_amount':'42.00','payment_amount':'40.00'}])
        self.assertEqual(r['lines'][0]['status'],'reference_and_invoice_amount_match')
        self.assertFalse(r['settlement_verified']); self.assertEqual(r['accounting_mutations'],0)
    def test_wrong_customer_is_not_match(self):
        with patch.object(s.subprocess,'run',return_value=self.response('Other store')):
            r=s.match_remittance('Invoice 12345','Whole Foods')
        self.assertEqual(r['reference_matches'],[])
    def test_amount_mismatch_flagged(self):
        with patch.object(s.subprocess,'run',return_value=self.response()):
            r=s.match_remittance('', 'Whole Foods',[{'reference':'12345','invoice_amount':'45.00'}])
        self.assertEqual(r['lines'][0]['status'],'invoice_amount_mismatch')
    def test_unknown_retailer_does_not_query(self):
        with patch.object(s.subprocess,'run') as run: s.match_remittance('Invoice 12345',None)
        run.assert_not_called()
    def test_duplicate_upload_uses_existing_checksum(self):
        sorter=object.__new__(s.Sorter);sorter.token='test'
        data=b'same document'
        prior=[{'id':'existing','md5Checksum':s.hashlib.md5(data).hexdigest()}]
        with patch.object(s,'list_files',return_value=prior),patch.object(s.urllib.request,'urlopen') as upload:
            r=sorter.upload(data,'a.txt','folder')
        self.assertTrue(r['duplicate']);upload.assert_not_called()
    def test_changed_duplicate_rejected(self):
        sorter=object.__new__(s.Sorter);sorter.token='test'
        with patch.object(s,'list_files',return_value=[{'id':'existing','md5Checksum':'changed'}]):
            with self.assertRaises(RuntimeError):sorter.upload(b'original','a.txt','folder')
    def test_changed_drop_stays_in_place(self):
        sorter=object.__new__(s.Sorter);sorter.token='test';sorter.folders={'drop':'drop','filed':'filed'}
        with patch.object(s.drive,'api_json',return_value={'parents':['drop'],'md5Checksum':'new'}) as api:
            r=sorter.finish_drop({'input_folder':'drop','file_id':'a','version_key':'old','filing_status':'filed_for_review','documents':[]})
        self.assertEqual(r,'changed_left_in_drop');self.assertEqual(api.call_count,1)

    def test_filed_outputs_not_reingested(self):
        import naomi_accounting_poll as poll
        rows=[{'id':'file','mimeType':'application/pdf','appProperties':{'naomiManaged':'true'}}]
        with patch.object(poll.drive,'get_access_token',return_value='test'), patch.object(poll,'read_json',return_value={}), patch.object(s,'list_files',return_value=rows):
            self.assertEqual(poll.drive_sources(),[])
    def test_drop_move_readback(self):
        sorter=object.__new__(s.Sorter);sorter.token='test';sorter.folders={'drop':'drop','filed':'filed'}
        with patch.object(s.drive,'api_json',side_effect=[{'parents':['drop'],'md5Checksum':'same'}, {}, {'parents':['filed']}]) as api:
            result=sorter.finish_drop({'input_folder':'drop','file_id':'a','version_key':'same','filing_status':'filed_for_review','documents':[]})
        self.assertEqual(result,'filed');self.assertEqual(api.call_count,3)

if __name__=='__main__':unittest.main()
