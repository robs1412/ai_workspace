"""Root-owned, frozen upgrade bundle; never stop a live backup."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import tempfile

import runner
import install_daemon as installer


@contextlib.contextmanager
def exclusive(path):
    with Path(path).open('a') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            try:
                yield True
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)


def idle(state, receipt, now):
    if receipt.get('status') not in {'verified_both', 'incomplete', 'failed'}:
        return False
    return bool(state.get('complete') or state.get('attempts', 0) >= 3
                or state.get('next_attempt_at', 0) > now + 60)


def publish(plan, phase):
    value={'phase':phase,'checked_at':time.time(),'active_backup_preserved':True,
           'target_version':2,'retention_enabled':False}
    runner.atomic_json(installer.ROOT_BASE/'upgrade-status.json',value)
    public=installer.REVIEW/'upgrade-status.json'
    runner.atomic_json(public,value)
    os.chown(public,plan['owner_uid'],plan['owner_gid'])


def migrate(bundle, plan, old):
    """Caller holds both old activation and controller locks."""
    home=installer.HOME_DIR
    installer.secure_directory(home)
    runtime=home/'runtime'
    installer.secure_directory(runtime)
    # Copy only explicit reviewed immutable bundle files; never mutable repo code.
    for name in installer.RUNTIME_FILES:
        source=bundle/name
        if source.is_symlink() or source.stat().st_uid != 0:
            raise RuntimeError('Unsafe staged runtime.')
        target=runtime/name
        if target.is_symlink():
            raise RuntimeError('Unsafe runtime destination.')
        fd,temporary=tempfile.mkstemp(prefix=name+'.',dir=runtime)
        temp=Path(temporary)
        with os.fdopen(fd,'wb') as dst, source.open('rb') as src:
            shutil.copyfileobj(src,dst)
        os.chown(temp,0,0);temp.chmod(0o600);os.replace(temp,target)
    for name in ['config.json','readiness.json','supervisor.json','activation-status.json']:
        source=old/name
        if source.exists() and old != home:
            if source.is_symlink():
                raise RuntimeError('Unsafe state source.')
            runner.atomic_json(home/name,installer.protected_json(source))
    activation=home/'nightly-activation.json'
    if not activation.exists():
        runner.atomic_json(activation,{'activated_at':plan['activated_at'],'version':2})
    (home/'service.log').touch(mode=0o600,exist_ok=True)
    installer.write_plist(installer.PLIST,installer.definition())
    runner.atomic_json(home/'runtime-version.json',{'version':2})


def main():
    if os.geteuid()!=0:
        raise RuntimeError('Administrator execution required.')
    os.umask(0o077)
    bundle=Path(__file__).resolve().parent
    plan=json.loads((bundle/'upgrade-plan.json').read_text())
    old=Path(plan['old_home'])
    if old not in {installer.LEGACY_HOME,installer.HOME_DIR}:
        raise RuntimeError('Unexpected old service directory.')
    config=installer.protected_json(old/'config.json')
    stage=Path(config['staging_root'])
    with exclusive(installer.ROOT_BASE/'upgrade.lock') as owned:
        if not owned:
            return
        if (installer.HOME_DIR/'runtime-version.json').exists():
            # A previous updater may have crashed after writing files but before
            # bootstrap. The plist always points to the new protected runtime.
            running=subprocess.run(['launchctl','print','system/'+installer.LABEL],capture_output=True)
            if running.returncode==0 and str(installer.HOME_DIR).encode() in running.stdout:
                publish(plan,'complete')
                return
        while True:
            with exclusive(old/'activation.lock') as activation_owned:
                if activation_owned:
                    with exclusive(stage/'run.lock') as stage_owned:
                        if stage_owned:
                            state=installer.protected_json(old/'supervisor.json')
                            receipt=installer.protected_json(old/'activation-status.json')
                            if idle(state,receipt,time.time()):
                                publish(plan,'migrating_idle_supervisor')
                                # Locks exclude any backup start during the stop.
                                present=subprocess.run(['launchctl','print','system/'+installer.LABEL],capture_output=True)
                                if present.returncode==0:
                                    stopped=subprocess.run(['launchctl','bootout','system/'+installer.LABEL],capture_output=True)
                                    if stopped.returncode:
                                        raise RuntimeError('Could not stop idle supervisor.')
                                migrate(bundle,plan,old)
                                break
            publish(plan,'waiting_for_current_backup_to_finish')
            time.sleep(30)
        # Start only after releasing both old locks; state and receipts preserved.
        enabled=subprocess.run(['launchctl','enable','system/'+installer.LABEL],capture_output=True)
        started=subprocess.run(['launchctl','bootstrap','system',str(installer.PLIST)],capture_output=True)
        if enabled.returncode or started.returncode:
            raise RuntimeError('Updated service could not start.')
        publish(plan,'complete')


if __name__=='__main__':
    try:
        main()
    except Exception:
        print('Deferred backup upgrade failed; private details suppressed. Inspect upgrade status.',flush=True)
        raise SystemExit(1)
