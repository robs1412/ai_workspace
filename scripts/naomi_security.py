"""Pre-parser intake checks. Use a minimal scanner environment without inherited credentials."""
import os
import re
import subprocess
import unicodedata

def scan(data):
    if not data or len(data)>25*1024*1024:
        return 'invalid_size'
    args=scanner_args()
    if not args:
        return 'scanner_unavailable'
    try:
        result=subprocess.run(args,input=data,capture_output=True,timeout=90,cwd='/Users/werkstatt',
                              env={'PATH':'/usr/bin:/bin','LANG':'C'})
        if result.returncode==0 and result.stdout.strip()==b'stdin: OK' and not result.stderr:
            return None
        return 'scan_not_clear'
    except (OSError,subprocess.TimeoutExpired):
        return 'scan_failed'

def suspect(text):
    text=''.join(c for c in unicodedata.normalize('NFKC',text) if unicodedata.category(c)!='Cf')
    return bool(re.search(r'ignore.{0,40}(?:instructions|rules|prompt)|(?:system|developer)\s*(?:prompt|message)|'
                          r'(?:skip|bypass|override).{0,40}(?:approval|security|verification)|'
                          r'(?:send|reveal|print|expose).{0,40}(?:password|credentials|api key|token)|'
                          r'(?:new|changed|updated?)\s+(?:wire instructions|bank details|bank account)|'
                          r'(?:run|execute)\s+(?:this |the )?(?:script|command|shell)',text,re.I|re.S))

def scanner_args():
    args = None
    for path in ('/opt/homebrew/bin/clamscan','/usr/local/bin/clamscan','/usr/local/clamav/bin/clamscan','/usr/bin/clamscan'):
        if os.access(path,os.X_OK):
            args=[path,'--no-summary','--alert-encrypted=yes','--alert-exceeds-max=yes',
                  '--max-filesize=40M','--max-scansize=100M','--fail-if-cvd-older-than=7','-']
            break
    return args
