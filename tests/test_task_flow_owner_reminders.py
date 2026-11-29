#!/usr/local/opt/python@3.15/bin/python3.15
"""Owner reminders must not confuse worker deliverables with owner actions."""
import ast
from pathlib import Path
import unittest
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]


def load_filter(path):
    tree = ast.parse(path.read_text())
    names = {'item_truthy', 'should_send_owner_due_email', 'notify_robert'}
    tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    scope = {'Path': Path, 'subprocess': Mock()}
    exec(compile(tree, str(path), 'exec'), scope)
    return scope


class OwnerReminderTests(unittest.TestCase):
    def setUp(self):
        self.scope = load_filter(ROOT / 'scripts/task_flow_due_runner.py')
        self.check = self.scope['should_send_owner_due_email']
        self.pickup = {
            'owner_lane': 'bid',
            'responsible_worker_or_persona': 'Naomi / finance worker',
            'scheduled_action': 'Review new accounting sources in BID; update existing invoice approval rows without posting or paying.',
            'next_update': 'Publish by account/invoice in BID for Robert. Source packet has metadata; obtain source details before asking owner.',
        }

    def test_accounting_pickup_does_not_send(self):
        self.assertFalse(self.check(self.pickup))
        result = self.scope['notify_robert'](Path('unused'), Path('unused'), [self.pickup])
        self.assertEqual(result['reason'], 'no_owner_visible_due_items')
        self.scope['subprocess'].run.assert_not_called()

    def test_worker_blocker_language_is_not_owner_assignment(self):
        self.assertFalse(self.check({**self.pickup, 'next_update': 'Return proof or an exact blocker for Robert.'}))

    def test_finance_owner_with_robert_approval_gates_stays_with_finance(self):
        self.assertFalse(self.check({**self.pickup, 'responsible_worker_or_persona':
                                    'Naomi / finance worker with Robert approval gates'}))

    def test_actual_robert_approval_remains_eligible(self):
        self.assertTrue(self.check({'owner_lane': 'Robert', 'next_update': 'Approve the invoice review.'}))

    def test_explicit_owner_notification_remains_eligible(self):
        for flag in ('notify_robert', 'owner_visible_reminder', 'send_owner_reminder'):
            self.assertTrue(self.check({**self.pickup, flag: True}))
        self.assertTrue(self.check({**self.pickup, 'output_channel': 'email', 'email_due_notice': True}))

    def test_owner_reply_worker_timer_stays_suppressed(self):
        self.assertFalse(self.check({**self.pickup, 'notify_robert': True, 'recurrence': {'rule': 'owner_reply_daily_repeat'}}))


if __name__ == '__main__':
    unittest.main()
