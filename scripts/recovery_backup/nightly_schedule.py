"""Data-only operator schedule and durable local-date claims."""
import datetime as dt
import json
import os
from pathlib import Path
import stat
from zoneinfo import ZoneInfo

SCHEDULE = Path('/Users/werkstatt/ai_workspace/scripts/recovery_backup/nightly-schedule.json')
ZONE = ZoneInfo('America/Chicago')


def load(path, owner_uid):
    path = Path(path)
    # Resolve every component through already-open directory descriptors. A
    # concurrent parent rename cannot turn this into an arbitrary file read.
    directory = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in path.absolute().parts[1:-1]:
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner_uid
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 4096):
            raise ValueError('Unsafe schedule file metadata.')
        raw = os.read(fd, 4097)
    finally:
        os.close(fd)
    value = json.loads(raw)
    if set(value) != {'version', 'enabled', 'timezone', 'hour', 'minute', 'retention_enabled'}:
        raise ValueError('Unsupported schedule fields.')
    if (type(value['version']) is not int or value['version'] != 1
            or type(value['enabled']) is not bool
            or value['timezone'] != 'America/Chicago'
            or type(value['hour']) is not int or not 0 <= value['hour'] <= 23
            or type(value['minute']) is not int or not 0 <= value['minute'] <= 59
            or value['retention_enabled'] is not False):
        raise ValueError('Invalid schedule values.')
    return value


def occurrence(schedule, date):
    wall=dt.datetime.combine(date,dt.time(schedule['hour'],schedule['minute']))
    for minutes in range(181):
        proposed=wall+dt.timedelta(minutes=minutes)
        candidate=proposed.replace(tzinfo=ZONE,fold=0)
        normalized=dt.datetime.fromtimestamp(candidate.timestamp(),ZONE)
        if normalized.replace(tzinfo=None)==proposed:
            return normalized
    raise ValueError('Could not resolve daily wall time.')


def slot(schedule, now):
    """Most recent daily slot; fold=0 gives one identity on fall-back dates.

    Nonexistent spring-forward times run at the first real instant at/after
    their wall time. The approved 23:00 time is never ambiguous/nonexistent.
    """
    local = dt.datetime.fromtimestamp(now, ZONE)
    date = local.date()
    candidate = occurrence(schedule,date)
    if candidate.timestamp() > now:
        date -= dt.timedelta(days=1)
        candidate = occurrence(schedule,date)
    return date.isoformat(), candidate.timestamp()


def due(schedule, state, now, activated_at):
    if not schedule['enabled']:
        return None
    key, at = slot(schedule, now)
    if at < activated_at:
        return None
    claim = state.get('nightly', {}).get(key, {})
    if claim.get('complete') or claim.get('attempts', 0) >= 3:
        return None
    if now < claim.get('next_attempt_at', 0):
        return None
    return key


def next_at(schedule, now):
    local = dt.datetime.fromtimestamp(now, ZONE)
    candidate = occurrence(schedule,local.date())
    if candidate.timestamp() <= now:
        candidate = occurrence(schedule,local.date() + dt.timedelta(days=1))
    return candidate.isoformat()
