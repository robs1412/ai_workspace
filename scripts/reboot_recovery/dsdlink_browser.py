#!/usr/local/opt/python@3.15/bin/python3.15
"""Keep the owner-authorized DSDLink session on Mini; no booking actions."""
import json
import pathlib
import signal
import time
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path('/Users/werkstatt/ai_workspace')
STATE = ROOT / '.private/login-recovery-20261102/dsdlink-state.json'
RECEIPT = ROOT / 'tmp/reboot-prep-20261102/dsdlink-browser.json'

def main():
    stopped = False
    def stop(*_):
        nonlocal stopped
        stopped = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=[
            '--remote-debugging-port=9224', '--remote-debugging-address=127.0.0.1'])
        context = browser.new_context(storage_state=json.loads(STATE.read_text()))
        page = context.new_page()
        page.goto('https://dsdlink.com/Home', wait_until='domcontentloaded', timeout=30000)
        page.wait_for_function("document.title.includes('Dock Time Calendar')", timeout=15000)
        RECEIPT.write_text(json.dumps({'authenticated': True, 'service': 'DSDLink',
            'port': 9224, 'expected_user_id': 376342, 'business_writes': False,
            'verified_epoch': time.time()}))
        while not stopped and browser.is_connected():
            time.sleep(1)
        browser.close()

if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        RECEIPT.write_text(json.dumps({'authenticated': False,
            'error_type': type(error).__name__, 'business_writes': False}))
        raise SystemExit(1)
