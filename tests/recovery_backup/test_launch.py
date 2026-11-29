import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'scripts/recovery_backup'))
import launch_backup


class LaunchSafety(unittest.TestCase):
    def exercise(self, escrow=True, space=30, failure=False, blockers=None):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory)
            config=base/'config.json'
            config.write_text(json.dumps({'key_escrow_verified_at':'verified' if escrow else None,
                                          'password_file':'fixture', 'activation_blockers': blockers or []}))
            (base/'readiness.json').write_text(json.dumps({'primary_schema_check':True,'postgres_checks':True}))
            with patch.multiple(launch_backup,BASE=base,REVIEW=base,CONFIG=config), \
                 patch.object(launch_backup.runner,'validate'), \
                 patch.object(launch_backup.runner,'private_file'), \
                 patch.object(launch_backup.shutil,'disk_usage') as usage, \
                 patch.object(launch_backup.runner,'run_backup') as backup:
                usage.return_value.free=space*1024**3
                if failure:
                    backup.side_effect=RuntimeError('PRIVATE SENTINEL MUST NOT APPEAR')
                else:
                    backup.return_value={'status':'verified_both'}
                code=launch_backup.run(datetime.datetime.now().astimezone())
                result=(base/'activation-status.json').read_text()
                self.assertNotIn('PRIVATE SENTINEL',result)
                return code, json.loads(result), backup.call_count

    def test_unresolved_destination_gate_blocks_backup(self):
        code,result,calls=self.exercise(blockers=['Old Mac access unverified'])
        self.assertEqual((code,result['status'],calls),(1,'failed',0))

    def test_unverified_key_blocks_export(self):
        code,result,calls=self.exercise(escrow=False)
        self.assertEqual((code,result['status'],calls),(1,'failed',0))

    def test_low_space_blocks_export(self):
        code,result,calls=self.exercise(space=24)
        self.assertEqual((code,result['status'],calls),(1,'failed',0))

    def test_failure_does_not_disclose_private_errors(self):
        code,result,calls=self.exercise(failure=True)
        self.assertEqual((code,result['status'],calls),(1,'failed',1))

    def test_verified_result_is_preserved(self):
        code,result,calls=self.exercise()
        self.assertEqual((code,result['status'],calls),(0,'verified_both',1))


class ScopeReadiness(unittest.TestCase):
    def test_removed_primary_export_does_not_require_its_old_failed_preflight(self):
        launch_backup.check_database_readiness(
            {'database_exports': [{'label': 'postgres'}]},
            {'postgres_checks': True, 'global_read_lock_allowed': False})

    def test_retained_primary_export_still_requires_verified_lock(self):
        for proof in ({'postgres_checks': True},
                      {'postgres_checks': True, 'global_read_lock_allowed': False}):
            with self.assertRaises(launch_backup.runner.BackupError):
                launch_backup.check_database_readiness(
                    {'database_exports': [{'label': 'primary-business-databases'}]}, proof)

    def test_postgres_preflight_still_required_after_scope_change(self):
        with self.assertRaises(launch_backup.runner.BackupError):
            launch_backup.check_database_readiness({'database_exports': [{'label': 'postgres'}]}, {})

    def test_files_and_sqlite_only_scope_needs_no_remote_database_preflight(self):
        launch_backup.check_database_readiness({'database_exports': []}, {})
