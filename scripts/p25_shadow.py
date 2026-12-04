"""Compare exact P14 occurrences offline. The SQLite ledger is private to the observer."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import subprocess

SCRIPTS = Path(__file__).resolve().parent


def snapshot(key):
    def read(name):
        out = subprocess.check_output(['php', str(SCRIPTS / name), key], timeout=12)
        return json.loads(out)

    before = read('p25_shadow_evidence.php')
    receipt = read('p25_case_receipt.php')
    after = read('p25_shadow_evidence.php')
    coherent = before == after and all(receipt[k] == after[k] for k in ('revision', 'status'))
    return receipt | after | {'coherent': coherent}


def disposition(row, previous, now, started=None):
    if not row['coherent'] or not row['source_verified']:
        return 'verify_source'
    if row.get('canonical_case'):
        return 'verify_canonical'
    if previous and previous != row['fingerprint']:
        return 'review_revision'
    if row['status'] == 'no_action_closed' and row['no_send'] and not row['revision']:
        return 'filed_no_send'
    if not row['recorded_audit_matches'] or not row['recipient_bound']:
        if row.get('intake_selected') and not row['revision'] and row['status'] not in ('closed_with_proof', 'no_action_closed', 'completed'):
            return 'review_due_intake'
        return 'verify_evidence'
    state = row['last_observed']
    if state == 'pending':
        try:
            age = now - datetime.fromisoformat(row['checked_at'])
        except (ValueError, TypeError):
            return 'await_verified_poll'
        if timedelta(0) <= age <= timedelta(minutes=5) and row['status'] == 'waiting_owner_decision':
            return 'suppress_pending'
        return 'await_verified_poll'
    if state in ('answered', 'already_resolved', 'withdrawn', 'expired'):
        if row['status'] in ('closed_with_proof', 'completed', 'no_action_closed'):
            return 'verify_closed_disposition'
        if started:
            try:
                observed = datetime.fromisoformat(row['checked_at'])
                if observed < started and not row.get('intake_selected'):
                    return 'baseline_' + state
            except (TypeError, ValueError):
                return 'verify_evidence'
        return 'review_' + state
    return 'verify_evidence'


def observe(db, row, now):
    # Commit the eligibility decision and its claim together. Multiple observers can share this file.
    db.execute('BEGIN IMMEDIATE')
    with db:
        key = row['case']
        previous = db.execute('SELECT fingerprint FROM sources WHERE occurrence=?', (key,)).fetchone()
        epoch = db.execute('SELECT MIN(observed_at) FROM observations').fetchone()[0]
        started = datetime.fromisoformat(epoch) if epoch else now
        action = disposition(row, previous and previous[0], now, started)
        if row['coherent'] and row['source_verified']:
            # A changed source requires explicit re-baselining after review.
            db.execute('INSERT OR IGNORE INTO sources VALUES (?,?)', (key, row['fingerprint']))
        if action.startswith('review_'):
            # Previously observed due intake may become eligible again after a later dated check.
            claim_action = action + '/' + str(row['last_observed'])
            if action == 'review_due_intake':
                claim_action += '/' + str(row.get('next_check_at'))
                last = db.execute('SELECT MAX(observed_at) FROM observations WHERE occurrence=? AND action=?',
                                  (key, action)).fetchone()[0]
                if last and now - datetime.fromisoformat(last) >= timedelta(minutes=5):
                    db.execute('DELETE FROM claims WHERE occurrence=? AND fingerprint=? AND revision=? AND action=?',
                               (key, row['fingerprint'], row['revision'] or '', claim_action))
            inserted = db.execute('INSERT OR IGNORE INTO claims VALUES (?,?,?,?)',
                                  (key, row['fingerprint'], row['revision'] or '', claim_action))
            if not inserted.rowcount:
                action = 'duplicate_claim'
        db.execute('INSERT INTO observations VALUES (?,?,?,?)',
                   (key, now.isoformat(), row['fingerprint'], action))
        evidence = {field: row.get(field) for field in ('status', 'revision', 'last_observed', 'sent_handoff',
                    'next_check_at', 'checked_at', 'intake_selected', 'canonical_case', 'no_send',
                    'source_verified', 'coherent', 'recorded_audit_matches', 'recipient_bound')}
        db.execute('INSERT INTO comparisons VALUES (?,?,?)', (key, now.isoformat(), json.dumps(evidence)))
    return action


def open_ledger(path):
    db = sqlite3.connect(path, timeout=15)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS sources(occurrence TEXT PRIMARY KEY, fingerprint TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS claims(occurrence TEXT, fingerprint TEXT, revision TEXT, action TEXT,
                                          PRIMARY KEY(occurrence, fingerprint, revision, action));
        CREATE TABLE IF NOT EXISTS comparisons(occurrence TEXT, observed_at TEXT, evidence TEXT);
        CREATE TABLE IF NOT EXISTS observations(occurrence TEXT, observed_at TEXT, fingerprint TEXT, action TEXT);
    """)
    return db


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ledger', type=Path, required=True)
    parser.add_argument('--preview-helper', type=Path, required=True,
                        help='Existing P14 read-only preview (bounded queue page)')
    parser.add_argument('--include-preview', action='store_true', help='Also observe occurrences on this intake page')
    parser.add_argument('case', nargs='*')
    args = parser.parse_args()
    db = open_ledger(args.ledger)
    preview = json.loads(subprocess.check_output(['php', str(args.preview_helper), 'preview'], timeout=45))
    cases = list(dict.fromkeys(args.case + (preview['pending'] if args.include_preview else [])))
    if not cases and not args.include_preview:
        parser.error('Specify exact cases or --include-preview')
    for key in cases:
        try:
            row = snapshot(key)
        except (subprocess.SubprocessError, ValueError) as error:
            print(json.dumps({'case': key, 'shadow': 'verify_source', 'error': type(error).__name__}), flush=True)
            continue
        row['intake_selected'] = key in preview['pending']
        now = datetime.now(timezone.utc)
        print(json.dumps({'case': key, 'at': now.isoformat(), 'status': row['status'],
                          'canonical_case': row['canonical_case'], 'in_preview_page': row['intake_selected'], 'next_check_at': row['next_check_at'], 'audit_state': row['last_observed'],
                          'shadow': observe(db, row, now)}), flush=True)
