import json,unittest
from copy import deepcopy
from check_process import FIXTURES,GateFailure,inventory
class ProcessGateTests(unittest.TestCase):
    def setUp(self):self.rows=[json.loads(l)for l in(FIXTURES/'oracle.jsonl').read_bytes().splitlines()]
    def reject(self,rows):
        with self.assertRaises(GateFailure):inventory(b'\n'.join(json.dumps(r).encode()for r in rows))
    def test_missing_duplicate_or_unconsumed_category_cannot_pass(self):
        self.reject(self.rows[:-1]);rows=deepcopy(self.rows);rows[-1]=rows[0];self.reject(rows)
        rows=deepcopy(self.rows);next(r for r in rows if r['kind']=='spawn')['name']='unreviewed';self.reject(rows)
    def test_retry_side_effect_and_failure_payload_cannot_pass(self):
        for key in ('live_write_calls','automatic_retries'):
            rows=deepcopy(self.rows);next(r for r in rows if r['kind']=='spawn')[key]=1;self.reject(rows)
        rows=deepcopy(self.rows);next(r for r in rows if r.get('expected',{}).get('status')=='CRASHED')['expected']['payload_hex']='00';self.reject(rows)
