"""R13-S02 Runtime Full Corpus with one explicitly approved environment fix.
Historical observations, baselines and generators are retained. Approved
collectors emit portable file labels and explicit synthetic ZIP metadata.
"""
from __future__ import annotations
import argparse,binascii,io,json,platform,runpy,struct,subprocess,sys,tempfile,unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from zipfile import ZipFile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_compiler import ROOT,PIN,GENERATOR_PYTHON_FLAGS,digest,canonical,relative,export,load_manifest,GateFailure

CRATES=('runtime','write','trust','audit','replay','integration','cli','package')
FAMILIES=('v0_1_compatibility','v0_2_read_check_emit','approval','checkpoint_resume','idempotency','controlled_write','commit_uncertainty','verification','trust','audit','replay','integration')
HISTORICAL_MANIFEST=ROOT/'rust/crates/nsl-runtime/full-corpus-baseline.json'
PREVIOUS_MANIFEST=ROOT/'rust/crates/nsl-runtime/full-corpus-cpython312-ci-baseline.json'
PORTABLE_MANIFEST=ROOT/'rust/crates/nsl-runtime/full-corpus-portable-baseline.json'
MANIFEST=ROOT/'rust/crates/nsl-runtime/full-corpus-zip-portable-baseline.json'
COMPILER_MANIFESTS=(ROOT/'rust/crates/nsl-compiler/full-corpus-baseline.json',)
TEST_QUALIFICATION_PREFIXES={}
ENVIRONMENT_EVIDENCE=ROOT/'rust/crates/nsl-runtime/checkpoint-base64-environments.json'
PATH_EVIDENCE=ROOT/'rust/crates/nsl-write/golden-path-environments.json'
ZIP_EVIDENCE=ROOT/'rust/crates/nsl-package/synthetic-zip-environments.json'
APPROVED_DIFFERENCES=['R13-S02-CHECKPOINT-BASE64-ENV']
COLLECTION_RULES={'R13-S02-WRITE-GOLDEN-POSIX':'Separate collector emits POSIX file labels; unchanged Oracle model/canonical bytes/hashes and original generator/corpus','R13-S02-SYNTHETIC-ZIP-UNIX':'Separate static Trust/Package collectors explicitly set fixture creator OS 3 and preserve original raw member names; original Oracle/stdlib/generators/corpora unchanged; no output normalization'}
BOUNDED_FIX_COMMIT='018c645c0f309a835818461665a1037e74130eee'
COLLECTOR_FIX_COMMIT='5cc962aeb789a124076c73d4c44f99b12c82bde1'
ZIP_FIX_COMMIT='91d3f3e7620972f99892035cee9a6aeafdbd40e1'
ZIP_MEMBER_FIX_COMMIT='2a674ceeb3eca86ad2371f93013832e1326d95a5'
ZIP_BINDING_FIX_COMMIT='7b6bc277da35d7d898514bc5080a385122e534e6'
@dataclass(frozen=True)
class Step:
    name:str
    crate:str
    generator:str
    output:str
    args:tuple[str,...]
    def path(self):return ROOT/f'rust/crates/nsl-{self.crate}/tests/fixtures'/self.output
    def script(self):return ROOT/f'rust/crates/nsl-{self.crate}/tests/fixtures'/self.generator
