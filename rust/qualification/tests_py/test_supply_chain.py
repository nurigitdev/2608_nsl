import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import supply_chain as s

class SupplyChainProtocol(unittest.TestCase):
    def test_version_boundaries_and_conjunctions(self):
        self.assertFalse(s.matches('1.54.0','>= 1.54.1'))
        self.assertTrue(s.matches('1.54.1','>= 1.54.1'))
        self.assertTrue(s.matches('1.54.2','>= 1.54.1'))
        self.assertTrue(s.matches('3.0.0','>= 2'))
        self.assertTrue(s.matches('0.20.2','^0.20.2'))
        self.assertTrue(s.matches('0.20.99','^0.20.2'))
        self.assertFalse(s.matches('0.21.0','^0.20.2'))
        self.assertFalse(s.matches('0.0.4','^0.0.3'))
        self.assertFalse(s.matches('1.6.0','>=1.5.1, <1.6.0'))
        self.assertTrue(s.matches('1.5.1','>=1.5.1, <1.6.0'))
    def test_unknown_range_syntax_is_never_safe_by_default(self):
        for requirement in ('','1.2.3','~1.2.3','*','>=1.0.0 || <2.0.0','<=2'):
            with self.assertRaises(s.ReviewFailure):s.matches('1.2.3',requirement)
        with self.assertRaises(s.ReviewFailure):s.version('1.2.3-beta')
    def test_actual_lock_inventory_remains_exactly_the_existing_fifty_five(self):
        a=s.lock_inventory(s.ROOT/'rust/Cargo.lock');b=s.lock_inventory(s.ROOT/'rust/qualification/Cargo.lock')
        self.assertEqual(len(a),55);self.assertEqual(a,b)
    def test_unreviewed_registry_and_missing_checksum_fail(self):
        with tempfile.TemporaryDirectory()as t:
            p=Path(t)/'Cargo.lock'
            for source,checksum in [('git+https://invalid.invalid/repo','0'*64),('registry+https://github.com/rust-lang/crates.io-index','bad')]:
                p.write_text('[[package]]\nname="fixture"\nversion="1.0.0"\nsource='+json.dumps(source)+'\nchecksum='+json.dumps(checksum)+'\n')
                with self.assertRaises(s.ReviewFailure):s.lock_inventory(p)
    def test_unpatched_advisory_and_wrong_snapshot_fail(self):
        with tempfile.TemporaryDirectory()as t:
            root=Path(t);p=root/'crates/fixture/RUSTSEC-2026-9999.md';p.parent.mkdir(parents=True)
            p.write_text('```toml\n[advisory]\nid="RUSTSEC-2026-9999"\npackage="fixture"\n[versions]\npatched=[">= 1.0.1"]\n```\n')
            with patch.object(s.subprocess,'check_output',return_value=s.ADVISORY_COMMIT+'\n'):
                with self.assertRaisesRegex(s.ReviewFailure,'affected'):s.advisory_review(root,{('fixture','1.0.0'):{}})
                self.assertTrue(s.advisory_review(root,{('fixture','1.0.1'):{}})[0]['not_affected'])
            with patch.object(s.subprocess,'check_output',return_value='wrong\n'):
                with self.assertRaisesRegex(s.ReviewFailure,'snapshot'):s.advisory_review(root,{})
    def test_unsafe_negative_control_cannot_be_waived_by_exit_zero_or_unrelated_failure(self):
        for negative in [subprocess.CompletedProcess([],0,b'',b''),subprocess.CompletedProcess([],1,b'',b'other error')]:
            results=[subprocess.CompletedProcess([],0,b'',b''),negative]
            with patch.object(s.subprocess,'run',side_effect=results):
                with self.assertRaises(s.ReviewFailure):s.unsafe_controls()

if __name__=='__main__':unittest.main()
