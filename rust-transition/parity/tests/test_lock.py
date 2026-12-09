from copy import deepcopy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import check_lock as c


def fixture():
    required=sorted({s for _,steps in c.GATES.values()for s in steps})
    def run(head,steps):
        value=dict(id=1,head_sha=head,path='.github/workflows/fixture.yml',run_attempt=1,status='completed',conclusion='success',
            jobs=[dict(id=i,name='Quality Gate ('+os_name+')',status='completed',conclusion='success',
                       steps=[dict(name=s,conclusion='success')for s in steps])for i,os_name in enumerate(('ubuntu-latest','windows-latest'),1)])
        if steps==c.PYTHON_QUALITY:value['jobs'][1]['steps'].append(dict(name=c.WHEEL,conclusion='success'))
        return value
    coverage=dict(status='PASS',counts=[22532,22759,3084,3146],llvm_warnings=0,sha256='a'*64,statement_percent=99.0,branch_percent=98.03,producer_inputs_match=True)
    release=dict(status='PASS',oracle_commit=c.ORACLE,counts=coverage['counts'],evidence=dict(coverage=coverage['sha256']))
    rust=run(c.EVIDENCE_COMMIT,required)
    rust['jobs'].append(dict(id=3,name='Qualified Rust coverage (Linux)',status='completed',conclusion='success',steps=[]))
    reports=[dict(slice=s,status='PASS',oracle_commit=c.ORACLE)if s!='R13-S04'else dict(release,slice=s)for s in sorted(c.REPORT_SLICES)]
    return dict(slice='R13-S06',verification_commit=c.EVIDENCE_COMMIT,source_commit=c.SOURCE,
        workflows=dict(rust=rust,python=run(c.EVIDENCE_COMMIT,c.PYTHON_QUALITY)),
        oracle_workflow=run(c.ORACLE,c.PYTHON_QUALITY),coverage=coverage,
        release=dict(linux=dict(release,slice='R13-S04'),windows=dict(release,slice='R13-S04')),
        gate_reports=dict(linux=reports,windows=deepcopy(reports)),
        job_logs=dict(linux=dict(job_id=1,sha256='a'*64),windows=dict(job_id=2,sha256='b'*64)))


