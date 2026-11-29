#!/usr/local/opt/python@3.15/bin/python3.15
"""Install the approved backup supervisor. Does not stop an existing backup."""
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import argparse
import time
import stat

import runner
import launch_backup

LABEL='com.koval.recovery-backup'
WORKSPACE=Path('/Users/werkstatt/ai_workspace')
SOURCE=WORKSPACE/'scripts/recovery_backup'
REVIEW=WORKSPACE/'tmp/recovery-backup-review'
LEGACY_HOME=Path('/Users/werkstatt/.local/recovery-backup/service')
ROOT_BASE=Path('/Library/Application Support/KOVALRecoveryBackup')
HOME_DIR=ROOT_BASE/'service'
PLIST=Path('/Library/LaunchDaemons')/(LABEL+'.plist')
RUNTIME_FILES=['daemon.py','runner.py','inventory.py','launch_backup.py','primary_mysql.php','nightly_schedule.py']


def secure_directory(path):
    path=Path(path)
    # Every ancestor must be root-controlled; never harden a user's home tree.
    for parent in reversed(path.parents):
        if parent.is_symlink() or parent.stat().st_uid != 0 or parent.stat().st_mode & 0o022:
            raise RuntimeError('Installation ancestry is not root-controlled.')
    path.mkdir(mode=0o700,parents=False,exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != 0:
        raise RuntimeError('Unsafe installation directory.')
    path.chmod(0o700)


def protected_json(path):
    path=Path(path)
    if path.parent.is_symlink() or path.parent.stat().st_uid != 0:
        raise RuntimeError('Unsafe installed state directory.')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise RuntimeError('Unsafe installed state file.')
        with os.fdopen(fd,'r') as stream:
            fd=None
            return json.load(stream)
    finally:
        if fd is not None:os.close(fd)


def write_plist(path, value):
    temporary=path.with_suffix('.plist.new')
    if temporary.exists() or temporary.is_symlink():
        raise RuntimeError('Installation temporary file already exists.')
    with temporary.open('xb') as stream:plistlib.dump(value,stream)
    os.chown(temporary,0,0);temporary.chmod(0o644);os.replace(temporary,path)


def upgrade_nightly():
    if os.geteuid()!=0:
        print('Administrator execution is required once to upgrade the protected supervisor.')
        return 1
    import nightly_schedule
    os.umask(0o077)
    secure_directory(ROOT_BASE)
    old=HOME_DIR if (HOME_DIR/'config.json').exists() else LEGACY_HOME
    config=protected_json(old/'config.json')
    nightly_schedule.load(nightly_schedule.SCHEDULE,config['status_owner_uid'])
    runner.validate(config)
    if config.get('database_exports'):
        raise RuntimeError('Nightly approval excludes remote SQL exports.')
    upgrade_label=LABEL+'-upgrade'
    already=subprocess.run(['launchctl','print','system/'+upgrade_label],capture_output=True)
    if already.returncode==0:
        print(json.dumps({'upgrade_already_registered':True,'active_backup_preserved':True}))
        return 0
    bundle=ROOT_BASE/'upgrade-runtime'
    secure_directory(bundle)
    for name in RUNTIME_FILES+['install_daemon.py','idle_upgrade.py']:
        target=bundle/name
        if target.is_symlink():raise RuntimeError('Unexpected upgrade destination.')
        shutil.copyfile(SOURCE/name,target);os.chown(target,0,0);target.chmod(0o600)
    runner.atomic_json(bundle/'upgrade-plan.json',{
        'old_home':str(old),'activated_at':time.time(),
        'owner_uid':config['status_owner_uid'],'owner_gid':config['status_owner_gid']})
    upgrade_plist=PLIST.with_name(upgrade_label+'.plist')
    value={'Label':upgrade_label,'ProgramArguments':['/usr/local/opt/python@3.15/bin/python3.15',str(bundle/'idle_upgrade.py')],
           'WorkingDirectory':str(ROOT_BASE),'RunAtLoad':True,'ProcessType':'Background',
           'KeepAlive':{'SuccessfulExit':False},
           'ThrottleInterval':60,'Umask':63,'StandardOutPath':str(ROOT_BASE/'upgrade.log'),
           'StandardErrorPath':str(ROOT_BASE/'upgrade.log'),
           'EnvironmentVariables':{'PATH':'/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'}}
    write_plist(upgrade_plist,value)
    enabled=subprocess.run(['launchctl','enable','system/'+upgrade_label],capture_output=True)
    loaded=subprocess.run(['launchctl','bootstrap','system',str(upgrade_plist)],capture_output=True)
    if enabled.returncode or loaded.returncode:raise RuntimeError('Deferred updater could not start.')
    print(json.dumps({'upgrade_queued':True,'active_backup_preserved':True,
                     'schedule':'23:00 America/Chicago','retention_enabled':False,
                     'note':'Waits for current backup to finish before replacing idle supervisor.'}))
    return 0


def definition():
    return {'Label':LABEL,'ProgramArguments':['/usr/local/opt/python@3.15/bin/python3.15',str(HOME_DIR/'runtime/daemon.py'),
             '--state-dir',str(HOME_DIR)],'WorkingDirectory':str(WORKSPACE),
            'RunAtLoad':True,'KeepAlive':True,'ThrottleInterval':60,'ExitTimeOut':30,
            'ProcessType':'Background','LowPriorityIO':True,'Nice':10,'Umask':63,
            'EnvironmentVariables':{'PATH':'/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'},
            'StandardOutPath':str(HOME_DIR/'service.log'),'StandardErrorPath':str(HOME_DIR/'service.log')}


def install():
    if os.geteuid()!=0:
        print('Run with sudo to install the system LaunchDaemon.')
        return 1
    current=subprocess.run(['launchctl','print','system/'+LABEL],capture_output=True)
    if current.returncode==0:
        print(json.dumps({'installed':True,'already_loaded':True,'existing_run_preserved':True}))
        return 0
    os.umask(0o077)
    config=json.loads((REVIEW/'disabled-config.json').read_text())
    owner=(REVIEW/'disabled-config.json').stat()
    config['status_owner_uid']=owner.st_uid
    config['status_owner_gid']=owner.st_gid
    proof=json.loads((REVIEW/'readiness.json').read_text())
    runner.validate(config)
    if not config.get('key_escrow_verified_at') or config.get('activation_blockers'):
        raise RuntimeError('Backup prerequisites missing.')
    launch_backup.check_database_readiness(config, proof)
    runner.private_file(config['password_file'])
    if HOME_DIR.is_symlink():raise RuntimeError('Unexpected installation location.')
    secure_directory(ROOT_BASE)
    secure_directory(HOME_DIR)
    os.chown(HOME_DIR,0,0);HOME_DIR.chmod(0o700)
    runtime=HOME_DIR/'runtime';runtime.mkdir(mode=0o700,exist_ok=True)
    for name in RUNTIME_FILES:
        target=runtime/name
        if target.is_symlink():raise RuntimeError('Unexpected installed file.')
        shutil.copyfile(SOURCE/name,target);os.chown(target,0,0);target.chmod(0o600)
    # Configuration and runtime survive cleanup of the development review directory.
    for job in config['database_exports']:
        job['argv']=[str(runtime/'primary_mysql.php') if x==str(SOURCE/'primary_mysql.php') else x for x in job['argv']]
    config.setdefault('excluded_paths',[]).append(str(HOME_DIR))
    runner.atomic_json(HOME_DIR/'config.json',config)
    runner.atomic_json(HOME_DIR/'readiness.json',proof)
    import nightly_schedule
    nightly_schedule.load(nightly_schedule.SCHEDULE,config['status_owner_uid'])
    if not (HOME_DIR/'nightly-activation.json').exists():
        runner.atomic_json(HOME_DIR/'nightly-activation.json',{'activated_at':time.time(),'version':2})
    # Do not reset an existing supervisor receipt or retry count on reinstallation.
    if not (HOME_DIR/'supervisor.json').exists():runner.atomic_json(HOME_DIR/'supervisor.json',{})
    log=HOME_DIR/'service.log';log.touch(mode=0o600,exist_ok=True)
    temporary=PLIST.with_suffix('.plist.new')
    if temporary.exists() or temporary.is_symlink():raise RuntimeError('Installation temporary file already exists.')
    with temporary.open('xb') as stream:plistlib.dump(definition(),stream)
    os.chown(temporary,0,0);temporary.chmod(0o644);os.replace(temporary,PLIST)
    for command in [['launchctl','enable','system/'+LABEL],['launchctl','bootstrap','system',str(PLIST)]]:
        if subprocess.run(command,capture_output=True).returncode:raise RuntimeError('Service activation failed.')
    result=subprocess.run(['launchctl','print','system/'+LABEL],capture_output=True)
    print(json.dumps({'installed':True,'loaded':result.returncode==0,'existing_run_preserved':True,
                     'automatic_retry_limit':3,'retry_delay_minutes':30,'daily_schedule_enabled':False}))
    return 0 if result.returncode==0 else 1


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--upgrade-nightly',action='store_true')
    args=parser.parse_args()
    try:raise SystemExit(upgrade_nightly() if args.upgrade_nightly else install())
    except Exception:
        print('Daemon installation failed; private details suppressed. Existing backup was not stopped.')
        raise SystemExit(1)
