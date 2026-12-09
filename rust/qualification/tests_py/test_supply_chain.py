import json
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import supply_chain as s

ADVISORY=b'```toml\n[advisory]\nid="RUSTSEC-2026-9999"\npackage="fixture"\n[versions]\npatched=[">= 1.0.1"]\n```\n'
RELATIVE='crates/fixture/RUSTSEC-2026-9999.md'

def git(root,*args):
    return subprocess.check_output(['git','-C',str(root),*args])

@contextmanager
def repository(raw=ADVISORY,extra=None):
    with tempfile.TemporaryDirectory(prefix='nsl-advisory-test-')as t:
        root=Path(t)
        git(root,'init','-q')
        git(root,'config','core.autocrlf','false')
        p=root/RELATIVE;p.parent.mkdir(parents=True);p.write_bytes(raw)
        for relative,content in (extra or {}).items():
            p=root/relative;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(content)
        git(root,'add','--all')
        git(root,'-c','user.name=NSL fixture','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-qm','advisory fixture')
        head=git(root,'rev-parse','HEAD').decode().strip()
        with patch.object(s,'ADVISORY_COMMIT',head):yield root,head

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
        with repository()as(root,head):
            with self.assertRaisesRegex(s.ReviewFailure,'affected'):s.advisory_review(root,{('fixture','1.0.0'):{}})
            self.assertTrue(s.advisory_review(root,{('fixture','1.0.1'):{}})[0]['not_affected'])
            with patch.object(s,'ADVISORY_COMMIT','0'*40):
                with self.assertRaisesRegex(s.ReviewFailure,'snapshot'):s.advisory_review(root,{})
            git(root,'-c','user.name=NSL fixture','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false','commit','-qm','changed HEAD','--allow-empty')
            with self.assertRaisesRegex(s.ReviewFailure,'snapshot'):s.advisory_review(root,{('fixture','1.0.1'):{}})
    def test_lf_and_crlf_checkouts_have_identical_pinned_records_and_hashes(self):
        with repository()as(root,_):
            expected=s.advisory_review(root,{('fixture','1.0.1'):{}})
            self.assertEqual(expected[0]['sha256'],s.digest(ADVISORY))
            self.assertEqual((root/RELATIVE).read_bytes(),ADVISORY)
            git(root,'config','core.autocrlf','true')
            (root/RELATIVE).unlink()
            git(root,'checkout-index','--force','--all')
            self.assertEqual((root/RELATIVE).read_bytes(),ADVISORY.replace(b'\n',b'\r\n'))
            self.assertEqual(s.advisory_review(root,{('fixture','1.0.1'):{}}),expected)
    def test_dirty_staged_missing_and_untracked_files_cannot_change_pinned_review(self):
        with repository()as(root,_):
            expected=s.advisory_review(root,{('fixture','1.0.1'):{}})
            (root/RELATIVE).write_bytes(b'invalid checkout bytes')
            (root/'crates/fixture/RUSTSEC-2026-9998.md').write_bytes(b'untracked')
            self.assertEqual(s.advisory_review(root,{('fixture','1.0.1'):{}}),expected)
            git(root,'add','--all')
            self.assertEqual(s.advisory_review(root,{('fixture','1.0.1'):{}}),expected)
            (root/RELATIVE).unlink()
            self.assertEqual(s.advisory_review(root,{('fixture','1.0.1'):{}}),expected)
    def test_malformed_committed_envelopes_and_identities_still_fail(self):
        for raw,message in ((ADVISORY.replace(b'\n',b'\r\n'),'envelope'),
                            (ADVISORY.replace(b'```toml\n',b'bad\n',1),'envelope'),
                            (ADVISORY.replace(b'package="fixture"',b'package="other"'),'identity'),
                            (ADVISORY.replace(b'id="RUSTSEC-2026-9999"',b'id="RUSTSEC-2026-9998"'),'identity')):
            with self.subTest(raw=raw),repository(raw)as(root,_):
                with self.assertRaisesRegex(s.ReviewFailure,message):s.advisory_review(root,{('fixture','1.0.1'):{}})
    def test_pinned_listing_ignores_nested_or_unrelated_files_and_handles_empty_packages(self):
        extra={'crates/fixture/nested/RUSTSEC-2026-9998.md':b'invalid',
               'crates/fixture/README.md':b'invalid','crates/other/RUSTSEC-2026-9998.md':b'invalid'}
        with repository(extra=extra)as(root,_):
            self.assertEqual(s.advisory_review(root,{}),[])
            self.assertEqual(s.advisory_review(root,{('absent','1.0.1'):{}}),[])
            self.assertEqual(len(s.advisory_review(root,{('fixture','1.0.1'):{}})),1)
    def test_git_listing_and_blob_failures_never_fall_back_to_checkout(self):
        with repository()as(root,head):
            for outputs in ([head+'\n',subprocess.CalledProcessError(1,['git','ls-tree'])],
                            [head+'\n',RELATIVE.encode()+b'\0',subprocess.CalledProcessError(1,['git','cat-file'])]):
                with self.subTest(outputs=len(outputs)),patch.object(s.subprocess,'check_output',side_effect=outputs):
                    with self.assertRaises(subprocess.CalledProcessError):s.advisory_review(root,{('fixture','1.0.1'):{}})
    def test_unsafe_negative_control_cannot_be_waived_by_exit_zero_or_unrelated_failure(self):
        for negative in [subprocess.CompletedProcess([],0,b'',b''),subprocess.CompletedProcess([],1,b'',b'other error')]:
            results=[subprocess.CompletedProcess([],0,b'',b''),negative]
            with patch.object(s.subprocess,'run',side_effect=results):
                with self.assertRaises(s.ReviewFailure):s.unsafe_controls()

if __name__=='__main__':unittest.main()
