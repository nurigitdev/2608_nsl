"""R13-S03 must execute exact assertions and cannot waive missing security data."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import check_security as g


class SecurityGateTests(unittest.TestCase):
    def setUp(self):
        self.r = g.registry()
        self.m = g.read_json(g.MANIFEST)

    def test_reviewed_inventory_and_source_snapshot_cover_all_twelve_families(self):
        g.validate_manifest(self.m, self.r)
        self.assertEqual(tuple(self.r['families']), g.FAMILIES)
        self.assertEqual(sum(map(len, g.selection(self.r).values())), 111)
        self.assertEqual(len(g.selection(self.r)), 58)
        self.assertEqual(len(g.oracle_steps(self.r)), 47)
        self.assertEqual(len({n for f in self.r['families'].values() for n in f['host_tests']}), 10)

    def test_registry_missing_extra_or_changed_bytes_cannot_redefine_security_cases(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / 'cases.json'
            for raw in (b'', b'{}', g.REGISTRY.read_bytes() + b'\n'):
                p.write_bytes(raw)
                with patch.object(g, 'REGISTRY', p), self.assertRaises(g.GateFailure):
                    g.registry()

    def test_manifest_missing_extra_hashes_and_new_waivers_fail_closed(self):
        for key, bad in [('slice', 'R13-S04'), ('oracle_commit', 'f'*40),
                         ('registry_sha256', '0'*64), ('new_approved_differences', ['waive']),
                         ('files', {}), ('suite_tests', {}), ('oracle_outputs', {})]:
            m = deepcopy(self.m); m[key] = bad
            with self.assertRaises(g.GateFailure): g.validate_manifest(m, self.r)
        first = next(iter(self.m['files']))
        for files in ({k:v for k,v in self.m['files'].items() if k != first},
                      {**self.m['files'], '../escape': '0'*64},
                      {**self.m['files'], first: '0'*64}):
            m = deepcopy(self.m); m['files'] = files
            with self.assertRaises(g.GateFailure): g.validate_manifest(m, self.r)

    def test_native_manifest_requires_each_selected_assertion_without_duplicates(self):
        key = next(iter(g.selection(self.r))); selected = g.selection(self.r)[key]
        for names in ([], [n for n in self.m['suite_tests'][key] if n != selected[0]],
                      self.m['suite_tests'][key] + self.m['suite_tests'][key][:1], ['unknown']):
            m = deepcopy(self.m); m['suite_tests'][key] = names
            with self.assertRaises(g.GateFailure): g.validate_manifest(m, self.r)

    def fake_reports(self):
        # Real static identities, synthetic pipeline reports for validation tests.
        from test_check_runtime import RuntimeGateTests
        reports = RuntimeGateTests().reports()
        c = reports['compiler']
        outputs = g.report_outputs(g.compiler)
        c.update(outputs=outputs, aggregate_sha256=g.digest(g.canonical(outputs)), independent_archives=2,
                 identical_bytes_and_sha256=True, existing_boundaries=g.compiler.EXISTING_BOUNDARIES,
                 new_approved_differences=[], semantic_changes=0)
        environment = dict(version='test environment')
        prior = {name: dict(status='PASS', report_sha256=g.digest(json.dumps(data).encode()))
                 for name, data in reports.items()}
        outputs = g.report_outputs(g.runtime)
        r = dict(slice='R13-S02', status='PASS', oracle_commit=g.PIN,
                 cargo_lock_sha256=c['cargo_lock_sha256'], manifest_sha256=g.digest(g.runtime.MANIFEST.read_bytes()),
                 outputs=outputs, aggregate_sha256=g.digest(g.canonical(outputs)), regenerated_outputs=84,
                 independent_archives=2, identical_bytes_and_sha256=True, unapproved_differences=0,
                 existing_rules=g.runtime.EXISTING_RULES, new_approved_differences=g.runtime.APPROVED_DIFFERENCES,
                 approved_collection_rules=g.runtime.COLLECTION_RULES, prerequisites=prior,
                 collection_evidence=g.runtime.path_label_evidence(), synthetic_zip_evidence=g.runtime.synthetic_zip_evidence(),
                 oracle_environment=environment, semantic_changes=1, live_write_provider_calls=0,
                 controlled_write=g.runtime.controlled_inventory((g.ROOT/'rust/crates/nsl-runtime/tests/fixtures/controlled-write-gate-oracle.tsv').read_bytes()))
        return reports, r, environment

    def write_reports(self, path, components, runtime):
        for name, value in components.items():
            (path/g.runtime.PREREQUISITES[name][0]).write_text(json.dumps(value), encoding='utf-8')
        (path/'r13-s02-runtime-report.json').write_text(json.dumps(runtime), encoding='utf-8')

    def test_prerequisites_require_actual_full_outputs_identity_and_prior_approval_rules(self):
        components, runtime, env = self.fake_reports()
        with tempfile.TemporaryDirectory() as t, patch.object(g.runtime, 'oracle_environment', return_value=env):
            path = Path(t); self.write_reports(path, components, runtime)
            self.assertEqual(g.prerequisites(path)['full_corpus']['runtime']['outputs'], 84)
            for key, bad in [('status','FAIL'), ('oracle_commit','f'*40), ('cargo_lock_sha256','0'*64),
                             ('manifest_sha256','0'*64), ('outputs',{}), ('aggregate_sha256','0'*64),
                             ('regenerated_outputs',83), ('regenerated_outputs',True), ('independent_archives',1),
                             ('identical_bytes_and_sha256',False), ('unapproved_differences',False),
                             ('new_approved_differences',[]), ('approved_collection_rules',{}),
                             ('oracle_environment',{}), ('live_write_provider_calls',1), ('live_write_provider_calls',False),
                             ('prerequisites',{}), ('synthetic_zip_evidence',{}), ('semantic_changes',0),
                             ('controlled_write',{})]:
                changed = deepcopy(runtime); changed[key] = bad
                self.write_reports(path, components, changed)
                with self.assertRaises(g.GateFailure): g.prerequisites(path)
            self.write_reports(path, components, runtime)
            (path/'r13-s02-runtime-report.json').unlink()
            with self.assertRaises(OSError): g.prerequisites(path)

    def test_oracle_comparison_uses_independent_archives_and_exact_unchanged_bytes(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t)/'golden'; p.write_bytes(b'exact\n')
            step = SimpleNamespace(name='case', path=lambda:p)
            with patch.object(g,'oracle_steps',return_value={'runtime:case':(g.runtime,step)}), patch.object(g.compiler,'export') as export:
                with patch.object(g.subprocess,'check_output',return_value=b'exact\n') as run:
                    result = g.regenerate(Path(t),self.r)
                    self.assertEqual(result['runtime:case']['sha256'],g.digest(b'exact\n'))
                    self.assertEqual(run.call_count,2);self.assertEqual(export.call_count,2)
                    self.assertNotEqual(export.call_args_list[0].args[1],export.call_args_list[1].args[1])
                    self.assertEqual(run.call_args.args[0][1:5],['-I','-B','-X','utf8'])
                for raw in (b'',b'exact',b'exact\r\n',b'different'):
                    with patch.object(g.subprocess,'check_output',return_value=raw), self.assertRaises(g.GateFailure):
                        g.regenerate(Path(t),self.r)
            self.assertEqual(p.read_bytes(),b'exact\n')

    def test_live_crypto_must_execute_and_match_all_original_case_outcomes(self):
        def run(command, **kw):
            Path(command[-1]).write_bytes(g.crypto.CURRENT.read_bytes())
            self.assertTrue(kw['check']); self.assertEqual(kw['timeout'],180)
        with patch.object(g.subprocess,'run',side_effect=run) as called:
            result = g.live_crypto(g.ROOT)
            self.assertEqual((result['cases'],result['existing_approved_differences']),(145,4))
            self.assertEqual(called.call_count,1)
        def bad(command, **kw): Path(command[-1]).write_bytes(b'{}')
        with patch.object(g.subprocess,'run',side_effect=bad), self.assertRaises(g.GateFailure):
            g.live_crypto(g.ROOT)

    def test_test_listings_and_completion_cannot_pass_zero_ignored_or_filtered_assertions(self):
        self.assertEqual(g.parse_listing(b'b: test\na: test\n'),['a','b'])
        for raw in (b'a: test\na: test\n',b'a: benchmark\n',b'unknown'):
            with self.assertRaises(g.GateFailure):g.parse_listing(raw)
        valid=b'test a ... ok\ntest b ... ok\n\ntest result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 1 filtered out; finished\n'
        g.validate_test_run(valid,['a','b'],['a','b','c'])
        g.validate_test_run(valid.replace(b'\n',b'\r\n'),['a','b'],['a','b','c'])
        for raw in (b'',valid.replace(b'2 passed',b'0 passed'),valid.replace(b'0 ignored',b'1 ignored'),
                    valid.replace(b'1 filtered',b'0 filtered'),valid.replace(b'test b ... ok',b'test b ... ignored'),
                    valid.replace(b'test b ... ok',b'test a ... ok'),valid+valid):
            with self.assertRaises(g.GateFailure):g.validate_test_run(raw,['a','b'],['a','b','c'])

    def test_cargo_artifact_selection_is_owned_unique_and_contained(self):
        with tempfile.TemporaryDirectory() as t:
            target=Path(t)/'target';target.mkdir();exe=target/'case';exe.write_bytes(b'not executed')
            metadata=dict(packages=[dict(id='owned',name='nsl-owned')],target_directory=str(target))
            row=dict(reason='compiler-artifact',package_id='owned',executable=str(exe),profile=dict(test=True),target=dict(name='cases',kind=['test']))
            selected={'nsl-owned/test/cases':['a']}
            def build(rows):
                with patch.object(g.subprocess,'check_output',side_effect=[json.dumps(metadata).encode(),b'\n'.join(json.dumps(r).encode()for r in rows)]):
                    return g.build_binaries(selected)
            self.assertEqual(build([row]),{'nsl-owned/test/cases':exe.resolve()})
            outside=Path(t)/'outside';outside.write_bytes(b'not executed')
            for rows in ([],[row,row],[dict(row,executable=str(outside))],[dict(row,profile=dict(test=False))],[dict(row,package_id='dependency')]):
                with self.assertRaises(g.GateFailure):build(rows)

    def test_native_process_failure_missing_listing_and_exact_filters_cannot_be_waived(self):
        ref=dict(crate='nsl-owned',kind='test',target='cases',test='a')
        value=dict(families={'f':dict(native=[ref])});m=dict(suite_tests={'nsl-owned/test/cases':['a','b']})
        good=b'test a ... ok\ntest result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1 filtered out; finished\n'
        with patch.object(g,'build_binaries',return_value={'nsl-owned/test/cases':Path('/fake')}),patch.object(g.subprocess,'check_output',return_value=b'a: test\nb: test\n'):
            with patch.object(g.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=good,stderr=b'')) as run:
                self.assertEqual(len(g.native_tests(value,m)),1)
                self.assertEqual(run.call_args.args[0],[str(Path('/fake')),'--exact','a','--color','never','--test-threads','1'])
                self.assertEqual(run.call_args.kwargs['cwd'],g.ROOT/'rust/crates/nsl-owned')
            for result in (SimpleNamespace(returncode=1,stdout=good,stderr=b''),SimpleNamespace(returncode=0,stdout=b'',stderr=b'')):
                with patch.object(g.subprocess,'run',return_value=result),self.assertRaises(g.GateFailure):g.native_tests(value,m)
            with patch.object(g.subprocess,'check_output',return_value=b'a: test\n'),self.assertRaises(g.GateFailure):g.native_tests(value,m)

    def test_host_tests_require_all_ids_and_no_skip_or_expected_failure(self):
        name='test_bridge_harness.BridgeHarnessTests.test_x'
        value=dict(families={'f':dict(host_tests=['test_x'])})
        fake=SimpleNamespace(id=lambda:name)
        with patch.object(g.importlib,'import_module',return_value=SimpleNamespace(BridgeHarnessTests=object)),patch.object(g.unittest.defaultTestLoader,'loadTestsFromTestCase',return_value=[fake]):
            valid=dict(testsRun=1,skipped=[],expectedFailures=[],unexpectedSuccesses=[],wasSuccessful=lambda:True)
            for changed in ({},{'testsRun':0},{'skipped':['x']},{'expectedFailures':['x']},{'wasSuccessful':lambda:False}):
                result=SimpleNamespace(**(valid|changed))
                with patch.object(g.unittest,'TextTestRunner',return_value=SimpleNamespace(run=lambda suite:result)):
                    if changed:
                        with self.assertRaises(g.GateFailure):g.host_tests(value)
                    else:self.assertEqual(g.host_tests(value)['tests'],[name])
