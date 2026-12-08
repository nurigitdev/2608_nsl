"""R13-S02 cannot waive missing data, changed comparison rules or WRITE retry."""
from copy import deepcopy
import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import check_runtime as g
class RuntimeGateTests(unittest.TestCase):
    def setUp(self):self.m=g.load_manifest(g.MANIFEST.read_bytes())
    def reject(self,m):
        with self.assertRaises(g.GateFailure):g.validate_manifest(m)
    def test_complete_snapshot_and_controlled_scenarios(self):
        summary=g.validate_manifest(self.m);self.assertEqual(summary['cases'],83);self.assertEqual(summary['automatic_write_retries'],0);self.assertEqual(len(g.STEPS),84)
        self.assertEqual(self.m['new_approved_differences'],['R13-S02-CHECKPOINT-BASE64-ENV'])
        self.assertEqual(self.m['approved_collection_rules'],g.COLLECTION_RULES)
    def test_only_the_approved_collector_and_unchanged_six_rows_are_registered(self):
        proof=g.path_label_evidence();self.assertEqual(proof['rows'],6);self.assertEqual(proof['runtime_semantic_changes'],0)
        step=next(s for s in g.STEPS if s.name=='write_write_goldens_oracle')
        self.assertEqual(step.generator,'collect_write_goldens_posix.py');self.assertEqual(step.args,('{oracle}',))
        self.assertEqual(proof['original_corpus_sha256'],'91d490ad7fb907ccacbfe1e9905a64da08fcff487f7309298d4964504277cb1a')
        with patch.object(g,'STEPS',tuple(s for s in g.STEPS if s!=step)+(g.Step(step.name,step.crate,'generate_write_intents.py',step.output,step.args),)):
            with self.assertRaises(g.GateFailure):g.path_label_evidence()
    def test_synthetic_zip_contract_preserves_vectors_and_exact_windows_evidence(self):
        proof=g.synthetic_zip_evidence();self.assertEqual(proof['creator_os'],3);self.assertEqual(proof['runtime_semantic_changes'],0)
        self.assertEqual(proof['trust_changed_rows'],6);self.assertEqual(proof['trust_changed_creator_bytes'],17)
        self.assertEqual(proof['outputs']['trust']['rows'],106);self.assertEqual(proof['outputs']['package']['rows'],160)
        for kind in ('trust','package'):
            self.assertEqual(proof['outputs'][kind]['source_guard'],'PASS')
            step=next(s for s in g.STEPS if s.name==kind+'_'+kind+'_oracle')
            with patch.object(g,'STEPS',tuple(s for s in g.STEPS if s!=step)+(g.Step(step.name,step.crate,'generate_'+kind+'.py',step.output,step.args),)):
                with self.assertRaises(g.GateFailure):g.synthetic_zip_evidence()
    def test_fixture_mismatch_diagnostics_are_bounded_and_do_not_disclose_payloads(self):
        step=SimpleNamespace(name='package_package_oracle')
        def row(code):return b'case\t'+json.dumps(dict(input='sensitive-synthetic-marker',expected=['error',code])).encode().hex().encode()+b'\n'
        a=row('NSP_UNSAFE_MEMBER_PATH');b=row('NSP_CONTENT_MISMATCH')
        d=g.mismatch_details(step,a*10,b*10)
        self.assertEqual(d['changed_rows'],10);self.assertEqual(len(d['first_differences']),8)
        self.assertEqual(d['first_differences'][0]['changed_fields'],['expected'])
        self.assertNotIn('sensitive-synthetic-marker',json.dumps(d))
        self.assertEqual(g.mismatch_details(SimpleNamespace(name='other'),a,b),{})
        self.assertEqual(g.mismatch_details(step,b'bad',b'broken')['first_differences'][0]['format'],'unparseable')
    def test_original_environment_versions_and_base64_behavior_are_required(self):
        for implementation,version,unicode in [('PyPy','3.12.10','15.0.0'),('CPython','3.12.3','15.0.0'),('CPython','3.12.11','15.0.0'),('CPython','3.12.16','16.0.0')]:
            with patch.object(g.platform,'python_implementation',return_value=implementation),patch.object(g.platform,'python_version',return_value=version),patch.object(g.unicodedata,'unidata_version',unicode):
                with self.assertRaises(g.GateFailure):g.oracle_environment()
        def original(s,**kw):
            self.assertEqual(kw,dict(strict_mode=True))
            if s=='TWFu==':raise g.binascii.Error('Excess padding not allowed')
            return b'f'
        for version in ('3.12.10','3.12.16'):
            with patch.object(g.platform,'python_version',return_value=version),patch.object(g.binascii,'a2b_base64',side_effect=original):
                self.assertEqual(g.oracle_environment()['version'],version)
            for behavior in ([b'Man'],[g.binascii.Error(),b'wrong']):
                with patch.object(g.platform,'python_version',return_value=version),patch.object(g.binascii,'a2b_base64',side_effect=behavior):
                    with self.assertRaises(g.GateFailure):g.oracle_environment()
    def test_checkpoint_environment_delta_is_exactly_one_result_column(self):
        evidence=g.load_manifest(g.ENVIRONMENT_EVIDENCE.read_bytes())
        before=(g.ROOT/evidence['historical']['path']).read_bytes();after=(g.ROOT/evidence['original_ci']['path']).read_bytes()
        g.validate_checkpoint_delta(before,after)
        for a,b in [(b'',after),(before,b''),(before,before),(after,after),(before,after.replace(b'alias',b'other',1)),(before,after+b'\nextra'),(before,after.rstrip(b'\n')),(before,after.replace(b'\n',b'\r\n'))]:
            with self.assertRaises(g.GateFailure):g.validate_checkpoint_delta(a,b)
        rows=after.splitlines();index=next(i for i,(a,b)in enumerate(zip(before.splitlines(),rows))if a!=b)
        for field in range(5):
            changed=rows[:];columns=changed[index].split(b'\t');columns[field]+=b'00';changed[index]=b'\t'.join(columns)
            with self.assertRaises((g.GateFailure,ValueError)):g.validate_checkpoint_delta(before,b'\n'.join(changed)+b'\n')
    def test_required_collections_empty_single_missing_extra_duplicate(self):
        for key in ('families','steps'):
            v=self.m[key]
            for replacement in ([],v[:1],v[:-1],v+[v[0]],v+['unreviewed']):
                m=deepcopy(self.m);m[key]=replacement;self.reject(m)
        name=next(iter(self.m['files']))
        for files in ({},{name:self.m['files'][name]},{k:v for k,v in self.m['files'].items()if k!=name},{**self.m['files'],'../escape':'0'*64}):
            m=deepcopy(self.m);m['files']=files;self.reject(m)
    def test_hash_boundaries_and_immutable_oracle_and_exception_rules(self):
        name=next(iter(self.m['files']))
        for h in ('','0','0'*63,'0'*64,'0'*65,'F'*64,None):
            m=deepcopy(self.m);m['files'][name]=h;self.reject(m)
        for key,value in [('slice','R13-S03'),('oracle_commit','f'*40),('existing_rules',{}),('new_approved_differences',['waive']),('approved_collection_rules',{}),('corpora',{}),('controlled_write',{})]:
            m=deepcopy(self.m);m[key]=value;self.reject(m)
    def test_controlled_write_missing_duplicate_changed_mode_and_retry(self):
        step=next(s for s in g.STEPS if s.output=='controlled-write-gate-oracle.tsv');raw=step.path().read_bytes();ls=raw.splitlines()
        for data in (b'',b'\n'.join(ls[:-1]),b'\n'.join(ls+[ls[-1]]),b'\n'.join(ls[:2]+[ls[1]]+ls[3:])):
            with self.assertRaises(g.GateFailure):g.controlled_inventory(data)
        for key,value in [('automatic_retry_allowed',True),('automatic_retry_allowed',None),('mode','unreviewed')]:
            changed=ls[:];name,encoded=changed[1].split(b'\t');v=json.loads(bytes.fromhex(encoded.decode()))
            if key=='mode':v['config'][key]=value
            else:v[key]=value
            changed[1]=name+b'\t'+json.dumps(v).encode().hex().encode()
            with self.assertRaises(g.GateFailure):g.controlled_inventory(b'\n'.join(changed))
    def test_generation_uses_two_archives_utf8_and_exact_unchanged_bytes(self):
        with tempfile.TemporaryDirectory()as t:
            golden=Path(t)/'golden';golden.write_bytes(b'exact\n');step=SimpleNamespace(name='test',path=lambda:golden)
            with patch.object(g,'STEPS',(step,)),patch.object(g,'export')as export,patch.object(g.subprocess,'check_output',return_value=b'exact\n')as run:
                observed=g.generations(Path(t));self.assertEqual(run.call_count,2);self.assertEqual(export.call_count,2);self.assertNotEqual(export.call_args_list[0].args[1],export.call_args_list[1].args[1]);self.assertEqual(run.call_args.args[0][1:5],['-I','-B','-X','utf8']);self.assertEqual(observed['test']['sha256'],g.digest(b'exact\n'))
            for raw in (b'',b'exact',b'exact\r\n',b'different'):
                with patch.object(g,'STEPS',(step,)),patch.object(g,'export'),patch.object(g.subprocess,'check_output',return_value=raw):
                    with self.assertRaises(g.GateFailure):g.generations(Path(t))
                self.assertEqual(golden.read_bytes(),b'exact\n')
    def test_native_failures_propagate_including_optional_bridge_feature(self):
        with patch.object(g.subprocess,'run',side_effect=g.subprocess.CalledProcessError(101,['cargo']))as run:
            with self.assertRaises(g.subprocess.CalledProcessError):g.rust_tests()
            self.assertEqual(run.call_args.args[0],['cargo','test','--locked',*[part for c in g.CRATES for part in ('-p','nsl-'+c)],'--all-targets','--all-features']);self.assertTrue(run.call_args.kwargs['check'])
    def reports(self):
        lock=g.digest((g.ROOT/'rust/Cargo.lock').read_bytes());result={}
        for name,(file,slice_id)in g.PREREQUISITES.items():
            v=dict(slice=slice_id,status='PASS',oracle_commit=g.PIN,cargo_lock_sha256=lock)
            if name in g.CORPUS_REPORTS:
                path,count=g.CORPUS_REPORTS[name];v.update(case_count=count,corpus_sha256=g.digest((g.ROOT/path).read_bytes()))
            if name=='compiler':v.update(manifest_sha256=g.digest((g.ROOT/'rust/crates/nsl-compiler/full-corpus-baseline.json').read_bytes()),unapproved_differences=0,regenerated_outputs=29)
            if name=='audit_replay':v.update(live_write_provider_calls=0,criteria={k:'PASS'for k in g.AUDIT_CRITERIA})
            if name=='bridge':v.update(r12_exit='PASS',controlled_write_mock_calls=1,live_write_calls=0,automatic_write_retries=0,oracle_result_byte_matches=7,corpus_sha256=g.digest((g.ROOT/'rust/crates/nsl-cli/tests/fixtures/bridge/oracle.json').read_bytes()))
            result[name]=v
        return result
    def write_reports(self,path,reports):
        for name,data in reports.items():(path/g.PREREQUISITES[name][0]).write_text(json.dumps(data))
    def test_prerequisites_missing_failed_wrong_oracle_lock_and_inventory(self):
        with tempfile.TemporaryDirectory()as t:
            p=Path(t);valid=self.reports();self.write_reports(p,valid);self.assertEqual(len(g.prerequisite_reports(p)),7)
            for name in valid:
                for key,value in [('status','FAIL'),('slice','other'),('oracle_commit','f'*40),('cargo_lock_sha256','0'*64),('case_count',0)]:
                    if key=='case_count'and name not in g.CORPUS_REPORTS:continue
                    data=deepcopy(valid);data[name][key]=value;self.write_reports(p,data)
                    with self.assertRaises(g.GateFailure):g.prerequisite_reports(p)
            self.write_reports(p,valid);(p/g.PREREQUISITES['bridge'][0]).unlink()
            with self.assertRaises(OSError):g.prerequisite_reports(p)
            self.write_reports(p,valid);(p/g.PREREQUISITES['bridge'][0]).write_text('[]')
            with self.assertRaises(g.GateFailure):g.prerequisite_reports(p)
    def test_prerequisites_cannot_hide_live_write_retry_or_missing_comparisons(self):
        with tempfile.TemporaryDirectory()as t:
            p=Path(t);valid=self.reports()
            for name,key,value in [('bridge','automatic_write_retries',1),('bridge','automatic_write_retries',False),('bridge','live_write_calls',1),('bridge','controlled_write_mock_calls',0),('bridge','controlled_write_mock_calls',True),('bridge','oracle_result_byte_matches',6),('bridge','r12_exit','FAIL'),('audit_replay','criteria',{}),('audit_replay','criteria',list(g.AUDIT_CRITERIA)),('audit_replay','live_write_provider_calls',1),('compiler','unapproved_differences',1),('compiler','regenerated_outputs',28)]:
                data=deepcopy(valid);data[name][key]=value;self.write_reports(p,data)
                with self.assertRaises(g.GateFailure):g.prerequisite_reports(p)
