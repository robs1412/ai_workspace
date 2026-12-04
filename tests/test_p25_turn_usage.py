import json
import unittest

from scripts.p25_turn_usage import COUNTERS, measure


class TurnAttribution(unittest.TestCase):
    def measured(self, prompt, counters=True):
        def event(kind, **fields):
            return dict(type='event_msg', payload=dict(type=kind, **fields))

        def usage(n):
            totals = dict(zip(COUNTERS, [10*n, 7*n, 0]))
            return event('token_count', info=dict(total_token_usage=totals, last_token_usage=totals))

        rows = [usage(0), event('task_started', turn_id='turn'),
                dict(type='response_item', payload=dict(role='user', content=[dict(text='P14 dispatch0123456789abcdef '+prompt)]))]
        if counters:
            rows.append(usage(1))
        rows.append(event('task_complete', turn_id='turn'))
        result, = measure((json.dumps(row | dict(timestamp='now')) for row in rows), {'turn'})
        return result

    def test_board_list(self):
        r = self.measured('cases board217618,204535,219839.')
        self.assertEqual(r['cases'], ['p14-notice-board-'+n for n in ('204535','217618','219839')])
        self.assertEqual(r['attribution'], 'unattributed')

    def test_shortened_flow_list(self):
        r = self.measured('fivecases flow2783146/3156/3157/3158/3160.')
        self.assertEqual(r['cases'], ['p14-notice-flow-278'+n for n in ('3146','3156','3157','3158','3160')])
        self.assertEqual(r['attribution'], 'unattributed')

    def test_explicit_singleton(self):
        r = self.measured('case p14-notice-flow-2783065. Source event2783065.')
        self.assertEqual((r['attribution'], r['uncached_input'], r['output']), ('one occurrence',3,0))

    def test_ambiguous(self):
        for prompt in ('fivecases flow2783146.', 'case flow2783146 plus others.', 'cases unknown.'):
            self.assertEqual(self.measured(prompt)['attribution'], 'unattributed')

    def test_missing_usage(self):
        r = self.measured('case flow2783065.', counters=False)
        self.assertIsNone(r['output'])
        self.assertIsNone(r['calls'])
        self.assertEqual(r['wakes'], 1)
