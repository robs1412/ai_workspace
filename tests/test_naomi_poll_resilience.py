import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import naomi_accounting_poll as p


class PollResilienceTests(unittest.TestCase):
    def setUp(self):
        shipment = patch.object(p.distributor_shipment_intake, "poll", return_value={"ok": True})
        shipment.start()
        self.addCleanup(shipment.stop)
    def test_failed_mail_does_not_block_drive_or_advance_mail_checkpoint(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
            state = Path(temp)
            prior = '2026-09-11T08:09:02-05:00'
            (state / 'poll-state.json').write_text(json.dumps({'last_success': prior, 'seen': []}))
            # A stale manifest must not be processed after capture fails.
            (state / 'manifest.json').write_text(json.dumps({'messages': [{'gmail_id': 'stale'}]}))
            stack.enter_context(patch.object(p, 'STATE', state))
            capture = stack.enter_context(patch.object(p, 'capture_mail', return_value=None))
            stack.enter_context(patch.object(p, 'drive_sources', return_value=[
                {'key': 'drive:a:hash', 'kind': 'drive', 'source_url': 'https://example.com/a'}]))
            sorter = stack.enter_context(patch.object(p.sorter, 'Sorter')).return_value
            sorter.process.side_effect = lambda row: row
            stack.enter_context(patch.object(p.po, 'queue'))
            stack.enter_context(patch.object(p.bid_checker, 'run', return_value={'ok': True}))
            record = stack.enter_context(patch.object(p.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='{"ok": true}')))
            archive = stack.enter_context(patch.object(p, 'archive_pending'))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            p.run()
            saved = json.loads((state / 'poll-state.json').read_text())
            self.assertEqual(saved['last_mail_success'], prior)
            self.assertEqual(saved['last_success'], prior)
            self.assertEqual(saved['seen'], ['drive:a:hash'])
            sorter.finish_drop.assert_called_once()
            archive.assert_not_called()
            packet = json.loads(record.call_args.kwargs['input'])['packet']
            self.assertIn('Gmail capture failed', packet['verification_readback'])
            status = json.loads((state / 'poll-status.json').read_text())
            self.assertTrue(status['drive_ok'])
            self.assertFalse(status['mailbox_ok'])
            p.run()
            self.assertEqual(sorter.process.call_count, 1)
            self.assertEqual(capture.call_args.args[0], '2026-09-10')

    def test_failed_task_record_preserves_source_then_retries_once(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
            state = Path(temp)
            (state / 'intake-control.json').write_text(json.dumps({'email_paused': True}))
            (state / 'poll-state.json').write_text(json.dumps({'seen': []}))
            (state / 'poll-status.json').write_text(json.dumps({'ok': True}))
            stack.enter_context(patch.object(p, 'STATE', state))
            stack.enter_context(patch.object(p, 'drive_sources', return_value=[
                {'key': 'drive:a:hash', 'kind': 'drive', 'source_url': 'https://example.com/a'}]))
            sorter = stack.enter_context(patch.object(p.sorter, 'Sorter')).return_value
            sorter.process.side_effect = lambda row: row
            stack.enter_context(patch.object(p.po, 'queue'))
            checker = stack.enter_context(patch.object(p.bid_checker, 'run', return_value={'ok': True}))
            record = stack.enter_context(patch.object(p.subprocess, 'run', side_effect=OSError(28, 'private detail')))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            with self.assertRaises(OSError): p.run()
            status = json.loads((state / 'poll-status.json').read_text())
            self.assertFalse(status['ok'])
            self.assertEqual(status['errno'], 28)
            self.assertEqual(status['stage'], 'review_task_record')
            self.assertNotIn('private detail', json.dumps(status))
            self.assertFalse(checker.call_args.args[0]['ok'])
            self.assertEqual(json.loads((state / 'poll-state.json').read_text())['seen'], [])
            sorter.finish_drop.assert_not_called()
            record.side_effect = None
            record.return_value = SimpleNamespace(returncode=0, stdout='{"ok": true}')
            p.run()
            p.run()
            self.assertEqual(record.call_count, 2)
            sorter.finish_drop.assert_called_once()
            self.assertTrue(json.loads((state / 'poll-status.json').read_text())['ok'])

    def test_unacknowledged_record_does_not_file_original(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
            state = Path(temp)
            (state / 'intake-control.json').write_text(json.dumps({'email_paused': True}))
            stack.enter_context(patch.object(p, 'STATE', state))
            stack.enter_context(patch.object(p, 'drive_sources', return_value=[
                {'key': 'drive:a:hash', 'kind': 'drive', 'source_url': 'https://example.com/a'}]))
            sorter = stack.enter_context(patch.object(p.sorter, 'Sorter')).return_value
            sorter.process.side_effect = lambda row: row
            stack.enter_context(patch.object(p.po, 'queue'))
            stack.enter_context(patch.object(p.bid_checker, 'run'))
            stack.enter_context(patch.object(p.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='{"ok": false}')))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            with self.assertRaises(RuntimeError): p.run()
            sorter.finish_drop.assert_not_called()
            self.assertFalse((state / 'poll-state.json').exists())

    def test_mail_timeout_is_reported_without_exception(self):
        with patch.object(p.subprocess, 'run', side_effect=p.subprocess.TimeoutExpired('capture', 220)):
            self.assertIsNone(p.capture_mail('2026-09-10'))

    def test_email_pause_keeps_drive_active_without_mail_capture_or_archive(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
            state = Path(temp)
            prior = '2026-10-01T09:00:00-05:00'
            (state / 'intake-control.json').write_text(json.dumps({'email_paused': True}))
            (state / 'poll-state.json').write_text(json.dumps({'last_mail_success': prior, 'seen': []}))
            stack.enter_context(patch.object(p, 'STATE', state))
            capture = stack.enter_context(patch.object(p, 'capture_mail'))
            archive = stack.enter_context(patch.object(p, 'archive_pending'))
            stack.enter_context(patch.object(p, 'drive_sources', return_value=[
                {'key': 'drive:new:hash', 'kind': 'drive', 'source_url': 'https://example.com/new'}]))
            sorter = stack.enter_context(patch.object(p.sorter, 'Sorter')).return_value
            sorter.process.side_effect = lambda row: row
            stack.enter_context(patch.object(p, 'finish_drop_pending', return_value={'completed': 0}))
            stack.enter_context(patch.object(p.po, 'queue'))
            stack.enter_context(patch.object(p.bid_checker, 'run', return_value={'ok': True}))
            stack.enter_context(patch.object(p.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout='{"ok": true}')))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            p.run()
            capture.assert_not_called()
            archive.assert_not_called()
            self.assertEqual(sorter.process.call_count, 1)
            saved = json.loads((state / 'poll-state.json').read_text())
            self.assertEqual(saved['last_mail_success'], prior)
            self.assertIn('drive:new:hash', saved['seen'])
            status = json.loads((state / 'poll-status.json').read_text())
            self.assertTrue(status['ok'])
            self.assertTrue(status['drive_ok'])
            self.assertTrue(status['email_paused'])
            self.assertEqual(status['mailbox_mutations'], 0)
            self.assertIsNone(status['mailbox_error'])


if __name__ == '__main__':
    unittest.main()
