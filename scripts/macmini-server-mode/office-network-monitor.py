#!/usr/local/opt/python@3.15/bin/python3.15
"""Read-only router telemetry. Never log credentials, sessions, or RPC bodies."""
import concurrent.futures
import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request

ROOT = Path('/Users/werkstatt/ai_workspace')
STATE = Path('/Users/werkstatt/.local/state/office-network-monitor')
URL = 'http://192.168.55.1/ubus'


def rpc(obj, method, args, session='0' * 32):
    request = urllib.request.Request(URL, data=json.dumps({
        'jsonrpc': '2.0', 'id': 1, 'method': 'call',
        'params': [session, obj, method, args],
    }).encode(), headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=8) as response:
        result = json.load(response).get('result', [])
    if not result or result[0] != 0 or len(result) < 2:
        raise RuntimeError('Management method unavailable')
    return result[1]


def ping(host):
    try:
        result = subprocess.run(['/sbin/ping', '-n', '-q', '-c', '3',
                                 '-W', '1000', host], capture_output=True,
                                text=True, timeout=6)
        loss = re.search(r'([\d.]+)% packet loss', result.stdout)
        latency = re.search(r'= ([\d.]+)/([\d.]+)/([\d.]+)/', result.stdout)
        return {'loss_pct': float(loss[1]) if loss else None,
                'avg_ms': float(latency[2]) if latency else None}
    except subprocess.TimeoutExpired:
        return {'loss_pct': None, 'avg_ms': None, 'status': 'probe_timeout'}


def collect(previous):
    reference = re.findall(r'`([^`]+)`', (ROOT / 'router.md').read_text())[0]
    password = Path(reference).expanduser().read_text().strip()
    session = rpc('session', 'login', {'username': 'root', 'password': password,
                                      'timeout': 30})['ubus_rpc_session']
    device = rpc('network.device', 'status', {'name': 'wan'}, session)
    info = rpc('system', 'info', {}, session)
    sqm = rpc('uci', 'get', {'config': 'sqm'}, session)['values']
    queue = next((v for v in sqm.values() if v.get('interface') == 'wan'), {})
    counters = {k: device['statistics'][k] for k in
                ['tx_bytes', 'rx_bytes', 'tx_errors', 'rx_errors', 'tx_dropped']}
    now = time.time()
    row = {'timestamp': datetime.datetime.now(datetime.timezone.utc).isoformat(),
           'epoch': now, 'status': 'ok', 'uptime': info['uptime'],
           'wan_up': device.get('up'), 'wan_carrier': device.get('carrier'),
           'wan_link': device.get('speed'), 'load_1m': info['load'][0] / 65536,
           'sqm': {k: queue.get(k) for k in
                   ['enabled', 'upload', 'download', 'qdisc', 'script']},
           'counters': counters, 'flags': []}
    if (previous.get('status') == 'ok' and
            info['uptime'] >= previous.get('uptime', float('inf'))):
        elapsed = now - previous['epoch']
        deltas = {k: v - previous['counters'][k] for k, v in counters.items()}
        if 1 < elapsed < 300 and min(deltas.values()) >= 0:
            row['sample_seconds'] = round(elapsed, 2)
            row['upload_mbps'] = round(deltas['tx_bytes'] * 8 / elapsed / 1e6, 3)
            row['download_mbps'] = round(deltas['rx_bytes'] * 8 / elapsed / 1e6, 3)
            row['error_deltas'] = {k: v for k, v in deltas.items() if 'bytes' not in k}
            limit = float(queue.get('upload', 0)) / 1000
            if queue.get('enabled') == '1' and limit:
                row['upload_limit_utilization_pct'] = round(row['upload_mbps'] / limit * 100, 1)
                if row['upload_limit_utilization_pct'] >= 90:
                    row['flags'].append('high_upload_utilization')
            if deltas['tx_errors'] or deltas['rx_errors']:
                row['flags'].append('wan_interface_errors')
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        probes = dict(zip(['gateway', 'internet'], executor.map(ping, ['192.168.55.1', '1.1.1.1'])))
    row['probes'] = probes
    for name, probe in probes.items():
        if probe.get('loss_pct') is None or probe.get('loss_pct', 0) > 0:
            row['flags'].append(name + '_probe_loss_or_unavailable')
        if probe.get('avg_ms') is not None and probe['avg_ms'] > (10 if name == 'gateway' else 150):
            row['flags'].append(name + '_high_latency')
    return row


def main():
    os.umask(0o077)
    STATE.mkdir(parents=True, exist_ok=True)
    latest = STATE / 'latest.json'
    try:
        previous = json.loads(latest.read_text()) if latest.exists() else {}
        row = collect(previous)
    except Exception as error:
        row = {'timestamp': datetime.datetime.now(datetime.timezone.utc).isoformat(),
               'status': 'error', 'error_type': type(error).__name__}
    history = STATE / 'samples.jsonl'
    if history.exists() and history.stat().st_size > 10_000_000:
        history.replace(STATE / 'samples.previous.jsonl')
    with history.open('a') as output:
        output.write(json.dumps(row, separators=(',', ':')) + '\n')
    temporary = STATE / 'latest.tmp'
    temporary.write_text(json.dumps(row, indent=2) + '\n')
    temporary.replace(latest)
    print(json.dumps(row))
    return 0 if row['status'] == 'ok' else 1


if __name__ == '__main__':
    if '--watch' in sys.argv:
        os.umask(0o077)
        STATE.mkdir(parents=True, exist_ok=True)
        lock = (STATE / 'monitor.lock').open('a+')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        lock.seek(0)
        lock.truncate()
        lock.write(str(os.getpid()) + '\n')
        lock.flush()
        while True:
            started = time.monotonic()
            main()
            time.sleep(max(1, 60 - (time.monotonic() - started)))
    raise SystemExit(main())