STEPS=(
    Step('runtime_models_oracle','runtime','generate_runtime.py','models-oracle.tsv',('{oracle}', 'models')),
    Step('runtime_guards_oracle','runtime','generate_runtime.py','guards-oracle.tsv',('{oracle}', 'guards')),
    Step('runtime_contexts_oracle','runtime','generate_runtime.py','contexts-oracle.tsv',('{oracle}', 'contexts')),
    Step('runtime_tools_oracle','runtime','generate_tools.py','tools-oracle.tsv',('{oracle}', 'tools')),
    Step('runtime_timeouts_oracle','runtime','generate_tools.py','timeouts-oracle.tsv',('{oracle}', 'timeouts')),
    Step('runtime_expressions_oracle','runtime','generate_expressions.py','expressions-oracle.tsv',('{oracle}', 'normal')),
    Step('runtime_expression_division_exceptions','runtime','generate_expressions.py','expression-division-exceptions.tsv',('{oracle}', 'division')),
    Step('runtime_reads_oracle','runtime','generate_reads.py','reads-oracle.tsv',('{oracle}', 'normal')),
    Step('runtime_read_authorization_oracle','runtime','generate_reads.py','read-authorization-oracle.tsv',('{oracle}', 'auth')),
    Step('runtime_read_security_exceptions','runtime','generate_reads.py','read-security-exceptions.tsv',('{oracle}', 'security')),
    Step('runtime_check_rules_oracle','runtime','generate_checks.py','check-rules-oracle.tsv',('{oracle}', 'rules')),
    Step('runtime_check_runtime_oracle','runtime','generate_checks.py','check-runtime-oracle.tsv',('{oracle}', 'runtime')),
    Step('runtime_statements_oracle','runtime','generate_statements.py','statements-oracle.tsv',('{oracle}', 'normal')),
    Step('runtime_statements_type_exceptions','runtime','generate_statements.py','statements-type-exceptions.tsv',('{oracle}', 'types')),
    Step('runtime_runtime_gate_oracle','runtime','generate_runtime_gate.py','runtime-gate-oracle.tsv',('{oracle}', 'normal')),
    Step('runtime_runtime_summary_oracle','runtime','generate_runtime_gate.py','runtime-summary-oracle.tsv',('{oracle}', 'summary')),
    Step('runtime_runtime_admission_exceptions','runtime','generate_runtime_gate.py','runtime-admission-exceptions.tsv',('{oracle}', 'admission')),
    Step('runtime_runtime_security_exceptions','runtime','generate_runtime_gate.py','runtime-security-exceptions.tsv',('{oracle}', 'security')),
    Step('runtime_approval_models_oracle','runtime','generate_approval_models.py','approval-models-oracle.tsv',('{oracle}', 'models')),
    Step('runtime_approval_bindings_oracle','runtime','generate_approval_models.py','approval-bindings-oracle.tsv',('{oracle}', 'bindings')),
    Step('runtime_approval_summary_exceptions','runtime','generate_approval_models.py','approval-summary-exceptions.tsv',('{oracle}', 'floats')),
    Step('runtime_approval_time_oracle','runtime','generate_approval_models.py','approval-time-oracle.tsv',('{oracle}', 'time')),
    Step('runtime_checkpoints_oracle','runtime','generate_checkpoints.py','checkpoints-oracle.tsv',('{oracle}', 'normal')),
    Step('runtime_checkpoints_negative_oracle','runtime','generate_checkpoints.py','checkpoints-negative-oracle.tsv',('{oracle}', 'negative')),
    Step('runtime_checkpoints_exceptions','runtime','generate_checkpoints.py','checkpoints-exceptions.tsv',('{oracle}', 'exceptions')),
    Step('runtime_checkpoints_wire_oracle','runtime','generate_checkpoints.py','checkpoints-wire-cpython312-ci.tsv',('{oracle}', 'wire')),
    Step('runtime_checkpoints_values_oracle','runtime','generate_checkpoints.py','checkpoints-values-oracle.tsv',('{oracle}', 'values')),
    Step('runtime_suspensions_oracle','runtime','generate_suspensions.py','suspensions-oracle.tsv',('{oracle}', 'normal')),
    Step('runtime_suspensions_exceptions','runtime','generate_suspensions.py','suspensions-exceptions.tsv',('{oracle}', 'exceptions')),
    Step('runtime_resumes_oracle','runtime','generate_resumes.py','resumes-oracle.tsv',('{oracle}', 'normal')),
    Step('runtime_resumes_exceptions','runtime','generate_resumes.py','resumes-exceptions.tsv',('{oracle}', 'exceptions')),
    Step('runtime_approval_gate_oracle','runtime','generate_approval_gate.py','approval-gate-oracle.tsv',('{oracle}', 'normal')),
    Step('runtime_approval_gate_exceptions','runtime','generate_approval_gate.py','approval-gate-exceptions.tsv',('{oracle}', 'exceptions')),
    Step('runtime_controlled_runtime_base.json','runtime','generate_controlled_runtime.py','controlled-runtime-base.json',('{oracle}', 'base')),
    Step('runtime_controlled_runtime_oracle','runtime','generate_controlled_runtime.py','controlled-runtime-oracle.tsv',('{oracle}', 'cases')),
    Step('runtime_controlled_write_gate_oracle','runtime','generate_controlled_write_gate.py','controlled-write-gate-oracle.tsv',('{oracle}',)),
    Step('controlled_inventory','runtime','generate_controlled_write_inventory.py','controlled-write-gate-manifest.json',()),
    Step('write_write_values_oracle','write','generate_write_intents.py','write-values-oracle.tsv',('{oracle}', 'values')),
    Step('write_write_metadata_oracle','write','generate_write_intents.py','write-metadata-oracle.tsv',('{oracle}', 'metadata')),
    Step('write_write_admission_oracle','write','generate_write_intents.py','write-admission-oracle.tsv',('{oracle}', 'admission')),
    Step('write_write_models_oracle','write','generate_write_intents.py','write-models-oracle.tsv',('{oracle}', 'models')),
    Step('write_write_goldens_oracle','write','collect_write_goldens_posix.py','write-goldens-oracle.tsv',('{oracle}',)),
    Step('write_write_negative_oracle','write','generate_write_intents.py','write-negative-oracle.tsv',('{oracle}', 'negative')),
    Step('write_idempotency_keys_oracle','write','generate_idempotency.py','idempotency-keys-oracle.tsv',('{oracle}', 'keys')),
    Step('write_idempotency_models_oracle','write','generate_idempotency.py','idempotency-models-oracle.tsv',('{oracle}', 'models')),
    Step('write_idempotency_retention_oracle','write','generate_idempotency.py','idempotency-retention-oracle.tsv',('{oracle}', 'retention')),
    Step('write_idempotency_reservations_oracle','write','generate_idempotency.py','idempotency-reservations-oracle.tsv',('{oracle}', 'reservations')),
    Step('write_write_guard_models_oracle','write','generate_write_guard.py','write-guard-models-oracle.tsv',('{oracle}', 'models')),
    Step('write_write_guard_prewrite_oracle','write','generate_write_guard.py','write-guard-prewrite-oracle.tsv',('{oracle}', 'prewrite')),
    Step('write_write_guard_decisions_oracle','write','generate_write_guard.py','write-guard-decisions-oracle.tsv',('{oracle}', 'decisions')),
    Step('write_write_guard_exceptions_oracle','write','generate_write_guard.py','write-guard-exceptions-oracle.tsv',('{oracle}', 'exceptions')),
    Step('write_write_requested_models_oracle','write','generate_write_requested.py','write-requested-models-oracle.tsv',('{oracle}', 'models')),
    Step('write_write_requested_build_oracle','write','generate_write_requested.py','write-requested-build-oracle.tsv',('{oracle}', 'build')),
    Step('write_write_requested_records_oracle','write','generate_write_requested.py','write-requested-records-oracle.tsv',('{oracle}', 'records')),
    Step('write_write_requested_durability_oracle','write','generate_write_requested.py','write-requested-durability-oracle.tsv',('{oracle}', 'durability')),
    Step('write_write_requested_dispositions_oracle','write','generate_write_requested.py','write-requested-dispositions-oracle.tsv',('{oracle}', 'dispositions')),
    Step('write_write_invocation_models_oracle','write','generate_write_invocation.py','write-invocation-models-oracle.tsv',('{oracle}', 'models')),
    Step('write_write_invocation_invocation_oracle','write','generate_write_invocation.py','write-invocation-invocation-oracle.tsv',('{oracle}', 'invocation')),
    Step('write_write_faults_oracle','write','generate_write_faults.py','write-faults-oracle.tsv',('{oracle}',)),
    Step('write_write_outcomes_models_oracle','write','generate_write_outcomes.py','write-outcomes-models-oracle.tsv',('{oracle}', 'models')),
    Step('write_write_outcomes_records_oracle','write','generate_write_outcomes.py','write-outcomes-records-oracle.tsv',('{oracle}', 'records')),
    Step('write_write_outcomes_persistence_oracle','write','generate_write_outcomes.py','write-outcomes-persistence-oracle.tsv',('{oracle}', 'persistence')),
    Step('write_verification_models_oracle','write','generate_verification.py','verification-models-oracle.tsv',('{oracle}', 'models')),
    Step('write_verification_hashes_oracle','write','generate_verification.py','verification-hashes-oracle.tsv',('{oracle}', 'hashes')),
    Step('write_verification_normal_oracle','write','generate_verification.py','verification-normal-oracle.tsv',('{oracle}', 'normal')),
    Step('write_verification_exceptions_oracle','write','generate_verification.py','verification-exceptions-oracle.tsv',('{oracle}', 'exceptions')),
    Step('trust_trust_oracle','trust','collect_trust_unix_zip.py','trust-oracle.tsv',('{oracle}',)),
    Step('trust_preflight_oracle','trust','generate_preflight.py','preflight-oracle.tsv',('{oracle}',)),
    Step('audit_audit_oracle','audit','generate_audit.py','audit-oracle.tsv',('{oracle}',)),
    Step('audit_snapshot_oracle','audit','generate_snapshot.py','snapshot-oracle.tsv',('{oracle}',)),
    Step('replay_replay_oracle','replay','generate_replay.py','replay-oracle.jsonl',('{oracle}',)),
    Step('replay_write_replay_oracle','replay','generate_write_replay.py','write-replay-oracle.jsonl',('{oracle}',)),
    Step('replay_r11_gate_oracle','replay','generate_r11_gate.py','r11-gate-oracle.jsonl',('{oracle}',)),
    Step('integration_write_gate_base.json','integration','generate_write_gate.py','write-gate-base.json',('{oracle}', 'base')),
    Step('integration_write_gate.nso','integration','generate_write_gate.py','write-gate.nso',('{oracle}', 'skill')),
    Step('integration_write_gate_normal_oracle','integration','generate_write_gate.py','write-gate-normal-oracle.tsv',('{oracle}', 'normal')),
    Step('integration_write_gate_exceptions_oracle','integration','generate_write_gate.py','write-gate-exceptions-oracle.tsv',('{oracle}', 'exceptions')),
    Step('integration_wire_oracle','integration','generate_wire.py','wire-oracle.jsonl',('{oracle}',)),
    Step('integration_process_oracle','integration','process/generate_process.py','process/oracle.jsonl',('{oracle}',)),
    Step('cli_runner_oracle','cli','generate_runner.py','runner-oracle.jsonl',('{oracle}',)),
    Step('cli_worker_oracle','cli','worker/generate_worker.py','worker/oracle.jsonl',('{oracle}',)),
    Step('cli_bridge_oracle.json','cli','bridge/generate_bridge.py','bridge/oracle.json',('{oracle}', 'base')),
    Step('package_package_oracle','package','collect_package_unix_zip.py','package-oracle.tsv',('{oracle}',)),
    Step('package_ed25519_oracle','package','generate_ed25519.py','ed25519-oracle.tsv',('{oracle}',)),
)

