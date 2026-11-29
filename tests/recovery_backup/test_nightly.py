import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts/recovery_backup'))
import nightly_schedule as schedule
import idle_upgrade


DEFAULT={'version':1,'enabled':True,'timezone':'America/Chicago','hour':23,'minute':0,'retention_enabled':False}


def stamp(value):
    return dt.datetime.fromisoformat(value).timestamp()


class NightlyData(unittest.TestCase):
    def test_schedule_is_data_only_and_exact_typed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'schedule.json'
            # macOS /var is itself a symlink; use the real temporary root.
            path=path.resolve()
            path.write_text(json.dumps(DEFAULT));path.chmod(0o600)
            self.assertEqual(schedule.load(path,os.getuid()),DEFAULT)
            for changed in [dict(DEFAULT,command='arbitrary'),dict(DEFAULT,hour=True),
                            dict(DEFAULT,retention_enabled=True),dict(DEFAULT,timezone='UTC')]:
                path.write_text(json.dumps(changed))
                with self.assertRaises(ValueError):schedule.load(path,os.getuid())

    def test_symlink_and_unsafe_permissions_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve();path=base/'schedule.json';path.write_text(json.dumps(DEFAULT));path.chmod(0o644)
            with self.assertRaises(ValueError):schedule.load(path,os.getuid())
            path.chmod(0o600);link=base/'link';link.symlink_to(path)
            with self.assertRaises(OSError):schedule.load(link,os.getuid())
            directory=base/'directory';directory.mkdir();(directory/'schedule.json').write_text(json.dumps(DEFAULT))
            alias=base/'alias';alias.symlink_to(directory)
            with self.assertRaises(OSError):schedule.load(alias/'schedule.json',os.getuid())

    def test_named_pipe_rejected_without_waiting_for_writer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp).resolve()/'schedule.json'
            os.mkfifo(path,0o600)
            with self.assertRaises(ValueError):schedule.load(path,os.getuid())

    def test_current_date_claim_and_after_midnight_identity(self):
        start=stamp('2026-10-29T14:00:00-05:00')
        self.assertIsNone(schedule.due(DEFAULT,{},stamp('2026-10-29T22:59:00-05:00'),start))
        self.assertEqual(schedule.due(DEFAULT,{},stamp('2026-10-29T23:00:00-05:00'),start),'2026-10-29')
        self.assertEqual(schedule.due(DEFAULT,{},stamp('2026-10-30T02:30:00-05:00'),start),'2026-10-29')

    def test_restart_or_config_edit_never_repeats_completed_date(self):
        now=stamp('2026-10-30T02:30:00-05:00')
        state=json.loads(json.dumps({'nightly':{'2026-10-29':{'complete':True,'attempts':1}}}))
        self.assertIsNone(schedule.due(DEFAULT,state,now,0))
        self.assertIsNone(schedule.due(dict(DEFAULT,hour=22),state,now,0))

    def test_retry_budget_and_backoff_survive_restart(self):
        now=stamp('2026-10-29T23:30:00-05:00')
        state={'nightly':{'2026-10-29':{'attempts':1,'next_attempt_at':now+1}}}
        self.assertIsNone(schedule.due(DEFAULT,state,now,0))
        self.assertEqual(schedule.due(DEFAULT,state,now+2,0),'2026-10-29')
        state['nightly']['2026-10-29']['attempts']=3
        self.assertIsNone(schedule.due(DEFAULT,state,now+2,0))

    def test_only_latest_missed_date_catches_up(self):
        self.assertEqual(schedule.due(DEFAULT,{},stamp('2026-11-10T08:00:00-06:00'),0),'2026-11-09')

    def test_dst_daily_slots_and_first_valid_spring_time(self):
        spring=dict(DEFAULT,hour=2,minute=30)
        value=schedule.occurrence(spring,dt.date(2027,3,14))
        self.assertEqual(value.isoformat(),'2027-03-14T03:00:00-05:00')
        fall=dict(DEFAULT,hour=1,minute=30)
        first=schedule.occurrence(fall,dt.date(2026,11,1))
        self.assertEqual(first.isoformat(),'2026-11-01T01:30:00-05:00')
        for now in ['2026-11-01T01:45:00-05:00','2026-11-01T01:45:00-06:00']:
            self.assertEqual(schedule.slot(fall,stamp(now))[0],'2026-11-01')
        self.assertEqual(schedule.next_at(spring,stamp('2027-03-14T01:00:00-06:00')),
                         '2027-03-14T03:00:00-05:00')

    def test_disabled_schedule_and_retention_off(self):
        self.assertIsNone(schedule.due(dict(DEFAULT,enabled=False),{},stamp('2026-10-29T23:30:00-05:00'),0))


