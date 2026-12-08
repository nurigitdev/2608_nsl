"""R13-S01 full Compiler corpus gate; no semantic changes or new waivers.

Each existing generator executes in an isolated Python process against two
independent archives of the locked Oracle. Generated outputs are compared with
the immutable committed bytes. This tool never updates baseline/corpus files.
"""
from __future__ import annotations
import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib,io,json,os,runpy,subprocess,sys,tarfile,tempfile,unicodedata
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
CRATES=('core','source','contract','compiler','ir')
GENERATOR_PYTHON_FLAGS=('-I','-B','-X','utf8')
MANIFEST=ROOT/'rust/crates/nsl-compiler/full-corpus-baseline.json'
FAMILIES=('source','lexer_parser','include','type','bounds','tool_contract','approval_linkage','write_safety','ir','nso','diagnostics','hash')
EXPECTED_GROUPS={'approval':385,'bounds':61,'canonical':2,'include':16,'lexer':12,'lowering':83,'parser':16,'protection':12,'symbols':65,'types':95,'write':50}
class GateFailure(Exception):pass
@dataclass(frozen=True)
class Step:
    name:str
    crate:str
    generator:str
    output:str
    args:tuple[str,...]=('{oracle}',)
    formatted:bool=False
    def path(self):return ROOT/f'rust/crates/nsl-{self.crate}/tests/fixtures'/self.output
    def script(self):return ROOT/f'rust/crates/nsl-{self.crate}/tests/fixtures'/self.generator

STEPS=(
 Step('core','core','generate_core_gate.py','core-gate.tsv'),
 Step('decimal_money','core','generate_decimal_money.py','decimal-money.tsv'),
 Step('redaction','core','generate_redaction.py','redaction-oracle.tsv'),
 Step('word_table','core','generate_core_gate.py','../../src/oracle_unicode.rs',('--word-boundaries',)),
 Step('source','source','generate_source.py','source-oracle.tsv'),
 Step('lexer','source','generate_lexer.py','lexer-oracle.tsv'),
 Step('digit_table','source','generate_lexer.py','../../src/lexer/unicode_digits.rs',('--digit-tables',)),
 Step('parser','source','generate_parser.py','parser-oracle.tsv'),
 Step('include','compiler','generate_includes.py','include-oracle.tsv'),
 Step('symbols','compiler','generate_symbols.py','symbol-oracle.tsv'),
 Step('type_rules','compiler','generate_types.py','type-rules-oracle.tsv',('{oracle}','rules')),
 Step('type_skills','compiler','generate_types.py','type-skills-oracle.tsv',('{oracle}','skills')),
 Step('repr_table','compiler','generate_types.py','../../src/types/printable.rs',('{oracle}','unicode')),
 Step('bounds_model','compiler','generate_bounds.py','bounds-model-oracle.tsv',('{oracle}','models')),
 Step('bounds_source','compiler','generate_bounds.py','bounds-source-oracle.tsv',('{oracle}','sources')),
 Step('approval','compiler','generate_approvals.py','approval-oracle.tsv'),
 Step('write_source','compiler','generate_write_safety.py','write-safety-source-oracle.tsv',('{oracle}','sources')),
 Step('write_policy','compiler','generate_write_safety.py','write-safety-policy-oracle.tsv',('{oracle}','policies')),
 Step('write_admission','compiler','generate_write_safety.py','write-safety-admission-oracle.tsv',('{oracle}','admissions')),
 Step('compiler','compiler','generate_compiler.py','compiler-oracle.tsv'),
 Step('compiler_limits','compiler','generate_compiler_limits.py','compiler-limit-oracle.tsv',('{compiler}',)),
 Step('full_compiler','compiler','generate_compiler_gate.py','compiler-gate-oracle.tsv'),
 Step('contract_model','contract','generate_contract_model.py','contract-model-oracle.tsv'),
 Step('contract_identity','contract','generate_contract_identity.py','contract-identity-oracle.tsv',('{oracle}','{root}')),
 Step('ir_model','ir','generate.py','oracle_models.rs',('{oracle}','{nso}'),True),
 Step('ir_schema','ir','generate_schema.py','schema_cases.rs',('{oracle}','{nso}'),True),
 Step('nso_scalars','ir','generate_codec.py','canonical-scalars.nso',('{oracle}','{nso}')),
 Step('hash','ir','generate_hashes.py','hash-oracle.tsv',('{oracle}','{nso}')),
 Step('roundtrip','ir','generate_roundtrip.py','roundtrip-oracle.tsv',('{oracle}','{corpus}')),
)