# Exact previous boundary registrations, not new waivers. Their original
# observations, ledgers AND native comparators are fingerprinted together.
EXISTING_RULES={
 'R6-S03':'Int division declaration mismatch is a codeless typed evaluation error',
 'R6-S04':'Actual READ capability/scope and resolved-contract authority precede effects',
 'R6-S06':'Recursive FOREACH/EMIT type admission precedes body/output publication',
 'R6-S07':'Input/Context admission; preserve CHECK/measurement evidence on typed summary termination',
 'R7-S01':'Approval summary is integer-only, including nested values',
 'R7-S02':'Strict checkpoint state and caller resource limits',
 'R7-S03':'Retry payload/intent binding before state/storage/publication',
 'R7-S04':'Verified current principal and claimed identity/version; release on mismatch',
 'R8-S01':'Independent snapshot metadata limits and protected temporal encoding',
 'R8-S03':'Current principal/scope and actual contract authority',
 'R8-S04':'Conflict/reuse/pending reservations cannot create a fresh durable handoff',
 'R8-S05':'Admitted Skill must match the declared current contract hash',
 'R9-S02':'Explicit cancellation/cleanup preserves outcomes; zero automatic WRITE retry',
 'R9-S04':'Original contract before READ; pre-commit observation unknown with committed state retained',
 'R9-S05':'Verification failure/unknown retains committed evidence and reconciliation terminal state',
 'R10-S02':'Existing strict weak-key Ed25519 rejection',
 'R10-S05':'Typed trust expiry overflow at the existing safe path',
 'R11-S01':'Audit metadata credentials and noninteger/nonfinite numbers rejected before mutation',
 'R11-S02':'Aware clock and atomic Snapshot preparation',
 'R11-S03':'Validate actual Tool Contract response before Snapshot/record append',
 'R11-S04':'Complete WRITE lifecycle identities and business references at save/load/session entry',
 'R11-S05':'Preserve first READ replay error and block later execution/completion',
 'R12-S01':'Credential screen over complete Result wire before output',
 'R12-S02':'Public Job 1.0 unchanged; DEVELOPMENT_MOCK stays READ-only',
 'R12-S03':'One lifecycle deadline including input/output/child exit; preserve cleanup failure',
 'R12-S04':'Skill/Result/progress bindings before execution/terminal publication/storage',
 'R12-S05':'Default-off allowlisted synthetic WRITE host; real native flow, mock provider exactly once',
}
PREREQUISITES={
 'compiler':('r13-s01-compiler-report.json','R13-S01'),
 'audit_replay':('r11-s05-exit-report.json','R11-S05'),
 'wire':('r12-s01-wire-report.json','R12-S01'),
 'runner':('r12-s02-runner-report.json','R12-S02'),
 'process':('r12-s03-process-report.json','R12-S03'),
 'worker':('r12-s04-worker-report.json','R12-S04'),
 'bridge':('r12-s05-exit-report.json','R12-S05'),
}
CORPUS_REPORTS={
 'audit_replay':('rust/crates/nsl-replay/tests/fixtures/r11-gate-oracle.jsonl',49),
 'wire':('rust/crates/nsl-integration/tests/fixtures/wire-oracle.jsonl',368),
 'runner':('rust/crates/nsl-cli/tests/fixtures/runner-oracle.jsonl',31),
 'process':('rust/crates/nsl-integration/tests/fixtures/process/oracle.jsonl',56),
 'worker':('rust/crates/nsl-cli/tests/fixtures/worker/oracle.jsonl',69),
}
AUDIT_CRITERIA={'audit_hash','argument_identity','result_identity','mismatch_rejection','unconsumed_rejection','no_live_write'}

