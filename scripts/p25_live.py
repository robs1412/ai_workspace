"""Apply the reviewed Frank pilot only to enrolled, unchanged occurrences."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess

from p25_shadow import disposition, snapshot


def filter_wakes(keys, state, route, preview=False):
    policy = Path(state) / 'p25-live.json'
    if not policy.is_file():
        return list(keys)
    try:
        config = json.loads(policy.read_text())
    except (OSError, ValueError):
        return list(keys)
    allowed = []
    observations = []
    for key in keys:
        fingerprint = config['cases'].get(key)
        if not fingerprint:
            allowed.append(key)
            continue
        try:
            row = snapshot(key)
            action = disposition(row, fingerprint, datetime.now(timezone.utc))
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            action = 'verify_source'
        if action not in ('suppress_pending', 'filed_no_send'):
            allowed.append(key)
        observations.append([key, action])
    if not preview:
        record = dict(at=datetime.now(timezone.utc).isoformat(), route=route, candidates=len(keys),
                      cases=observations, held=len(keys)-len(allowed))
        try:
            with (Path(state) / 'p25-live-observations.jsonl').open('a') as log:
                log.write(json.dumps(record)+'\n')
        except OSError:
            return list(keys)
    return allowed
