"""A runner gate must not waive new failures or hide a live side effect."""
import json,unittest
from copy import deepcopy
from pathlib import PurePosixPath,PureWindowsPath
from check_runner import GOLDEN,MANIFEST,GateFailure,inventory,manifest_names
class RunnerGateTests(unittest.TestCase):
    def setUp(self):self.rows=[json.loads(l)for l in GOLDEN.read_bytes().splitlines()]
    def reject(self,rows):
        with self.assertRaises(GateFailure):inventory(b'\n'.join(json.dumps(r).encode()for r in rows))
    def test_case_identity_and_existing_input_exception_are_fixed(self):
        self.reject(self.rows[:-1]);rows=deepcopy(self.rows);rows[-1]=rows[0];self.reject(rows)
        rows=deepcopy(self.rows);rows[0]['rust_error']='Runtime';self.reject(rows)
        rows=deepcopy(self.rows);i=next(i for i,r in enumerate(rows)if r['rust_error']=='Runtime');rows[i]['approved_difference']='new-waiver';self.reject(rows)
    def test_write_call_or_unreviewed_block_cannot_pass(self):
        rows=deepcopy(self.rows);rows[0]['live_write_calls']=1;self.reject(rows)
        rows=deepcopy(self.rows);rows[-1]['name']='new-unreviewed-write-mode';self.reject(rows)
    def test_manifest_names_match_the_frozen_inventory_on_both_platforms(self):
        expected=set(json.loads(MANIFEST.read_bytes())['files'])
        for cls,base in ((PurePosixPath,'/repo'),(PureWindowsPath,'C:/repo')):
            root=cls(base)
            self.assertEqual(manifest_names((root/p for p in expected),root),expected)
            self.assertEqual(manifest_names([],root),set())
            path=next(iter(sorted(expected)))
            self.assertEqual(manifest_names([root/path],root),{path})
            with self.assertRaises(ValueError):manifest_names([root.parent/'outside'],root)