class FreezeContract(unittest.TestCase):
    def test_sixteen_gates_separate_frozen_candidate_from_production(self):
        value=c.expected_lock(c.base_evidence(),fixture())
        self.assertEqual(len(value['gates']),16)
        self.assertEqual(set(value['gates']),{'GATE-R'+str(n).zfill(2)for n in range(1,17)})
        self.assertEqual(value['status'],'FROZEN');self.assertFalse(value['production_primary'])
        self.assertFalse(value['python_retirement']);self.assertEqual(value['platform_admission'],'R14_NOT_STARTED')
        self.assertEqual(value['rust']['commit'],c.SOURCE)
        self.assertEqual(value['python_oracle']['commit'],c.ORACLE)
        self.assertEqual(value['approved_difference_policy']['additional_r13_s06_differences'],[])

    def test_lock_rejects_identity_digest_gate_and_version_changes_even_with_pass_summaries(self):
        expected=c.expected_lock(c.base_evidence(),fixture())
        changes=[lambda v:v['rust'].update(commit='0'*40),lambda v:v['python_oracle'].update(commit='0'*40),
                 lambda v:v['rust'].update(tree='0'*40),lambda v:v.update(status='PASS'),
                 lambda v:v['versions'].update(implementation='0.2'),lambda v:v['coverage'].update(llvm_warnings=1),
                 lambda v:v['gates'].pop('GATE-R16'),lambda v:v.update(production_primary=True),
                 lambda v:v['bundles']['x86_64-unknown-linux-gnu'].update(binary_sha256='0'*64)]
        for change in changes:
            value=deepcopy(expected);change(value)
            with self.assertRaises(c.FreezeError):c.verify_document(value,expected)
        value=deepcopy(expected);value['qualification']['revalidation_workflows']['rust']['attempt']=True
        with self.assertRaises(c.FreezeError):c.verify_document(value,expected)

    def test_origin_lock_and_cargo_hash_cannot_be_replaced_by_summary_pass(self):
        for field in ('oracle_lock_sha256','cargo_lock_sha256'):
            base=deepcopy(c.base_evidence());base[field]='0'*64
            with self.assertRaises(c.FreezeError):c.expected_lock(base,fixture())

    def test_ci_missing_platform_duplicate_job_wrong_head_pending_and_skipped_steps_fail(self):
        record=fixture();c.validate_revalidation(record)
        mutations=[lambda r:r['workflows']['rust']['jobs'].pop(),
                   lambda r:r['workflows']['rust']['jobs'][1].update(id=1),
                   lambda r:r['workflows']['rust'].update(head_sha=c.SOURCE),
                   lambda r:r['workflows']['rust'].update(conclusion='failure'),
                   lambda r:r['workflows']['rust'].update(status='in_progress'),
                   lambda r:r['workflows']['rust'].update(run_attempt=True),
                   lambda r:r['oracle_workflow']['jobs'][0]['steps'].pop(),
                   lambda r:r['oracle_workflow']['jobs'][1]['steps'].pop(),
                   lambda r:r['workflows']['python']['jobs'][1]['steps'].pop(),
                   lambda r:r['workflows']['rust']['jobs'][0]['steps'].pop(),
                   lambda r:r['workflows']['rust']['jobs'][0]['steps'][0].update(conclusion='skipped')]
        for mutation in mutations:
            value=deepcopy(record);mutation(value)
            with self.assertRaises(c.FreezeError):c.validate_revalidation(value)

    def test_unrounded_coverage_thresholds_scope_and_warning_controls(self):
        for counts in ([22531,22759,3084,3146],[22532,22759,3083,3146],[1,1,1,1],[True,22759,3084,3146],[-1,22759,3084,3146]):
            value=fixture()['coverage'];value['counts']=counts
            with self.assertRaises(c.FreezeError):c.validate_coverage_summary(value)
        for warning in (1,True,-1):
            value=fixture()['coverage'];value['llvm_warnings']=warning
            with self.assertRaises(c.FreezeError):c.validate_coverage_summary(value)
        for field,value in (('statement_percent',100),('branch_percent',100),('producer_inputs_match',False)):
            bad=fixture()['coverage'];bad[field]=value
            with self.assertRaises(c.FreezeError):c.validate_coverage_summary(bad)

    def test_release_report_cannot_substitute_a_different_coverage_or_oracle(self):
        for field,bad in (('oracle_commit','0'*40),('counts',[1,1,1,1]),('status','FAIL')):
            value=deepcopy(fixture());value['release']['linux'][field]=bad
            with self.assertRaises(c.FreezeError):c.validate_revalidation(value)
        value=deepcopy(fixture());value['release']['windows']['evidence']['coverage']='0'*64
        with self.assertRaises(c.FreezeError):c.validate_revalidation(value)

    def test_json_empty_max_bounds_duplicate_and_nonfinite_rejection(self):
        with patch.object(c,'MAX_JSON',8):
            for raw in (b'',b'0'+b' '*8):
                with self.assertRaises(c.FreezeError):c.parse(raw)
            for n in (1,7,8):self.assertEqual(c.parse(b'0'+b' '*(n-1)),0)
        for raw in (b'{"x":1,"x":2}',b'NaN',b'Infinity',b'-Infinity'):
            with self.assertRaises(c.FreezeError):c.parse(raw)

    def test_metadata_boundary_does_not_admit_source_or_oracle_changes(self):
        for p in ('rust-transition/parity/check_lock.py','rust-transition/bundles/record.json','rust-transition/baseline/rust-parity-lock.json','.github/workflows/nsl-rust-parity.yml'):
            self.assertTrue(c.metadata(p))
        for p in ('rust/crates/nsl-core/src/lib.rs','rust-transition/baseline/python-oracle-lock.json','compatibility/v0_2_1/manifest.json','.github/workflows/nsl-rust-quality.yml'):
            self.assertFalse(c.metadata(p))

    def test_live_github_wrong_head_cannot_be_hidden_by_success(self):
        record=fixture()['workflows']['rust'];bad=deepcopy(record);bad['head_sha']='0'*40
        with patch.object(c,'github_bytes',return_value=json.dumps(bad).encode()):
            with self.assertRaises(c.FreezeError):c.verify_live_workflow(record)

    def test_bundle_zip_tampering_and_missing_members_stop_before_execution(self):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w')as z:z.writestr('unexpected',b'x')
        raw=stream.getvalue()
        with self.assertRaises(c.FreezeError):c.verify_bundle_zip(raw,dict(artifact_zip_sha256='0'*64))
        with self.assertRaises(c.FreezeError):c.verify_bundle_zip(raw,dict(artifact_zip_sha256=c.sha(raw)))

    def test_gate_reports_and_log_identity_cannot_be_detached_from_ci(self):
        for mutation in (lambda r:r['gate_reports']['linux'].pop(),
                         lambda r:r['gate_reports']['windows'][0].update(status='FAIL'),
                         lambda r:r['job_logs']['windows'].update(job_id=1)):
            value=fixture();mutation(value)
            with self.assertRaises(c.FreezeError):c.validate_revalidation(value)
        value=fixture();raw=b'ordinary log\n'+b'\n'.join(b'2026-12-10T00:00:00Z '+json.dumps(v).encode()for v in value['gate_reports']['linux'])
        value['job_logs']['linux']['sha256']=c.sha(raw);c.verify_log(raw,'linux',value)
        with self.assertRaises(c.FreezeError):c.verify_log(raw+b'changed','linux',value)
        value['gate_reports']['linux'].pop()
        with self.assertRaises(c.FreezeError):c.verify_log(raw,'linux',value)

    def test_unfinalized_or_changed_evidence_cannot_freeze(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'record.json';path.write_bytes(b'{}')
            for digest in (None,'0'*64):
                with patch.object(c,'source_equivalence'),patch.object(c,'base_evidence'),patch.object(c,'REVALIDATION_PATH',path),patch.object(c,'REVALIDATION_SHA',digest):
                    with self.assertRaises(c.FreezeError):c.verify()


if __name__=='__main__':unittest.main()
