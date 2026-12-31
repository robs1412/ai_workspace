"""Read Zach's shipment notices and request one invoice review per incoming order."""
import base64
import json
import re
import subprocess
from email import policy
from email.parser import BytesParser
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
SENDER = 'zachary.johnson@kovaldistillery.com'
ORDER = re.compile(r'https://portal\.koval-distillery\.com/#/warehouse/incoming-orders/view/([1-9]\d*)\b')
READY = re.compile(r'\b(?:can be invoiced|ready (?:to invoice|for invoicing)|please invoice)\b', re.I)


def shipment_orders(raw):
    message = BytesParser(policy=policy.default).parsebytes(raw)
    senders = message.get_all('From', [])
    if len(senders) != 1 or len(senders[0].addresses) != 1:
        return []
    if senders[0].addresses[0].addr_spec.lower() != SENDER:
        return []
    part = message.get_body(preferencelist=('plain', 'html'))
    if not part:
        return []
    body = part.get_content()
    body = re.split(r'(?im)^>+|^-+ Forwarded message|<blockquote|class="gmail_quote', body)[0]
    if not READY.search(body) or not re.search(r'\bshipped\b', body, re.I):
        return []
    return sorted(set(ORDER.findall(body)))


def php(script, data, *args):
    result = subprocess.run(
        ['/usr/local/bin/php', str(SCRIPTS / script), *args],
        input=json.dumps(data), text=True, capture_output=True, timeout=35, check=True,
    )
    return json.loads(result.stdout)


def review(order, message_id, now, apply=False):
    key = 'p32-shipment-' + order
    lookup = {'order': int(order), 'key': key}
    evidence = php('distributor_shipment_source.php', lookup)
    row = evidence['order']
    if evidence['existing']:
        return 'already_routed'
    if not row:
        return 'missing_order'
    if row['category'] != 'Distributor' or int(row['self_dist']):
        return 'outside_scope'
    if int(row['QB_number'] or 0) > 0:
        return 'already_invoiced'
    if not apply:
        return 'would_review'

    source = 'https://mail.google.com/mail/u/0/#all/' + message_id
    portal = 'https://portal.koval-distillery.com/#/warehouse/incoming-orders/view/' + order
    packet = {
        'dedupe_key': key, 'source_ref': source, 'source_links': source + '\n' + portal,
        'intake_channel': 'distributor-shipment-review', 'requester': 'Robert',
        'owner_lane': 'Naomi', 'responsible_worker_or_persona': 'ai',
        'ops_portal_or_domain_task': 'OPS 378175', 'status': 'scheduled',
        'due_or_trigger': now.isoformat(timespec='seconds'),
        'scheduled_action': f'Review distributor shipment {order} for invoicing',
        'requested_deliverable': 'Verified invoice preview or one specific discrepancy',
        'approval_gates': 'Read-only review. Require separate approval for posting and sending.',
        'result_email_required': 'false',
        'next_update': (
            f'P32 distributor intake for incoming order {order}, Gmail message {message_id}. '
            'Use dist-qbo-invoice-workflow. Reconcile existing work and newest correspondence first. '
            'Check Zach’s actual shipment confirmation, latest accepted PO revision, samples, pallets, '
            'shipping date, allocated picklist, WH invoice, QBO duplicates, billing history and terms. '
            'Prepare a single review with totals and evidence. Record the result on this Task Flow key '
            'and in the DB handoff. If already invoiced, verify and close with proof. '
            'No posting, external messages, mailbox changes, new worker or repeat reminders.'
        ),
    }
    result = php('task_flow_mysql_recorder.php', {'event': 'shipment_review_requested', 'packet': packet}, 'record')
    if not result.get('ok') or not php('distributor_shipment_source.php', lookup)['existing']:
        raise RuntimeError('Shipment review readback failed')
    return 'routed'


def poll(state, now, apply=False):
    # The caller owns the accounting poll lock. Cache only Gmail IDs and outcomes.
    path = state / 'shipment-reviews.json'
    previous = json.loads(path.read_text()) if path.exists() else {}
    mailbox = php('distributor_shipment_source.php', {'known': list(previous)})
    seen = {key: previous[key] for key in mailbox['ids'] if key in previous}
    routed = 0
    for key, encoded in mailbox['messages'].items():
        orders = shipment_orders(base64.b64decode(encoded))
        outcomes = {order: review(order, key, now, apply) for order in orders}
        routed += list(outcomes.values()).count('routed')
        if 'missing_order' not in outcomes.values():
            seen[key] = outcomes
    if apply:
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(seen))
        temp.replace(path)
    return {'ok': True, 'checked': len(mailbox['messages']), 'inbox_matches': len(mailbox['ids']),
            'routed': routed}