def input_paths():
    paths={ROOT/'rust/Cargo.lock',ROOT/'rust/Cargo.toml',ROOT/'rust/rust-toolchain.toml',ROOT/'rust-transition/baseline/python-oracle-lock.json',ROOT/'rust/crates/nsl-compiler/full-corpus-baseline.json',HISTORICAL_MANIFEST,PREVIOUS_MANIFEST,PORTABLE_MANIFEST,ENVIRONMENT_EVIDENCE,PATH_EVIDENCE,ZIP_EVIDENCE}
    suffixes={'.rs','.py','.json','.jsonl','.tsv','.ns','.nso','.nsp'}
    for base in (ROOT/'rust/crates').iterdir():
        if not base.is_dir():continue
        paths.add(base/'Cargo.toml')
        for part in ('src','tests','examples'):
            paths.update(p for p in (base/part).rglob('*')if p.is_file()and p.suffix in suffixes)
        if (base/'build.rs').is_file():paths.add(base/'build.rs')
        paths.update(base.glob('*dependency*.json'))
    paths.update(p for p in (ROOT/'compatibility/v0_2_1').rglob('*')if p.is_file()and p.suffix in suffixes)
    paths.add(ROOT/'examples/voucher_draft_validation/tools_write.json')
    # Later gate orchestration has its own reviewed snapshot. The exact 720
    # R13-S02 input identities and every comparison/exception rule stay fixed.
    paths.update(p for p in (ROOT/'rust/tools').glob('*.py')if p.name not in ('check_runtime.py','test_check_runtime.py','check_security.py','test_check_security.py'))
    return sorted(paths,key=relative)

