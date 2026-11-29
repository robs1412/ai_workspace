#!/usr/local/opt/python@3.15/bin/python3.15
"""Administrator-started, detached first backup. All output is metadata only."""
import argparse
import contextlib
import datetime
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import runner

BASE = Path(__file__).resolve().parents[2]
REVIEW = BASE / 'tmp/recovery-backup-review'
CONFIG = REVIEW / 'disabled-config.json'


def receipt(value):
    path = REVIEW / 'activation-status.json'
    runner.atomic_json(path, value)
    owner = CONFIG.stat()
    os.chown(path, owner.st_uid, owner.st_gid)


def primary_export_required(config):
    return any(job.get('label') == 'primary-business-databases'
               for job in config.get('database_exports', []))


def check_database_readiness(config, proof):
    if primary_export_required(config):
        if proof.get('global_read_lock_allowed') is not True:
            raise runner.BackupError('Primary database account lacks verified global backup read-lock privilege.')
        if not proof.get('primary_schema_check'):
            raise runner.BackupError('Primary database preflight has not passed.')
    if any('postgres' in job.get('label', '') for job in config.get('database_exports', [])) and not proof.get('postgres_checks'):
        raise runner.BackupError('PostgreSQL preflight has not passed.')


def run(at, allow_database_locks=False, held_activation_lock=None, supervisor_attempt_id=None):
    os.umask(0o077)
    with (contextlib.nullcontext(held_activation_lock) if held_activation_lock is not None
          else (REVIEW / 'activation.lock').open('a')) as lock:
        try:
            if held_activation_lock is None:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 1
        receipt({'status': 'scheduled', 'start_at': at.isoformat(), 'pid': os.getpid()})
        while datetime.datetime.now().astimezone() < at:
            time.sleep(min(30, max(0, (at-datetime.datetime.now().astimezone()).total_seconds())))
        receipt({'status': 'checking', 'pid': os.getpid()})
        try:
            config = json.loads(CONFIG.read_text())
            runner.validate(config)
            if config.get('activation_blockers'):
                raise runner.BackupError('Reviewed activation blockers remain; launch is not ready.')
            if not config.get('key_escrow_verified_at'):
                raise runner.BackupError('Saved recovery key has not been verified.')
            runner.private_file(config['password_file'])
            proof = json.loads((REVIEW/'readiness.json').read_text())
            check_database_readiness(config, proof)
            # Fifteen GiB is always reserved. The dump stream enforces it continuously.
            if shutil.disk_usage(BASE).free < 25*1024**3:
                raise runner.BackupError('Need 25 GiB free before starting; no files were deleted.')
            config['execution_enabled'] = True
            config['activation_blockers'] = []
            receipt({'status': 'running', 'pid': os.getpid(), 'started_at': datetime.datetime.now().astimezone().isoformat()})
            result = runner.run_backup(config, allow_database_locks=allow_database_locks)
            if supervisor_attempt_id:
                result['supervisor_attempt_id'] = supervisor_attempt_id
            receipt(result)
            return 0 if result['status']=='verified_both' else 1
        except Exception as exc:
            message = str(exc) if isinstance(exc, runner.BackupError) else 'Preflight or backup failed; private details suppressed.'
            receipt({'status': 'failed', 'message': message,
                     'supervisor_attempt_id': supervisor_attempt_id})
            return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    when = parser.add_mutually_exclusive_group(required=True)
    when.add_argument('--now', action='store_true')
    when.add_argument('--at', metavar='HH:MM', help='Next occurrence in the Mac mini local timezone.')
    parser.add_argument('--allow-database-write-locks', action='store_true')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if os.geteuid()!=0:
        print('Administrator execution required. Run this helper with sudo; do not change source permissions.')
        return 1
    at = datetime.datetime.now().astimezone()
    if args.at:
        hour, minute = map(int, args.at.split(':'))
        at = at.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if at < datetime.datetime.now().astimezone():
            at += datetime.timedelta(days=1)
    if args.worker:
        return run(at, allow_database_locks=args.allow_database_write_locks)
    # Test the readiness marker before detaching so a missing prerequisite is visible.
    proof = json.loads((REVIEW/'readiness.json').read_text())
    config = json.loads(CONFIG.read_text())
    check_database_readiness(config, proof)
    if config.get('activation_blockers'):
        raise runner.BackupError('Reviewed activation blockers remain; launch is not ready.')
    command = [sys.executable, str(Path(__file__).resolve()), '--worker']
    if args.allow_database_write_locks:
        command.append('--allow-database-write-locks')
    command += ['--at', args.at] if args.at else ['--now']
    child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    print(json.dumps({'detached_worker_pid':child.pid, 'requested_start':at.isoformat(),
                     'status_file':'tmp/recovery-backup-review/activation-status.json',
                     'note':'Survives SSH disconnect; does not survive a Mac reboot.'}))
    return 0


if __name__=='__main__':
    try:
        sys.exit(main())
    except runner.BackupError as error:
        print(str(error))
        sys.exit(1)
    except Exception:
        print('Launch failed; private details suppressed. No successful backup claimed.')
        sys.exit(1)