class DeferredUpgrade(unittest.TestCase):
    def test_active_or_nonterminal_run_is_never_idle(self):
        self.assertFalse(idle_upgrade.idle({'attempts':1,'next_attempt_at':1000},{'status':'running'},100))
        self.assertFalse(idle_upgrade.idle({'attempts':1,'next_attempt_at':150},{'status':'failed'},100))
        self.assertTrue(idle_upgrade.idle({'complete':True},{'status':'verified_both'},100))
        self.assertTrue(idle_upgrade.idle({'attempts':3},{'status':'failed'},100))

    def test_each_active_lock_prevents_bootout(self):
        for active_name in ['activation.lock','run.lock']:
            with self.subTest(active_name=active_name), tempfile.TemporaryDirectory() as tmp:
                base=Path(tmp).resolve();old=base/'old';old.mkdir();stage=base/'stage';stage.mkdir()
                bundle=base/'bundle';bundle.mkdir();new=base/'new'
                (bundle/'upgrade-plan.json').write_text(json.dumps({'old_home':str(old)}))
                locked=(old/'activation.lock') if active_name=='activation.lock' else (stage/'run.lock')
                with locked.open('a') as held:
                    fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    with patch.object(idle_upgrade,'__file__',str(bundle/'idle_upgrade.py')), \
                         patch.object(idle_upgrade.os,'geteuid',return_value=0), \
                         patch.object(idle_upgrade.installer,'ROOT_BASE',base), \
                         patch.object(idle_upgrade.installer,'LEGACY_HOME',old), \
                         patch.object(idle_upgrade.installer,'HOME_DIR',new), \
                         patch.object(idle_upgrade.installer,'protected_json',return_value={'staging_root':str(stage)}), \
                         patch.object(idle_upgrade,'publish'), \
                         patch.object(idle_upgrade.time,'sleep',side_effect=RuntimeError('stop test')), \
                         patch.object(idle_upgrade.subprocess,'run') as launchctl:
                        with self.assertRaisesRegex(RuntimeError,'stop test'):idle_upgrade.main()
                        launchctl.assert_not_called()

    def test_stop_holds_both_locks_and_bootstrap_releases_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve();old=base/'old';old.mkdir();stage=base/'stage';stage.mkdir()
            bundle=base/'bundle';bundle.mkdir();new=base/'new'
            (bundle/'upgrade-plan.json').write_text(json.dumps({'old_home':str(old)}))
            order=[]
            def read(path):
                return {'config.json':{'staging_root':str(stage)},'supervisor.json':{'complete':True},
                        'activation-status.json':{'status':'verified_both'}}[path.name]
            def command(argv,**kwargs):
                order.append(argv[1])
                if argv[1] in {'bootout','bootstrap'}:
                    expected=argv[1]=='bootstrap'
                    for path in [old/'activation.lock',stage/'run.lock']:
                        with idle_upgrade.exclusive(path) as acquired:self.assertEqual(acquired,expected)
                return SimpleNamespace(returncode=0,stdout=b'')
            with patch.object(idle_upgrade,'__file__',str(bundle/'idle_upgrade.py')), \
                 patch.object(idle_upgrade.os,'geteuid',return_value=0), \
                 patch.object(idle_upgrade.installer,'ROOT_BASE',base), \
                 patch.object(idle_upgrade.installer,'LEGACY_HOME',old), \
                 patch.object(idle_upgrade.installer,'HOME_DIR',new), \
                 patch.object(idle_upgrade.installer,'protected_json',side_effect=read), \
                 patch.object(idle_upgrade,'publish'), \
                 patch.object(idle_upgrade,'migrate',side_effect=lambda *args:order.append('migrate')), \
                 patch.object(idle_upgrade.subprocess,'run',side_effect=command):
                idle_upgrade.main()
            self.assertEqual(order,['print','bootout','migrate','enable','bootstrap'])

    def test_restarted_updater_does_not_stop_already_migrated_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp).resolve();old=base/'old';old.mkdir();bundle=base/'bundle';bundle.mkdir()
            new=base/'new';new.mkdir();(new/'runtime-version.json').write_text('{"version":2}')
            (bundle/'upgrade-plan.json').write_text(json.dumps({'old_home':str(old)}))
            with patch.object(idle_upgrade,'__file__',str(bundle/'idle_upgrade.py')), \
                 patch.object(idle_upgrade.os,'geteuid',return_value=0), \
                 patch.object(idle_upgrade.installer,'ROOT_BASE',base), \
                 patch.object(idle_upgrade.installer,'LEGACY_HOME',old), \
                 patch.object(idle_upgrade.installer,'HOME_DIR',new), \
                 patch.object(idle_upgrade.installer,'protected_json',return_value={'staging_root':str(base/'stage')}), \
                 patch.object(idle_upgrade,'publish'),patch.object(idle_upgrade,'migrate') as migration, \
                 patch.object(idle_upgrade.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=str(new).encode())) as command:
                idle_upgrade.main()
                migration.assert_not_called()
                self.assertEqual(command.call_count,1)
                self.assertEqual(command.call_args.args[0][1],'print')
