"""Do not silently expand the approved result-wire security difference."""
from copy import deepcopy
import json
import unittest
from check_wire import GOLDEN, GateFailure, inventory


class WireGateTests(unittest.TestCase):
    def setUp(self):
        self.rows = [json.loads(line) for line in GOLDEN.read_bytes().splitlines()]

    def rejected(self, rows):
        with self.assertRaises(GateFailure):
            inventory(b'\n'.join(json.dumps(r).encode() for r in rows))

    def test_new_missing_duplicate_or_rebaselined_exception_is_rejected(self):
        index = next(i for i,r in enumerate(self.rows) if r.get('rust_rejection_path'))
        for name in ('new-unreviewed-case', None):
            rows=deepcopy(self.rows)
            if name:
                rows[index]['name']=name
            else:
                del rows[index]
            self.rejected(rows)
        rows=deepcopy(self.rows);rows.append(rows[0]);self.rejected(rows)
        rows=deepcopy(self.rows);rows[index]['expected']['ok']=False;self.rejected(rows)

    def test_normal_case_cannot_be_waived_and_no_live_write_is_required(self):
        rows=deepcopy(self.rows);rows[0]['rust_rejection_path']='$';self.rejected(rows)
        rows=deepcopy(self.rows);rows[-1]['live_write_calls']=1;self.rejected(rows)
