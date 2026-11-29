import ast
from datetime import datetime
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import naomi_po_intake as po

class POTests(unittest.TestCase):
    def row(self):
        return {'source_url':'https://example.com/original','name':'Whole Foods Purchase Order 12345',
                'documents':[{'sha256':'a'*64,'source_url':'https://example.com/file','purchase_order':{'retailer':'Whole Foods','po_candidates':['12345']},'text_extracted':True}]}
    def test_whole_foods_html_text(self):
        self.assertEqual(po.identify('Whole Foods Market Purchase Order 12345 Expected Delivery Date')['retailer'],'Whole Foods')
    def test_binnys_csv(self):
        self.assertEqual(po.identify("Binny's\nStore,PO,GSE,Distributor Code\n1,12345,6,KOV-2167")['retailer'],'Binnys')
    def test_remittance_with_po_not_order(self):
        self.assertIsNone(po.identify("Binny's remittance Purchase Order 12345"))
    def test_invoice_reference_not_po(self):
        self.assertIsNone(po.identify('Whole Foods invoice 12345'))
    def test_invoice_with_po_reference_not_order(self):
        self.assertIsNone(po.identify('Whole Foods Invoice 87654 Purchase Order 12345'))
    def test_unknown_retailer_not_automated(self):
        self.assertIsNone(po.identify('Other store Purchase Order 12345'))
    def test_multiple_retailers_need_review(self):
        self.assertIsNone(po.identify("Binny's and Whole Foods Purchase Order 12345"))
    def test_packet_review_only_and_original(self):
        r=self.row();p=po.build_packet(r,r['documents'][0],datetime.now())
        self.assertIn('dist_save_order()',p['next_update']); self.assertIn('order_entered/not_ready',p['next_update'])
        self.assertIn('No confirmation',p['approval_gates']);self.assertIn(r['source_url'],p['source_links'])
    def test_same_document_same_task_both_channels(self):
        r=self.row();p=po.build_packet(r,r['documents'][0],datetime.now());r['source_url']='https://example.com/forward'
        self.assertEqual(p['dedupe_key'],po.build_packet(r,r['documents'][0],datetime.now())['dedupe_key'])
    def test_existing_task_never_reset(self):
        with patch.object(po.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='{"exists":true}')) as run:
            result=po.queue([self.row()],datetime.now())
        self.assertEqual(run.call_count,1);self.assertEqual(len(result),1)
    def test_new_task_recorded_before_return(self):
        results=[SimpleNamespace(returncode=0,stdout='{"exists":false}'),SimpleNamespace(returncode=0,stdout='{"ok":true}')]
        with patch.object(po.subprocess,'run',side_effect=results) as run:
            po.queue([self.row()],datetime.now())
        self.assertEqual(run.call_count,2)
        self.assertEqual(json.loads(run.call_args.kwargs['input'])['event'],'purchase_order_draft_requested')
    def test_failed_record_keeps_intake_uncommitted(self):
        results=[SimpleNamespace(returncode=0,stdout='{"exists":false}'),SimpleNamespace(returncode=1,stdout='')]
        with patch.object(po.subprocess,'run',side_effect=results):
            with self.assertRaises(RuntimeError):po.queue([self.row()],datetime.now())

if __name__=='__main__':unittest.main()
