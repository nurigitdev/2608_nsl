"""R12-S02 executable one-Job/one-Result gate; fixed Oracle and explicit mock host."""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT=Path(__file__).resolve().parents[2]
PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
FIXTURES=ROOT/'rust/crates/nsl-cli/tests/fixtures'
GOLDEN=FIXTURES/'runner-oracle.jsonl'
GENERATOR=FIXTURES/'generate_runner.py'
MANIFEST=FIXTURES/'runner-manifest.json'
BASE=ROOT/'rust/crates/nsl-runtime/tests/fixtures/controlled-runtime-base.json'
class GateFailure(Exception):pass

def digest(v):return hashlib.sha256(v).hexdigest()
def canonical(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
def manifest_names(paths,root):
    return {path.relative_to(root).as_posix() for path in paths}
def inventory(data):
    rows=[json.loads(line)for line in data.splitlines()]
    if len(rows)!=31 or len({r['name']for r in rows})!=31:raise GateFailure('case count/identity changed')
    ordinary=[r for r in rows if r['rust_error']is None]
    inherited=[r for r in rows if r['rust_error']=='Runtime']
    blocked=[r for r in rows if r['rust_error']=='Unavailable']
    if len(ordinary)!=28 or {r['name']for r in inherited}!={f'{lang}-1-invalid-input-False-INTERNAL-COMPLETE'for lang in ('0.1','0.2')}or len(blocked)!=1 or blocked[0]['name']!='controlled-write-missing-host-services':raise GateFailure('unapproved outcome waiver')
    if any(r['approved_difference']!='R6-S07-ADMISSION'for r in inherited):raise GateFailure('inherited difference changed')
    if any(r['live_write_calls']!=0 for r in rows):raise GateFailure('live WRITE detected')
    return dict(case_count=31,ordinary_runtime_byte_matches=28,inherited_input_type_failures=2,controlled_write_host_denials=1,live_write_calls=0)

def export(repository,destination):
    lock=json.loads((ROOT/'rust-transition/baseline/python-oracle-lock.json').read_bytes())
    tree=subprocess.check_output(['git','-C',str(repository),'rev-parse',PIN+'^{tree}'],text=True).strip()
    if lock['commit']!=PIN or tree!=lock['tree']:raise GateFailure('Oracle lock/tree changed')
    data=subprocess.check_output(['git','-C',str(repository),'archive',PIN])
    with tarfile.open(fileobj=io.BytesIO(data))as archive:archive.extractall(destination,filter='data')

def binary():
    subprocess.run(['cargo','build','--locked','-p','nsl-cli','--bin','nsl-rs-runner'],cwd=ROOT/'rust',check=True)
    m=json.loads(subprocess.check_output(['cargo','metadata','--locked','--no-deps','--format-version','1'],cwd=ROOT/'rust'))
    return Path(m['target_directory'])/'debug'/('nsl-rs-runner.exe'if os.name=='nt'else'nsl-rs-runner')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--oracle-repository',type=Path,default=ROOT);p.add_argument('--output',type=Path);args=p.parse_args()
    manifest=json.loads(MANIFEST.read_bytes())
    example=ROOT/'rust/crates/nsl-cli/examples/runner'
    required=manifest_names((GENERATOR,GOLDEN,BASE,ROOT/'rust-transition/baseline/python-oracle-lock.json'),ROOT)
    required.update(manifest_names((example/name for name in ('host.json','job.json','result.json','skill.nsp','contracts.json','fixtures.json','trust.json')),ROOT))
    if set(manifest['files'])!=required:raise GateFailure('incomplete fingerprints')
    for path,expected in manifest['files'].items():
        if digest((ROOT/path).read_bytes())!=expected:raise GateFailure('fingerprint mismatch: '+path)
    summary=inventory(GOLDEN.read_bytes())
    if summary!=manifest['observations']:raise GateFailure('inventory changed')
    generated=[]
    for _ in range(2):
        with tempfile.TemporaryDirectory(prefix='nsl-r12-s02-oracle-')as d:
            dest=Path(d).resolve();export(args.oracle_repository.resolve(),dest)
            generated.append(subprocess.check_output([sys.executable,'-I','-B',str(GENERATOR),str(dest)]))
    if generated[0]!=generated[1]or generated[0]!=GOLDEN.read_bytes():raise GateFailure('independent Oracle bytes/hash differ')
    exe=binary();process_cases=0
    for line in GOLDEN.read_bytes().splitlines():
        row=json.loads(line)
        with tempfile.TemporaryDirectory(prefix='nsl-runner-host-')as d:
            d=Path(d)
            for name,data in row['assets_hex'].items():(d/name).write_bytes(bytes.fromhex(data))
            profile=d/'host.json';profile.write_bytes(canonical(row['profile']))
            out=subprocess.run([str(exe),'--host-profile',str(profile)],input=bytes.fromhex(row['job_hex']),capture_output=True,timeout=20)
            if row['rust_error']is None:
                if out.returncode!=0 or out.stderr or out.stdout!=bytes.fromhex(row['expected_result_hex']):raise GateFailure('executable Result mismatch: '+row['name'])
            elif out.returncode==0 or out.stdout or out.stderr!=f"nsl-rs-runner: {row['rust_error']}\n".encode():raise GateFailure('unsafe or unexpected failure frame: '+row['name'])
            if str(profile).encode()in out.stderr or b'SYNTHETIC_TEST_ONLY'in out.stderr:raise GateFailure('diagnostic leaked data')
            process_cases+=1
    subprocess.run(['cargo','test','--locked','-p','nsl-cli','--all-targets'],cwd=ROOT/'rust',check=True)
    report=dict(slice='R12-S02',status='PASS',oracle_commit=PIN,**summary,executable_process_cases=process_cases,independent_git_archives=2,identical_bytes_and_sha256=True,corpus_sha256=digest(generated[0]),cargo_lock_sha256=digest((ROOT/'rust/Cargo.lock').read_bytes()),mode='DEVELOPMENT_MOCK',protocol='one canonical Job / one admitted Result / one process')
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps(report,sort_keys=True))
if __name__=='__main__':
    try:main()
    except(GateFailure,subprocess.CalledProcessError,subprocess.TimeoutExpired,OSError,ValueError,KeyError)as e:print('R12-S02 runner gate failed: '+str(e),file=sys.stderr);raise SystemExit(1)