# Existing typed/host-limit differences retain their component tests. No new
# exception can be declared by an input manifest or process exit status.
EXISTING_BOUNDARIES={
 'duration_numeric_abort':'R4-S02: codeless typed duration conversion error with original span',
 'parser_numeric_nesting':'R4-S03: caller nesting budget; codeless numeric/nesting errors',
 'include_identity':'R4-S04: relative logical paths; exact path/SourceId/content identity',
 'optional_contract':'R5-S02: model permits Optional; canonical identity rejects it',
 'bounds_format_abort':'R5-S05: codeless >4300-digit diagnostic formatting error with span',
 'compiler_output_limits':'R5-S08: explicit inclusive output byte/depth/node limits',
 'diagnostic_protection':'R5-S09: original code/phase/span; shared Oracle redaction',
}

def digest(raw):return hashlib.sha256(raw).hexdigest()
def canonical(v):return json.dumps(v,sort_keys=True,separators=(',',':')).encode()
def load_manifest(raw):
    if len(raw)>1_048_576:raise GateFailure('compiler manifest size limit')
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:raise GateFailure('duplicate compiler manifest field')
            result[key]=value
        return result
    return json.loads(raw,object_pairs_hook=pairs)
def relative(p):return p.resolve().relative_to(ROOT).as_posix()
def input_paths():
    paths={ROOT/'rust/Cargo.lock',ROOT/'rust/Cargo.toml',ROOT/'rust/rust-toolchain.toml',ROOT/'rust-transition/baseline/python-oracle-lock.json'}
    for crate in CRATES:
        base=ROOT/f'rust/crates/nsl-{crate}'
        paths.add(base/'Cargo.toml')
        for part in ('src','tests'):
            paths.update(p for p in (base/part).rglob('*')if p.is_file()and p.suffix in ('.rs','.py','.tsv','.nso','.json'))
        if (base/'build.rs').is_file():paths.add(base/'build.rs')
    # These are the original artifact, contract and source inputs read by old
    # generators and native comparison tests, not new S01 observations.
    paths.update(p for p in (ROOT/'compatibility/v0_2_1').rglob('*')if p.is_file()and p.suffix in ('.json','.ns','.nso'))
    paths.add(ROOT/'examples/voucher_draft_validation/tools_write.json')
    return sorted(paths,key=relative)

def full_inventory(raw):
    lines=[s.split('\t')for s in raw.decode('utf-8').splitlines()if not s.startswith('#')]
    if len(lines)!=1594:raise GateFailure('full compiler case inventory changed')
    names=set();outcomes=Counter();aborts=[];groups=Counter()
    for case,outcome in zip(lines[::2],lines[1::2]):
        if len(case)!=10 or case[0]!='case'or case[1]in names:raise GateFailure('invalid or duplicate compiler case')
        names.add(case[1]);groups[case[1].split(':')[0]]+=1;outcomes[outcome[0]]+=1
        if outcome[0]=='abort':aborts.append((case[1],outcome[1:]))
    expected_aborts=[('bounds:diagnostic_digits_inner_9:0.1',['numeric','56616c75654572726f72']),('bounds:diagnostic_digits_inner_9:0.2',['numeric','56616c75654572726f72'])]
    if dict(outcomes)!={'ok':144,'error':651,'abort':2}or aborts!=expected_aborts or dict(groups)!=EXPECTED_GROUPS:raise GateFailure('unapproved compiler outcome/abort change')
    return dict(case_count=797,outcomes=dict(sorted(outcomes.items())),groups=dict(sorted(groups.items())),typed_aborts=[n for n,_ in aborts],repeat_compilations=1594)

def validate_manifest(m):
    if not isinstance(m,dict)or set(m)!={'slice','oracle_commit','families','steps','files','compiler_inventory','existing_boundaries','new_approved_differences'}or m['slice']!='R13-S01'or m['oracle_commit']!=PIN:raise GateFailure('invalid compiler manifest')
    expected={relative(p)for p in input_paths()}
    if not isinstance(m['files'],dict)or set(m['files'])!=expected or m['families']!=list(FAMILIES)or m['steps']!=[s.name for s in STEPS]:raise GateFailure('missing/extra compiler inputs or families')
    if m['new_approved_differences']!=[]or m['existing_boundaries']!=EXISTING_BOUNDARIES:raise GateFailure('unreviewed compiler exception')
    for name,h in m['files'].items():
        if not isinstance(h,str)or len(h)!=64 or any(c not in '0123456789abcdef'for c in h)or digest((ROOT/name).read_bytes())!=h:raise GateFailure('compiler input fingerprint mismatch: '+name)
    summary=full_inventory(next(s for s in STEPS if s.name=='full_compiler').path().read_bytes())
    if m['compiler_inventory']!=summary:raise GateFailure('compiler case inventory mismatch')
    return summary

