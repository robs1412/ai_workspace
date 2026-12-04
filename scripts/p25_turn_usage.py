"""Read metadata for specified P14 turns. Emit no prompt, tool content or private link."""
import argparse
import json
from pathlib import Path
import re

CASE = re.compile(r'\b(?:p14-notice-)?(board|flow)[ -]?(\d{6,})\b', re.I)
DISPATCH = re.compile(r'^P14 (?:intake )?dispatch\s*[0-9a-f]{16}\b', re.I)
SINGLE_CASE = re.compile(r'\s+case\s+' + CASE.pattern + r'\.(?=\s|$)', re.I)
CONTINUATION = re.compile(r'\s*[,/]\s*([0-9]+)\b')
SHARED = re.compile(r'\b(?:also (?:handle|review)|another case|other cases?|both cases|multi-case)\b', re.I)


def dispatch_scope(message):
    dispatch = DISPATCH.match(message)
    cases = set()
    for occurrence in CASE.finditer(message):
        lane, number = occurrence.groups()
        prefix = 'p14-notice-' + lane.lower() + '-'
        cases.add(prefix + number)
        pos = occurrence.end()
        while tail := CONTINUATION.match(message, pos):
            suffix = tail[1]
            # A shortened suffix inherits leading digits from the preceding case.
            if len(suffix) > len(number) or len(suffix) < 4:
                break
            number = number[:-len(suffix)] + suffix
            cases.add(prefix + number)
            pos = tail.end()
    singleton = bool(dispatch and SINGLE_CASE.match(message, dispatch.end())
                     and len(cases) == 1 and not SHARED.search(message))
    return cases, singleton


COUNTERS = ('input_tokens', 'cached_input_tokens', 'output_tokens')


def measure(lines, wanted, since=None, until=None):
    previous = None
    active = None
    prior_turn = False
    for line in lines:
        row = json.loads(line)
        event = row['payload']
        kind = event.get('type') if row['type'] == 'event_msg' else None
        if kind == 'task_started':
            active = None
            in_window = since and since <= row['timestamp'] and (not until or row['timestamp'] < until)
            if event.get('turn_id') in wanted or in_window:
                active = dict(turn=event['turn_id'], start=row['timestamp'], cases=set(), model=None,
                              complete=False, reused_thread=prior_turn, dedicated=True, usage_known=True, counters=[0, 0, 0], calls=0, peak_input=0)
            prior_turn = True
        elif active and row['type'] == 'turn_context':
            active['model'] = event.get('model')
        elif active and row['type'] == 'response_item' and event.get('role') == 'user':
            msg = ' '.join(i.get('text', '') for i in event.get('content', []))
            cases, singleton = dispatch_scope(msg)
            if not singleton or active['cases']:
                active['dedicated'] = False
            active['cases'].update(cases)
        elif kind == 'token_count' and event.get('info'):
            info = event['info']
            total = tuple((info.get('total_token_usage') or {}).get(key) for key in COUNTERS)
            last = tuple((info.get('last_token_usage') or {}).get(key) for key in COUNTERS)
            if any(type(value) is not int or value < 0 for value in total + last):
                if active:
                    active['usage_known'] = False
                previous = None
                continue
            if active and total != previous:
                if previous is None or tuple(a-b for a,b in zip(total, previous)) != last:
                    active['usage_known'] = False
                active['calls'] += 1
                active['peak_input'] = max(active['peak_input'], last[0])
                active['counters'] = [a+b for a,b in zip(active['counters'], last)]
            previous = total
        elif active and kind == 'task_complete' and event.get('turn_id') == active['turn']:
            total, cached, output = active.pop('counters')
            cases = sorted(active.pop('cases'))
            known = active.pop('usage_known') and active['calls'] > 0
            dedicated = active.pop('dedicated') and len(cases) == 1 and known
            if not known:
                active.update(calls=None, peak_input=None)
            if not cases and active['turn'] not in wanted:
                active = None
                continue
            yield active | dict(complete=True, cases=cases, attribution='one occurrence' if dedicated else 'unattributed',
                                wakes=1, uncached_input=total-cached if known else None,
                                cached_input=cached if known else None, output=output if known else None)
            active = None


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rollout', type=Path)
    parser.add_argument('turn', nargs='*')
    parser.add_argument('--since', help='Inclusive UTC timestamp as YYYY-MM-DDTHH:MM:SSZ')
    parser.add_argument('--until', help='Exclusive UTC timestamp as YYYY-MM-DDTHH:MM:SSZ')
    args = parser.parse_args()
    if not args.turn and not args.since:
        parser.error('Specify exact turns or a UTC window')
    from datetime import datetime
    def instant(value):
        if value is None:
            return None
        return datetime.strptime(value, '%Y-%m-%dT%H:%M:%SZ').strftime('%Y-%m-%dT%H:%M:%S.000Z')
    with args.rollout.open() as stream:
        rows = list(measure(stream, set(args.turn), instant(args.since), instant(args.until)))
    print(json.dumps(rows))
    if set(args.turn) - {r['turn'] for r in rows}:
        raise SystemExit('Missing complete turn')