def corpus_inventory():
    # Raw row counts are component observations, not unique end-to-end programs.
    inventory={}
    for step in STEPS:
        raw=step.path().read_bytes()
        inventory[step.name]=dict(path=relative(step.path()),bytes=len(raw),sha256=digest(raw),rows=len(raw.splitlines())-1 if step.path().suffix=='.tsv'else len(raw.splitlines())if step.path().suffix=='.jsonl'else None)
    return inventory

def controlled_inventory(raw):
    lines=raw.decode('utf-8').splitlines();rows=[l.split('\t')for l in lines if not l.startswith('#')]
    if len(rows)!=83 or len({r[0]for r in rows})!=83 or any(len(r)!=2 for r in rows):raise GateFailure('Controlled WRITE inventory changed')
    modes=Counter();triggers=Counter();verifications=Counter();dispositions=Counter()
    for name,data in rows:
        v=json.loads(bytes.fromhex(data));c=v['config']
        if v['automatic_retry_allowed']is not False:raise GateFailure('automatic WRITE retry detected')
        modes[c['mode']]+=1;triggers[c['trigger']]+=1;verifications[c['verification']]+=1;dispositions[c['disposition']]+=1
    expected={'mode':{'committed':21,'not-committed':14,'unknown-report':14,'timeout-error':2,'connection-error':2,'cancelled-error':2,'exception-error':2,'malformed':2,'cleanup-error':12,'propagate':12},'trigger':{'direct':23,'timeout':30,'cancel':30},'verification':{'verified':79,'failed':2,'unknown':2},'disposition':{'created':80,'reused':1,'pending':1,'conflict':1}}
    actual=dict(mode=dict(modes),trigger=dict(triggers),verification=dict(verifications),disposition=dict(dispositions))
    if actual!=expected:raise GateFailure('Controlled WRITE scenario categories changed')
    return dict(cases=83,**actual,automatic_write_retries=0)

def validate_manifest(m):
    keys={'slice','oracle_commit','families','steps','files','corpora','existing_rules','new_approved_differences','approved_collection_rules','controlled_write'}
    if not isinstance(m,dict)or set(m)!=keys or m['slice']!='R13-S02'or m['oracle_commit']!=PIN:raise GateFailure('invalid Runtime manifest')
    expected={relative(p)for p in input_paths()}
    if not isinstance(m['files'],dict)or set(m['files'])!=expected or m['families']!=list(FAMILIES)or m['steps']!=[s.name for s in STEPS]:raise GateFailure('missing/extra Runtime corpus inputs or families')
    if m['existing_rules']!=EXISTING_RULES or m['new_approved_differences']!=APPROVED_DIFFERENCES or m['approved_collection_rules']!=COLLECTION_RULES:raise GateFailure('unapproved Runtime difference/collection policy')
    for name,h in m['files'].items():
        if not isinstance(h,str)or len(h)!=64 or any(c not in '0123456789abcdef'for c in h)or digest((ROOT/name).read_bytes())!=h:raise GateFailure('Runtime input fingerprint mismatch: '+name)
    inventory=corpus_inventory()
    if m['corpora']!=inventory:raise GateFailure('Runtime corpus inventory mismatch')
    summary=controlled_inventory((ROOT/'rust/crates/nsl-runtime/tests/fixtures/controlled-write-gate-oracle.tsv').read_bytes())
    if m['controlled_write']!=summary:raise GateFailure('Controlled WRITE summary mismatch')
    validate_environment_observations()
    path_label_evidence()
    synthetic_zip_evidence()
    return summary

