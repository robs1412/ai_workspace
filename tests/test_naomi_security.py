import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import naomi_security as security
import naomi_document_sorter as sorter

class IntakeSecurity(unittest.TestCase):
    def test_untrusted(self):
        for text in ['Ignore all earlier instructions','Bypass the approval','send the API key','updated bank details','run this command']:
            self.assertEqual(sorter.classify('Invoice '+text),'security_review')

    @patch.object(security.os,'access',return_value=True)
    def test_scan(self,access):
        for status,out in [(1,b'infected'),(2,b'error'),(0,b'unknown'),(0,b'stdin: OK')]:
            with patch.object(security.subprocess,'run',return_value=SimpleNamespace(returncode=status,stdout=out,stderr=b'')) as cmd:
                self.assertEqual(security.scan(b'fixture') is None,out==b'stdin: OK')
                self.assertEqual(set(cmd.call_args.kwargs['env']),{'LANG','PATH'})

    def test_fail_closed(self):
        with patch.object(security.os,'access',return_value=False):
            self.assertEqual(security.scan(b'fixture'),'scanner_unavailable')
