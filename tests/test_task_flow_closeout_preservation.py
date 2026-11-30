"""A stale monitor must not reopen a verified filed/no-action record."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CloseoutPreservationTest(unittest.TestCase):
    def test_flat_completion_receipt_requires_a_result_and_explicit_marker(self):
        source = (ROOT / 'scripts/task_flow_mysql_recorder.php').read_text()
        definitions = source.split("\n$command = $argv[1] ?? '';", 1)[0]
        harness = r"""
$record = ['status'=>'completed', 'verification_readback'=>'Verified exact business record 982.'];
foreach ([
    'explicit' => $record + ['closeout_proof_marker'=>'H6529 / order 982'],
    'worker' => $record + ['proof_marker'=>'ORDER_982'],
    'stored' => $record + ['packet_json'=>['proof_marker'=>'ORDER_982']],
    'without_result' => ['status'=>'completed','proof_marker'=>'ORDER_982'],
    'pending' => $record + ['proof_marker'=>'pending-verification'],
    'structured' => $record + ['proof_marker'=>['id'=>982]],
    'inbound_id' => $record + ['message_id'=>'<inbound@example.test>'],
    'review' => ['status'=>'review_ready', 'proof_marker'=>'ORDER_982'] + $record,
] as $name=>$row) {
    $result[$name] = task_flow_closeout_has_proof_marker($row);
}
echo json_encode($result);
"""
        result = subprocess.run(['php'], input=definitions + "\n" + harness,
                                text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), {
            'explicit': True, 'worker': True, 'stored': True, 'without_result': False,
            'pending': False, 'structured': False, 'inbound_id': False, 'review': False,
        })

    def test_verified_closeouts_survive_weaker_monitor_events(self):
        source = (ROOT / 'scripts/task_flow_mysql_recorder.php').read_text()
        # Load the actual function definitions without invoking the CLI or a live DB.
        definitions = source.split("\n$command = $argv[1] ?? '';", 1)[0]
        harness = r'''
class FixtureStatement extends PDOStatement {
    public function __construct(private array $row) {}
    public function execute(?array $params = null): bool { return true; }
    public function fetch(int $mode = PDO::FETCH_DEFAULT, int $orientation = PDO::FETCH_ORI_NEXT, int $offset = 0): mixed { return $this->row; }
}
class FixturePDO extends PDO {
    public function __construct(private array $row) {}
    public function prepare(string $query, array $options = []): PDOStatement|false { return new FixtureStatement($this->row); }
}
$base = ['status'=>'no_action_closed','verification_readback'=>'Historical check verified; canonical recurring OPS task retained','completion_or_blocker_email'=>'','clarification_email'=>'','next_update'=>'','workspaceboard_session'=>''];
$incoming=['status'=>'blocked','verification_readback'=>'already-reported','completion_or_blocker_email'=>''];
$out=[];
foreach (['scheduled', 'waiting'] as $state) {
    $scheduled = ['status' => $state, 'due_or_trigger' => '2026-11-30 08:00:00',
                  'next_update' => 'Duplicate-check the next reporting period before submission.'];
    $out[$state] = task_flow_archive_reason($scheduled) === '' && task_flow_effective_status($scheduled) === $state;
}
$out['filed_monitor']=task_flow_should_preserve_existing_packet(new FixturePDO($base),'same-source',$incoming,'frank_previous_message_reconciled');
$closed=$base;$closed['status']='closed_with_proof';
$out['closed_monitor']=task_flow_should_preserve_existing_packet(new FixturePDO($closed),'same-source',$incoming,'avignon_previous_message_reconciled');
$ready=$base;$ready['status']='review_ready';
$route=$incoming;$route['status']='working';$route['verification_readback']='route-recreated';
$out['ready_result']=task_flow_should_preserve_existing_packet(new FixturePDO($ready),'same-source',$route,'avignon_direct_owner_monitor');
$emptyReady=$ready;$emptyReady['verification_readback']='';
$out['unverified_ready']=task_flow_should_preserve_existing_packet(new FixturePDO($emptyReady),'same-source',$route,'avignon_direct_owner_monitor');
$unverified=$base;$unverified['verification_readback']='';
$out['unverified']=task_flow_should_preserve_existing_packet(new FixturePDO($unverified),'same-source',$incoming,'frank_previous_message_reconciled');
$newProof=$incoming;$newProof['completion_or_blocker_email']='<new-evidence@example.test>';
$out['new_evidence']=task_flow_should_preserve_existing_packet(new FixturePDO($base),'same-source',$newProof,'owner_reopened');
$reopened=$incoming;$reopened['status']='reopened';
$out['explicit_reopen']=task_flow_should_preserve_existing_packet(new FixturePDO($base),'same-source',$reopened,'owner_reopened');
echo json_encode($out);
'''
        with tempfile.TemporaryDirectory(dir=ROOT / 'tmp') as tmp:
            path = Path(tmp) / 'preserve.php'
            path.write_text(definitions + '\n' + harness)
            result = subprocess.run(['php', str(path)], text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout), {
            'scheduled': True, 'waiting': True, 'filed_monitor': True, 'closed_monitor': True, 'unverified': False,
            'new_evidence': False, 'explicit_reopen': False, 'ready_result': True, 'unverified_ready': False,
        })


if __name__ == '__main__':
    unittest.main()