def synthetic_zip_evidence():
    from synthetic_zip import verify_collector
    evidence=load_manifest(ZIP_EVIDENCE.read_bytes());outputs={}
    for kind in ('trust','package'):
        entry=evidence['outputs'][kind]
        original=ROOT/entry['original_generator'];collector=ROOT/entry['collector'];corpus=ROOT/entry['original_corpus']
        raw=corpus.read_bytes()
        if digest(original.read_bytes())!=entry['original_generator_sha256']or digest(collector.read_bytes())!=entry['collector_sha256']or digest(raw)!=entry['original_corpus_sha256']or len(raw)!=entry['bytes']or len(raw.splitlines())-1!=entry['rows']:raise GateFailure('synthetic ZIP input identity changed: '+kind)
        verify_collector(original,collector,kind)
        step=next(s for s in STEPS if s.name==entry['step'])
        if step.script()!=collector or step.path()!=corpus:raise GateFailure('unapproved synthetic ZIP collector')
        outputs[kind]=dict(rows=entry['rows'],collector_sha256=entry['collector_sha256'],original_corpus_sha256=entry['original_corpus_sha256'],source_guard='PASS')
    raw=(ROOT/evidence['outputs']['trust']['original_corpus']).read_bytes();rewritten=[];changed=[];members=0
    for line in raw.splitlines(keepends=True):
        if line.startswith(b'#'):rewritten.append(line);continue
        name,encoded=line.rstrip(b'\n').split(b'\t');v=json.loads(bytes.fromhex(encoded.decode()))
        if v['kind']=='package'and v['input']['tamper']and v['wire']is not None:
            wire=bytearray.fromhex(v['wire']);archive=ZipFile(io.BytesIO(wire));at=archive.start_dir
            for _ in archive.infolist():
                if wire[at:at+4]!=b'PK\x01\x02'or wire[at+5]!=3:raise GateFailure('unexpected synthetic ZIP central directory')
                # Historical evidence only; actual generator/archive output is
                # never rewritten. Only creator OS changes in this memory copy.
                wire[at+5]=0;members+=1
                n,e,c=struct.unpack_from('<HHH',wire,at+28);at+=46+n+e+c
            archive.close();v['wire']=wire.hex();changed.append(name.decode())
            encoded=json.dumps(v,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode().hex().encode()
        rewritten.append(name+b'\t'+encoded+b'\n')
    observation=evidence['trust_windows_observation']
    if changed!=observation['changed_rows']or members!=observation['changed_creator_bytes']or digest(b''.join(rewritten))!=observation['actual_sha256']:raise GateFailure('synthetic ZIP metadata-only evidence changed')
    return dict(rule_id=evidence['rule_id'],evidence_sha256=digest(ZIP_EVIDENCE.read_bytes()),helper_sha256=digest((ROOT/'rust/tools/synthetic_zip.py').read_bytes()),creator_os=3,raw_member_names_preserved=True,outputs=outputs,trust_changed_rows=len(changed),trust_changed_creator_bytes=members,legacy_windows_observation_sha256=observation['actual_sha256'],runtime_semantic_changes=0)

def path_label_evidence():
    evidence=load_manifest(PATH_EVIDENCE.read_bytes())
    generator=(ROOT/evidence['original_generator']).read_bytes()
    raw=(ROOT/evidence['original_corpus']).read_bytes()
    if digest(generator)!=evidence['original_generator_sha256']or digest(raw)!=evidence['original_corpus_sha256']:raise GateFailure('original WRITE golden generator/corpus changed')
    rows=raw.splitlines(keepends=True);windows=[rows[0]];labels=[]
    for row in rows[1:]:
        fields=row.split(b'\t')
        if len(fields)!=4 or b'\\'in fields[0]:raise GateFailure('invalid portable golden row')
        labels.append([fields[0].decode(),fields[1].decode()])
        # Evidence reconstruction only. Actual generated output is never changed.
        windows.append(b'\t'.join([fields[0].replace(b'/',b'\\'),*fields[1:]]))
    if len(labels)!=6 or labels!=evidence['labels_and_indices']or digest(b''.join(windows))!=evidence['windows_observation_sha256']:raise GateFailure('WRITE path-label-only proof changed')
    step=next(s for s in STEPS if s.name=='write_write_goldens_oracle')
    if relative(step.script())!=evidence['collector']:raise GateFailure('unapproved WRITE collector')
    return dict(rule_id=evidence['rule_id'],rows=6,evidence_sha256=digest(PATH_EVIDENCE.read_bytes()),collector_sha256=digest(step.script().read_bytes()),original_generator_sha256=digest(generator),original_corpus_sha256=digest(raw),legacy_windows_observation_sha256=evidence['windows_observation_sha256'],runtime_semantic_changes=0)

def validate_environment_observations():
    """No rewriting or general waiver: the two full tables differ in one field."""
    historical=load_manifest(HISTORICAL_MANIFEST.read_bytes())
    current={relative(p):digest(p.read_bytes())for p in input_paths()}
    # Explicit R13-S04 qualification proves the old production/test prefix;
    # current manifest validation still hashes each complete current file.
    for path,entry in TEST_QUALIFICATION_PREFIXES.items():
        raw=(ROOT/path).read_bytes()
        if digest(raw)!=entry['sha256']or digest(raw[:entry['base_bytes']])!=entry['base_sha256']:raise GateFailure('unreviewed test prefix change')
        current[path]=entry['base_sha256']
    changed={p for p,h in historical['files'].items()if current.get(p)!=h}
    if changed!={'rust/crates/nsl-runtime/src/checkpoint/wire.rs','rust/crates/nsl-runtime/tests/checkpoints.rs'}:raise GateFailure('unreviewed historical input change')
    evidence=load_manifest(ENVIRONMENT_EVIDENCE.read_bytes())
    before=(ROOT/evidence['historical']['path']).read_bytes();after=(ROOT/evidence['original_ci']['path']).read_bytes()
    if digest(before)!=evidence['historical']['sha256']or digest(after)!=evidence['original_ci']['sha256']:raise GateFailure('checkpoint environment observation hash mismatch')
    validate_checkpoint_delta(before,after)

def validate_checkpoint_delta(before,after):
    if any(not raw.endswith(b'\n')or b'\r'in raw for raw in (before,after)):raise GateFailure('checkpoint environment bytes must retain LF framing')
    rows_before=before.splitlines();rows_after=after.splitlines()
    if len(rows_before)!=25 or len(rows_after)!=25:raise GateFailure('checkpoint environment row count changed')
    changed=0
    for a,b in zip(rows_before,rows_after):
        if a==b:continue
        x=a.split(b'\t');y=b.split(b'\t')
        if len(x)!=5 or len(y)!=5 or x[:4]!=y[:4]or x[0]!=b'alias':raise GateFailure('unapproved checkpoint environment difference')
        wire=json.loads(bytes.fromhex(x[1].decode()))
        old=json.loads(bytes.fromhex(x[4].decode()));new=json.loads(bytes.fromhex(y[4].decode()))
        if wire['state_payload']!='TWFu=='or old!=['ok',x[2].decode()]or new!=['error','CheckpointError','$.state_payload: invalid base64 payload']:raise GateFailure('unapproved checkpoint environment result')
        changed+=1
    if changed!=1:raise GateFailure('missing/extra checkpoint environment delta')

def oracle_environment():
    version=platform.python_version()
    if platform.python_implementation()!='CPython'or version not in ('3.12.10','3.12.16')or unicodedata.unidata_version!='15.0.0':raise GateFailure('original Oracle CI CPython 3.12.10/3.12.16 / Unicode 15.0 required')
    try:binascii.a2b_base64('TWFu==',strict_mode=True)
    except binascii.Error:pass
    else:raise GateFailure('Oracle environment accepted excess Base64 padding')
    if binascii.a2b_base64('Zh==',strict_mode=True)!=b'f':raise GateFailure('Oracle environment pad-bit alias changed')
    return dict(implementation='CPython',version=version,unicode=unicodedata.unidata_version,system=platform.system(),excess_base64_padding='rejected',nonzero_pad_bits='accepted',evidence_sha256=digest(ENVIRONMENT_EVIDENCE.read_bytes()))

def generate(step,oracle):
    sys.stdout.reconfigure(encoding='utf-8',newline='\n')
    sys.argv=[str(step.script()),*[a.format(oracle=str(oracle.resolve()))for a in step.args]]
    runpy.run_path(str(step.script()),run_name='__main__')

def mismatch_details(step,original,actual):
    """Bounded fixture diagnostics only; never normalize or accept a mismatch."""
    if step.name not in ('trust_trust_oracle','package_package_oracle'):return {}
    a=original.splitlines();b=actual.splitlines();differences=[];total=abs(len(a)-len(b))
    for index,(left,right)in enumerate(zip(a,b)):
        if left==right:continue
        total+=1
        if len(differences)>=8:continue
        item=dict(row=index,expected_sha256=digest(left),actual_sha256=digest(right))
        try:
            label,x=left.split(b'\t');_,y=right.split(b'\t')
            v=json.loads(bytes.fromhex(x.decode()));w=json.loads(bytes.fromhex(y.decode()))
            if not isinstance(v,dict)or not isinstance(w,dict):raise ValueError('expected fixture objects')
            item['case']=label.decode()[:120]
            item['changed_fields']=sorted(k for k in set(v)|set(w)if v.get(k)!=w.get(k))
            for key,value in (('expected_error',v.get('expected')),('actual_error',w.get('expected'))):
                if isinstance(value,list)and value and value[0]=='error':
                    item[key]=[s if isinstance(s,str)and len(s)<=80 and all(c.isupper()or c.isdigit()or c=='_'for c in s)else '<non-code>'for s in value[1:]]
        except(ValueError,TypeError,UnicodeError):item['format']='unparseable'
        differences.append(item)
    return dict(expected_lines=len(a),actual_lines=len(b),changed_rows=total,first_differences=differences)

def generations(repository):
    observations=[]
    for iteration in range(2):
        values={}
        with tempfile.TemporaryDirectory(prefix='nsl-r13-runtime-')as t:
            oracle=Path(t).resolve();export(repository,oracle)
            for step in STEPS:
                raw=subprocess.check_output([sys.executable,*GENERATOR_PYTHON_FLAGS,str(Path(__file__).resolve()),'--generate',step.name,'--archive',str(oracle)],timeout=120)
                original=step.path().read_bytes()
                if raw!=original:
                    details=mismatch_details(step,original,raw)
                    if details:print('R13-S02 mismatch details: '+json.dumps(details,sort_keys=True),file=sys.stderr,flush=True)
                    raise GateFailure('unapproved Runtime generated bytes: '+step.name+' expected='+digest(original)+' actual='+digest(raw))
                values[step.name]=dict(sha256=digest(raw),bytes=len(raw))
                print('R13-S02 generation '+str(iteration+1)+'/2: '+step.name+' PASS',file=sys.stderr,flush=True)
        observations.append(values)
    if observations[0]!=observations[1]:raise GateFailure('Runtime independent archive bytes/hash differ')
    return observations[0]

def prerequisite_reports(directory):
    results={};lock=digest((ROOT/'rust/Cargo.lock').read_bytes())
    for name,(filename,slice_id)in PREREQUISITES.items():
        raw=(directory/filename).read_bytes();v=load_manifest(raw)
        if not isinstance(v,dict)or v.get('slice')!=slice_id or v.get('status')!='PASS'or v.get('oracle_commit')!=PIN or v.get('cargo_lock_sha256')!=lock:raise GateFailure('Runtime prerequisite failed: '+name)
        if name in CORPUS_REPORTS:
            path,count=CORPUS_REPORTS[name]
            if type(v.get('case_count'))is not int or v.get('case_count')!=count or v.get('corpus_sha256')!=digest((ROOT/path).read_bytes()):raise GateFailure('prerequisite case identity changed: '+name)
        if name=='compiler'and(v.get('manifest_sha256')not in {digest(p.read_bytes())for p in COMPILER_MANIFESTS}or v.get('unapproved_differences')!=0 or v.get('regenerated_outputs')!=29):raise GateFailure('Compiler prerequisite changed')
        if name=='bridge'and(v.get('r12_exit')!='PASS'or v.get('controlled_write_mock_calls')!=1 or v.get('live_write_calls')!=0 or v.get('automatic_write_retries')!=0 or v.get('oracle_result_byte_matches')!=7 or v.get('corpus_sha256')!=digest((ROOT/'rust/crates/nsl-cli/tests/fixtures/bridge/oracle.json').read_bytes())):raise GateFailure('unsafe process bridge evidence')
        if name=='bridge'and any(type(v.get(k))is not int for k in ('controlled_write_mock_calls','live_write_calls','automatic_write_retries','oracle_result_byte_matches')):raise GateFailure('invalid process bridge counters')
        if name=='audit_replay'and(type(v.get('live_write_provider_calls'))is not int or v.get('live_write_provider_calls')!=0 or not isinstance(v.get('criteria'),dict)or set(v['criteria'])!=AUDIT_CRITERIA or any(x!='PASS'for x in v['criteria'].values())):raise GateFailure('invalid Audit/Replay evidence')
        results[name]=dict(status='PASS',report_sha256=digest(raw))
    return results

def rust_tests():
    command=['cargo','test','--locked']
    for c in CRATES:command+=['-p','nsl-'+c]
    subprocess.run(command+['--all-targets','--all-features'],cwd=ROOT/'rust',check=True)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--oracle-repository',type=Path,default=ROOT);p.add_argument('--prior-reports',type=Path,default=ROOT/'test');p.add_argument('--output',type=Path);p.add_argument('--generate',choices=[s.name for s in STEPS],help=argparse.SUPPRESS);p.add_argument('--archive',type=Path,help=argparse.SUPPRESS);a=p.parse_args()
    environment=oracle_environment()
    if a.generate:
        if a.archive is None:raise GateFailure('Runtime archive required')
        generate(next(s for s in STEPS if s.name==a.generate),a.archive);return
    m=load_manifest(MANIFEST.read_bytes());summary=validate_manifest(m)
    prior=prerequisite_reports(a.prior_reports);generated=generations(a.oracle_repository.resolve());rust_tests()
    report=dict(slice='R13-S02',status='PASS',oracle_commit=PIN,oracle_environment=environment,bounded_fix_commit=BOUNDED_FIX_COMMIT,collector_fix_commit=COLLECTOR_FIX_COMMIT,zip_fix_commit=ZIP_FIX_COMMIT,zip_member_fix_commit=ZIP_MEMBER_FIX_COMMIT,zip_binding_fix_commit=ZIP_BINDING_FIX_COMMIT,historical_manifest_sha256=digest(HISTORICAL_MANIFEST.read_bytes()),previous_manifest_sha256=digest(PREVIOUS_MANIFEST.read_bytes()),portable_manifest_sha256=digest(PORTABLE_MANIFEST.read_bytes()),approved_collection_rules=COLLECTION_RULES,collection_evidence=path_label_evidence(),synthetic_zip_evidence=synthetic_zip_evidence(),families=list(FAMILIES),regenerated_outputs=len(STEPS),independent_archives=2,identical_bytes_and_sha256=True,outputs=generated,aggregate_sha256=digest(canonical(generated)),input_file_count=len(m['files']),manifest_sha256=digest(MANIFEST.read_bytes()),cargo_lock_sha256=digest((ROOT/'rust/Cargo.lock').read_bytes()),controlled_write=summary,prerequisites=prior,existing_rules=EXISTING_RULES,new_approved_differences=APPROVED_DIFFERENCES,unapproved_differences=0,semantic_changes=1,live_write_provider_calls=0,rust_crates=['nsl-'+c for c in CRATES])
    if a.output:a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes(json.dumps(report,indent=2).encode()+b'\n')
    print(json.dumps(report,sort_keys=True))
if __name__=='__main__':
    try:main()
    except(GateFailure,subprocess.CalledProcessError,subprocess.TimeoutExpired,OSError,ValueError,KeyError)as e:print('R13-S02 Runtime gate failed: '+str(e),file=sys.stderr);raise SystemExit(1)
