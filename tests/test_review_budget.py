import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import task_flow_due_runner as r


class Budget(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name)
        self.state={"blocker_text":"missing","taskflow_key":"invoice"}
        self.role="decision_driver_session"
        self.board={"managed_sessions":[],"blocked_sessions":[{"session_id":"s1","work_state":self.state}],
                    self.role:{"session_id":"driver","terminal_available":True,"runtime_status":"live"}}
        self.start=1800000000

    def poll(self,delta=0,confirmed=True):
        with patch.object(r.time,'time',return_value=self.start+delta), patch.object(r.urllib.request,'urlopen') as api, patch.object(r,'post_json',return_value={"prompt_delivery":{"ok":confirmed}}) as post:
            api.return_value.__enter__.return_value.read.return_value=json.dumps(self.board)
            result=r.recover_skipped_work(self.root,[],{})
            return post.call_count,result[self.role]

    def test_no_expiry_or_heartbeat_repeat(self):
        self.assertEqual(self.poll()[0],1)
        self.state.update(heartbeat_at='later',proof_marker='H999')
        for t in [901,21601,86401,864000]:
            self.assertEqual(self.poll(t)[0],0)
        self.state['details']={'source_hash':'changed'}
        self.assertEqual(self.poll(865000)[0],1)

    def test_budget_and_date(self):
        self.assertEqual(self.poll()[0],1)
        self.state['next_check_at']=r.datetime.fromtimestamp(self.start+4000).astimezone().isoformat()
        self.assertEqual(self.poll(3999)[0],0)
        self.assertEqual(self.poll(4000)[0],1)
        self.state['owner_question']='new approval'
        self.assertEqual(self.poll(6000)[1]['budget_held'],1)
        self.assertEqual(self.poll(86401)[0],1)
        self.assertEqual(self.poll(86400*2)[0],0)

    def test_ambiguous_is_not_replayed(self):
        self.assertFalse(self.poll(0,False)[1]['verified_delivery'])
        self.assertEqual(self.poll(86401)[0],0)

    def test_upgrade(self):
        (self.root/'task-flow-recovery.json').write_text(json.dumps({'s1':dict(target='driver',marker='old',delivery='verified',until=self.start+50)}))
        self.assertEqual(self.poll()[0],0)
        self.assertEqual(self.poll(86400)[0],0)