def export(repository,destination):
    lock=json.loads((ROOT/'rust-transition/baseline/python-oracle-lock.json').read_bytes())
    tree=subprocess.check_output(['git','-C',str(repository),'rev-parse',PIN+'^{tree}'],text=True).strip()
    if lock['commit']!=PIN or lock['tree']!=tree:raise GateFailure('immutable Oracle lock/tree changed')
    raw=subprocess.check_output(['git','-C',str(repository),'archive',PIN])
    with tarfile.open(fileobj=io.BytesIO(raw))as archive:archive.extractall(destination,filter='data')

def generate(step,oracle,compiler):
    # Fresh isolated process; no current Python NSL module is imported here.
    args=dict(oracle=str(oracle.resolve()),root=str(ROOT),nso=str(ROOT/'compatibility/v0_2_1/nso'),corpus=str(ROOT/'compatibility/v0_2_1'),compiler=str(compiler))
    sys.stdout.reconfigure(encoding='utf-8',newline='\n')
    sys.argv=[str(step.script()),*[a.format(**args)for a in step.args]]
    runpy.run_path(str(step.script()),run_name='__main__')

def generations(repository):
    observed=[]
    for iteration in range(2):
        result={}
        with tempfile.TemporaryDirectory(prefix='nsl-r13-compiler-')as t:
            base=Path(t).resolve();oracle=base/'oracle';oracle.mkdir();export(repository,oracle)
            compiler=base/'compiler-oracle.tsv'
            for step in STEPS:
                # -I ignores PYTHONUTF8; explicitly pin default fixture file I/O
                # as well as stdout, including on Windows/non-UTF-8 host locales.
                command=[sys.executable,*GENERATOR_PYTHON_FLAGS,str(Path(__file__).resolve()),'--generate',step.name,'--archive',str(oracle),'--compiler-input',str(compiler)]
                raw=subprocess.check_output(command,timeout=120)
                if step.formatted:
                    raw=subprocess.check_output(['rustfmt','+1.99.1','--edition','2024','--emit','stdout'],input=raw,timeout=30)
                expected=step.path().read_bytes()
                if raw!=expected:raise GateFailure('unapproved generated bytes: '+step.name+' expected='+digest(expected)+' actual='+digest(raw))
                if step.name=='compiler':compiler.write_bytes(raw)
                result[step.name]=dict(sha256=digest(raw),bytes=len(raw))
                print('R13-S01 generation '+str(iteration+1)+'/2: '+step.name+' PASS',file=sys.stderr,flush=True)
        observed.append(result)
    if observed[0]!=observed[1]:raise GateFailure('independent archive bytes/hash differ')
    return observed[0]

def rust_tests():
    # Includes component positives, strict negatives, worst-case boundaries and
    # the existing 797-case full public compiler test without changing it.
    command=['cargo','test','--locked']
    for c in CRATES:command+=['-p','nsl-'+c]
    subprocess.run(command+['--all-targets'],cwd=ROOT/'rust',check=True)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--oracle-repository',type=Path,default=ROOT);p.add_argument('--output',type=Path);p.add_argument('--generate',choices=[s.name for s in STEPS],help=argparse.SUPPRESS);p.add_argument('--archive',type=Path,help=argparse.SUPPRESS);p.add_argument('--compiler-input',type=Path,help=argparse.SUPPRESS);a=p.parse_args()
    if sys.version_info[:2]!=(3,12)or unicodedata.unidata_version!='15.0.0':raise GateFailure('Python 3.12 / Unicode 15.0 required')
    if a.generate:
        if a.archive is None or a.compiler_input is None:raise GateFailure('generator inputs required')
        generate(next(s for s in STEPS if s.name==a.generate),a.archive,a.compiler_input);return
    m=load_manifest(MANIFEST.read_bytes());summary=validate_manifest(m)
    generated=generations(a.oracle_repository.resolve());rust_tests()
    report=dict(slice='R13-S01',status='PASS',oracle_commit=PIN,families=list(FAMILIES),compiler_inventory=summary,regenerated_outputs=len(STEPS),independent_archives=2,identical_bytes_and_sha256=True,outputs=generated,aggregate_sha256=digest(canonical(generated)),manifest_sha256=digest(MANIFEST.read_bytes()),input_file_count=len(m['files']),cargo_lock_sha256=digest((ROOT/'rust/Cargo.lock').read_bytes()),existing_boundaries=EXISTING_BOUNDARIES,new_approved_differences=[],unapproved_differences=0,semantic_changes=0,rust_crates=['nsl-'+c for c in CRATES])
    if a.output:a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes(json.dumps(report,indent=2).encode()+b'\n')
    print(json.dumps(report,sort_keys=True))
if __name__=='__main__':
    try:main()
    except(GateFailure,subprocess.CalledProcessError,subprocess.TimeoutExpired,OSError,ValueError,KeyError)as e:print('R13-S01 Compiler gate failed: '+str(e),file=sys.stderr);raise SystemExit(1)
