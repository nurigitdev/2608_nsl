"""R13-S01 gate cannot accept missing evidence, new waivers or changed bytes."""
from copy import deepcopy
import json,os,sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import check_compiler as g

class CompilerGateTests(unittest.TestCase):
    def setUp(self):self.m=g.load_manifest(g.MANIFEST.read_bytes())
    def reject(self,m):
        with self.assertRaises(g.GateFailure):g.validate_manifest(m)
    def test_complete_baseline_and_full_case_inventory(self):
        summary=g.validate_manifest(self.m)
        self.assertEqual(summary['case_count'],797)
        self.assertEqual(summary['outcomes'],{'abort':2,'error':651,'ok':144})
        self.assertEqual(len(g.STEPS),29)
    def test_family_and_generator_collection_boundaries(self):
        for key in ('families','steps'):
            values=self.m[key]
            for replacement in ([],values[:1],values[:-1],values+[values[0]],values+['UNREVIEWED']):
                m=deepcopy(self.m);m[key]=replacement;self.reject(m)
    def test_input_collection_missing_extra_paths_and_fingerprints(self):
        items=self.m['files'];name=next(iter(items))
        for files in ({},{name:items[name]},{k:v for k,v in items.items()if k!=name},{**items,'../escape':'0'*64}):
            m=deepcopy(self.m);m['files']=files;self.reject(m)
        for invalid in ('','a','0'*63,'0'*64,'0'*65,'Z'*64,0,None):
            m=deepcopy(self.m);m['files'][name]=invalid;self.reject(m)
    def test_oracle_new_delta_and_existing_boundary_rules_are_fixed(self):
        for key,value in [('oracle_commit','f'*40),('new_approved_differences',['waive-new-failure']),('existing_boundaries',{}),('compiler_inventory',{}),('slice','R13-S02')]:
            m=deepcopy(self.m);m[key]=value;self.reject(m)
        for field in ('case_count','outcomes','groups','typed_aborts','repeat_compilations'):
            m=deepcopy(self.m);m['compiler_inventory'][field]=None;self.reject(m)
    def test_manifest_shape_duplicates_and_size_are_rejected(self):
        for value in ({},[],None,{'slice':'R13-S01'}):self.reject(value)
        with self.assertRaises(g.GateFailure):g.load_manifest(b'{"x":1,"x":2}')
        with self.assertRaises(g.GateFailure):g.load_manifest(b' '*(1_048_576+1))
        for size in (0,1):
            with self.assertRaises(ValueError):g.load_manifest(b'{'*size)
        for size in (1_048_575,1_048_576):
            raw=b'{"x":1}'+b' '*(size-7)
            self.assertEqual(g.load_manifest(raw),{'x':1})
    def test_full_corpus_missing_duplicate_unknown_and_abort_changes(self):
        step=next(s for s in g.STEPS if s.name=='full_compiler')
        raw=step.path().read_bytes();lines=raw.splitlines()
        candidates=[b'',b'\n'.join(lines[:-1]),b'\n'.join(lines+[lines[-2],lines[-1]]),raw.replace(b'abort\tnumeric',b'abort\tcodec',1)]
        start=next(i for i,l in enumerate(lines)if l.startswith(b'case\t'))
        duplicate=lines[:];duplicate[start+2]=duplicate[start];candidates.append(b'\n'.join(duplicate))
        candidates.append(raw.replace(b'case\tlowering:',b'case\tUNREVIEWED:',1))
        for data in candidates:
            with self.assertRaises(g.GateFailure):g.full_inventory(data)
    def test_two_fresh_archives_compare_exact_bytes_without_rewriting(self):
        with tempfile.TemporaryDirectory()as t:
            expected=Path(t)/'golden';expected.write_bytes(b'exact\n')
            step=SimpleNamespace(name='stub',formatted=False,path=lambda:expected)
            with patch.object(g,'STEPS',(step,)),patch.object(g,'export')as export,patch.object(g.subprocess,'check_output',return_value=b'exact\n')as run:
                observed=g.generations(Path(t));self.assertEqual(export.call_count,2);self.assertEqual(run.call_count,2)
                self.assertNotEqual(export.call_args_list[0].args[1],export.call_args_list[1].args[1]);self.assertEqual(observed['stub']['sha256'],g.digest(b'exact\n'))
                self.assertEqual(run.call_args_list[0].args[0][1:5],['-I','-B','-X','utf8'])
            for mismatch in (b'',b'exact',b'exact\r\n',b'different\n'):
                with patch.object(g,'STEPS',(step,)),patch.object(g,'export'),patch.object(g.subprocess,'check_output',return_value=mismatch):
                    with self.assertRaises(g.GateFailure):g.generations(Path(t))
                self.assertEqual(expected.read_bytes(),b'exact\n')
    def test_formatted_model_outputs_use_only_pinned_rustfmt(self):
        with tempfile.TemporaryDirectory()as t:
            expected=Path(t)/'golden';expected.write_bytes(b'formatted\n');step=SimpleNamespace(name='stub',formatted=True,path=lambda:expected)
            with patch.object(g,'STEPS',(step,)),patch.object(g,'export'),patch.object(g.subprocess,'check_output',side_effect=[b'raw',b'formatted\n']*2)as run:
                g.generations(Path(t));self.assertEqual(run.call_args_list[1].args[0],['rustfmt','+1.99.1','--edition','2024','--emit','stdout']);self.assertEqual(run.call_args_list[1].kwargs['input'],b'raw')
    def test_native_failure_propagates_with_all_component_crates_and_locked_inputs(self):
        failure=g.subprocess.CalledProcessError(101,['cargo','test'])
        with patch.object(g.subprocess,'run',side_effect=failure)as run:
            with self.assertRaises(g.subprocess.CalledProcessError):g.rust_tests()
            command=run.call_args.args[0]
            self.assertEqual(command,['cargo','test','--locked',*[part for c in g.CRATES for part in ('-p','nsl-'+c)],'--all-targets'])
            self.assertTrue(run.call_args.kwargs['check'])
    def test_generator_default_file_encoding_is_utf8_in_non_utf8_host_locale(self):
        with tempfile.TemporaryDirectory()as t:
            source=Path(t)/'source.ns';raw='UTF-8 예산 🌏\n'.encode('utf-8');source.write_bytes(raw)
            env=dict(os.environ,LC_ALL='C',LC_CTYPE='C',PYTHONUTF8='0')
            code='import sys;from pathlib import Path;assert sys.flags.utf8_mode==1;sys.stdout.buffer.write(Path(sys.argv[1]).read_text().encode("utf-8"))'
            actual=g.subprocess.check_output([sys.executable,*g.GENERATOR_PYTHON_FLAGS,'-c',code,str(source)],env=env)
            self.assertEqual(actual,raw)
