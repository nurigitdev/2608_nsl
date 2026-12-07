import json,unittest
from copy import deepcopy
from check_worker import FIXTURES,GateFailure,inventory
class WorkerGateTests(unittest.TestCase):
    def setUp(self):self.rows=[json.loads(l)for l in(FIXTURES/'oracle.jsonl').read_bytes().splitlines()]
    def reject(self,rows):
        with self.assertRaises(GateFailure):inventory(b'\n'.join(json.dumps(r).encode()for r in rows))
    def test_missing_duplicate_or_new_binding_waiver_cannot_pass(self):
        self.reject(self.rows[:-1]);rows=deepcopy(self.rows);rows[-1]=rows[0];self.reject(rows)
        rows=deepcopy(self.rows);r=next(r for r in rows if r['kind']=='worker'and r['mode']=='normal');r['rust_path']='$.other';self.reject(rows)
        rows=deepcopy(self.rows);next(r for r in rows if r['kind']=='worker'and r['mode']=='wrong-id')['approved_difference']=None;self.reject(rows)
    def test_live_write_or_suppressed_sink_fault_cannot_pass(self):
        rows=deepcopy(self.rows);next(r for r in rows if r['kind']=='worker')['live_write_calls']=1;self.reject(rows)
        rows=deepcopy(self.rows);next(r for r in rows if r['kind']=='sink'and r['name']=='normal-terminal')['approved_difference']='R12-S04-BINDING';self.reject(rows)
