#!/usr/local/opt/python@3.15/bin/python3.15
"""Worker recovery is quiet only with dated, live supervision."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from datetime import datetime, timezone
import subprocess

spec = importlib.util.spec_from_file_location('blocked_reminders', Path(__file__).resolve().parents[1] / 'scripts/workspaceboard_blocked_reminder_sweep.py')
reminders = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reminders)


def recovery(session_id='0eca8e71'):
    return {'id': session_id, 'title': 'Avignon direct Sonat: NM Distribution', 'work_state': {
        'state': 'blocked', 'escalation_persona': 'Task Manager',
        'owner_question': 'Task Manager: restart or reuse a visible worker for NM Distribution, verify the prompt lands, and monitor it to completion or a real blocker.',
        'blocker_text': f'Session {session_id} is closed/finished before completion proof; the visible worker is not live and must be restarted or rerouted.',
        'heartbeat_at': '2026-09-01T08:00:00-05:00',
    }}


def coverage():
    return {'dedupe_key': reminders.RECOVERY_COVERAGE_KEY, 'status': 'waiting',
            'supervisor_session': '66963847', 'recovery_session_ids': ['0eca8e71'],
            'next_check_at': '2099-09-11T18:00:00-05:00'}


class BlockedReminderTests(unittest.TestCase):
    def test_all_reported_examples_are_internal(self):
        for session_id in ('15323eed', '0eca8e71', '33c7822c', 'ce004fcf'):
            with self.subTest(session_id=session_id):
                self.assertTrue(reminders.is_internal_worker_recovery(recovery(session_id)))

    def test_human_decision_is_not_suppressed(self):
        row = recovery()
        row['work_state'].update(escalation_persona='Sonat', owner_question='Approve the distributor proposal?', blocker_text='Owner approval needed for the proposal.')
        self.assertFalse(reminders.is_internal_worker_recovery(row))

    def test_real_task_manager_escalation_is_not_suppressed(self):
        row = recovery()
        row['work_state']['blocker_text'] = 'Missing source document; owner must provide access.'
        self.assertFalse(reminders.is_internal_worker_recovery(row))

    def test_top_level_read_model(self):
        row = recovery()
        work = row.pop('work_state')
        row.update(work)
        row['blocker'] = row.pop('blocker_text')
        self.assertTrue(reminders.is_internal_worker_recovery(row))

    def test_mismatched_session_is_not_suppressed(self):
        row = recovery()
        row['id'] = 'different'
        self.assertFalse(reminders.is_internal_worker_recovery(row))

    def test_live_sweep_skips_recovery_but_sends_human_decision(self):
        human = recovery('human')
        human['work_state'].update(escalation_persona='Sonat', owner_question='Approve the proposal?', blocker_text='Approval needed.')
        args = SimpleNamespace(state_path='unused', log_path='unused', api_base='unused', dry_run=False, threshold_hours=24, cooldown_hours=24)
        with patch.object(reminders, 'parse_args', return_value=args), patch.object(reminders, 'load_state', return_value={'sent': {}}), patch.object(reminders, 'request_json', return_value={'blocked_sessions': [recovery(), human], 'task_manager_session': {'id': '66963847', 'runtime_status': 'live'}}), patch.object(reminders, 'read_recovery_coverage', return_value=coverage()), patch.object(reminders, 'taskflow_report_items', return_value=[]), patch.object(reminders, 'send_email', return_value={'ok': True, 'message_id': 'test'}) as send, patch.object(reminders, 'append_log'), patch.object(reminders, 'write_state'), patch('builtins.print'):
            self.assertEqual(reminders.main(), 0)
            send.assert_called_once()
            self.assertIn('Approve the proposal?', send.call_args.args[-1])


    def test_coverage_requires_future_deadline_exact_session_and_live_manager(self):
        now = datetime(2026, 9, 11, tzinfo=timezone.utc)
        status = {'task_manager_session': {'id': '66963847', 'runtime_status': 'live'}}
        self.assertTrue(reminders.has_live_recovery_coverage(recovery(), coverage(), status, now))
        for override in ({'next_check_at': '2026-09-10T00:00:00Z'},
                         {'next_check_at': '2026-09-11T00:00:00Z'},
                         {'next_check_at': 'bad date'}, {'recovery_session_ids': []},
                         {'recovery_session_ids': '0eca8e71'}, {'status': 'closed_with_proof'},
                         {'dedupe_key': 'another-packet'}, {'supervisor_session': ''}):
            with self.subTest(override=override):
                self.assertFalse(reminders.has_live_recovery_coverage(recovery(), coverage() | override, status, now))
        self.assertFalse(reminders.has_live_recovery_coverage(recovery(), coverage(), {}, now))
        for runtime in ('db-recorded', 'dead', 'finished'):
            with self.subTest(runtime=runtime):
                self.assertFalse(reminders.has_live_recovery_coverage(recovery(), coverage(),
                    {'task_manager_session': {'id': '66963847', 'runtime_status': runtime}}, now))

    def test_live_managed_session_and_workspaceboard_fallback(self):
        packet = coverage()
        packet.pop('supervisor_session')
        packet['workspaceboard_session'] = '66963847'
        self.assertTrue(reminders.has_live_recovery_coverage(recovery(), packet,
            {'managed_sessions': [{'session_id': '66963847', 'runtime_status': 'live'}]},
            datetime(2026, 9, 11, tzinfo=timezone.utc)))

    def test_coverage_reader_errors_return_no_coverage(self):
        for error in (OSError(), subprocess.TimeoutExpired('php', 15),
                      subprocess.CalledProcessError(1, 'php')):
            with self.subTest(error=type(error).__name__), patch.object(reminders.subprocess, 'run', side_effect=error):
                self.assertEqual(reminders.read_recovery_coverage(), {})
        with patch.object(reminders.subprocess, 'run', return_value=SimpleNamespace(stdout='not JSON')):
            self.assertEqual(reminders.read_recovery_coverage(), {})

    def test_uncovered_recovery_reaches_existing_reminder_path(self):
        args = SimpleNamespace(state_path='unused', log_path='unused', api_base='unused', dry_run=False, threshold_hours=24, cooldown_hours=24)
        for packet in ({}, coverage() | {'next_check_at': '2000-01-01T00:00:00Z'},
                       coverage() | {'recovery_session_ids': []}):
            with self.subTest(packet=packet), patch.object(reminders, 'parse_args', return_value=args), patch.object(reminders, 'load_state', return_value={'sent': {}}), patch.object(reminders, 'request_json', return_value={'blocked_sessions': [recovery()]}), patch.object(reminders, 'read_recovery_coverage', return_value=packet), patch.object(reminders, 'taskflow_report_items', return_value=[]), patch.object(reminders, 'send_email', return_value={'ok': True, 'message_id': 'test'}) as send, patch.object(reminders, 'append_log'), patch.object(reminders, 'write_state'), patch('builtins.print'):
                self.assertEqual(reminders.main(), 0)
                send.assert_called_once()
                body = send.call_args.args[-1]
                self.assertIn('Codex follow-through is overdue/unassigned; no business facts requested', body)
                self.assertNotIn('restart or reuse', body)
                self.assertNotIn('Reply with the decision', body)

    def test_real_human_message_keeps_owner_question(self):
        row = recovery()
        row['work_state'].update(escalation_persona='Sonat', owner_question='Approve the distributor proposal?', blocker_text='Approval needed.')
        body = reminders.build_message(row, datetime(2026, 9, 1, tzinfo=timezone.utc), 48)
        self.assertIn('Approve the distributor proposal?', body)
        self.assertIn('Reply with the decision', body)


    def test_expired_recovery_cannot_hide_behind_reported_blocker(self):
        args = SimpleNamespace(state_path='unused', log_path='unused', api_base='unused', dry_run=False, threshold_hours=24, cooldown_hours=24)
        expired = coverage() | {'next_check_at': '2000-01-01T00:00:00Z'}
        for status, proof in (('reported', 'closeout_proof_marker: blocked_report_sent'),
                              ('clarification_sent', 'Question sent'),
                              ('closed_with_proof', 'Still working; no reply needed'),
                              ('completed', '')):
            item = {'workspaceboard_session': '0eca8e71', 'status': status, 'effective_status': 'closed',
                    'verification_readback': proof, 'completion_or_blocker_email': '<status@example.com>'}
            with self.subTest(status=status), patch.object(reminders, 'parse_args', return_value=args), patch.object(reminders, 'load_state', return_value={'sent': {}}), patch.object(reminders, 'request_json', return_value={'blocked_sessions': [recovery()], 'task_manager_session': {'id': '66963847', 'runtime_status': 'live'}}), patch.object(reminders, 'read_recovery_coverage', return_value=expired), patch.object(reminders, 'taskflow_report_items', return_value=[item]), patch.object(reminders, 'send_email', return_value={'ok': True, 'message_id': 'test'}) as send, patch.object(reminders, 'append_log'), patch.object(reminders, 'write_state'), patch('builtins.print'):
                self.assertEqual(reminders.main(), 0)
                send.assert_called_once()
                self.assertIn('Codex follow-through is overdue/unassigned', send.call_args.args[-1])

    def test_verified_completion_still_suppresses_recovery(self):
        item = {'workspaceboard_session': '0eca8e71', 'status': 'closed_with_proof',
                'verification_readback': 'CRM_ACTIVITY_123_CREATED_AND_LIVE_READBACK_VERIFIED'}
        self.assertIsNotNone(reminders.taskflow_closeout_for_session(recovery(), [item], recovery_requires_completion=True))
        item['status'] = 'reported'
        self.assertIsNone(reminders.taskflow_closeout_for_session(recovery(), [item], recovery_requires_completion=True))
        # Preserve existing closeout behavior for human-decision reminders.
        self.assertIsNotNone(reminders.taskflow_closeout_for_session(recovery(), [item]))


if __name__ == '__main__':
    unittest.main()
