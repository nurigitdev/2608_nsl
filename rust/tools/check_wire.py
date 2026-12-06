"""R12-S01 live wire gate: two frozen archives and native codec/security tests."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PIN = '28a949ec96581cbdc52c8133527b23bb5b72ee0a'
FIXTURES = ROOT / 'rust/crates/nsl-integration/tests/fixtures'
GENERATOR = FIXTURES / 'generate_wire.py'
GOLDEN = FIXTURES / 'wire-oracle.jsonl'
MANIFEST = FIXTURES / 'wire-manifest.json'
APPROVED = {f'approved-{field}' for field in ('execution_id','skill_id','skill_version','semantic_hash','output-value','output-nested','field-name','provenance','redacted-key')} | {f'approved-error-{field}' for field in ('code','category','message','node_id','detail_code')} | {f'approved-check-{field}' for field in ('check_id','severity','message','condition_node_id','reason_code')} | {'runtime-0.1-True','runtime-0.2-True'}


class GateFailure(Exception):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inventory(data):
    rows = [json.loads(line) for line in data.splitlines()]
    counts = dict(sorted(Counter(r['kind'] for r in rows).items()))
    approved = {r['name'] for r in rows if r.get('rust_rejection_path') is not None}
    if len({(r['kind'],r['name']) for r in rows}) != len(rows):
        raise GateFailure('duplicate case')
    if approved != APPROVED:
        raise GateFailure('approved difference inventory changed')
    for r in rows:
        if r.get('rust_rejection_path') is not None and (r['kind'] != 'result' or r['expected']['ok'] is not True):
            raise GateFailure('Oracle acceptance must remain separate from native rejection')
        if 'live_write_calls' in r and r['live_write_calls'] != 0:
            raise GateFailure('live WRITE detected')
    return dict(case_count=len(rows),case_counts=counts,approved_result_rejections=len(approved))


def export(repository,destination):
    lock=json.loads((ROOT/'rust-transition/baseline/python-oracle-lock.json').read_bytes())
    tree=subprocess.check_output(['git','-C',str(repository),'rev-parse',PIN+'^{tree}'],text=True).strip()
    if lock['commit'] != PIN or tree != lock['tree']:
        raise GateFailure('immutable Oracle lock/tree changed')
    data=subprocess.check_output(['git','-C',str(repository),'archive',PIN])
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(destination,filter='data')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--oracle-repository',type=Path,default=ROOT)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    manifest=json.loads(MANIFEST.read_bytes())
    if set(manifest['files']) != {GENERATOR.name,GOLDEN.name,'probe_result_wire.py','result-wire-finding.json'}:
        raise GateFailure('incomplete fingerprints')
    for name,expected in manifest['files'].items():
        if digest((FIXTURES/name).read_bytes()) != expected:
            raise GateFailure('fingerprint mismatch: '+name)
    if digest((ROOT/'rust-transition/baseline/python-oracle-lock.json').read_bytes()) != manifest['oracle_lock_sha256']:
        raise GateFailure('Oracle lock fingerprint changed')
    summary=inventory(GOLDEN.read_bytes())
    if summary != manifest['observations']:
        raise GateFailure('case inventory changed')
    generated=[]
    findings=[]
    for _ in range(2):
        with tempfile.TemporaryDirectory(prefix='nsl-r12-s01-') as directory:
            destination=Path(directory).resolve()
            export(args.oracle_repository.resolve(),destination)
            generated.append(subprocess.check_output([sys.executable,'-I','-B',str(GENERATOR),str(destination)]))
            findings.append(subprocess.check_output([sys.executable,'-I','-B',str(FIXTURES/'probe_result_wire.py'),str(destination)]))
    if generated[0] != generated[1] or generated[0] != GOLDEN.read_bytes():
        raise GateFailure('independent Oracle bytes/hash differ')
    if findings[0] != findings[1] or findings[0] != (FIXTURES/'result-wire-finding.json').read_bytes():
        raise GateFailure('original result credential reproduction changed')
    subprocess.run(['cargo','test','--locked','-p','nsl-integration','--all-targets'],cwd=ROOT/'rust',check=True)
    subprocess.run(['cargo','test','--locked','--doc','-p','nsl-integration'],cwd=ROOT/'rust',check=True)
    report=dict(slice='R12-S01',status='PASS',oracle_commit=PIN,**summary,
                independent_git_archives=2,identical_bytes_and_sha256=True,
                corpus_sha256=digest(generated[0]),original_reproduction_sha256=digest(findings[0]),cargo_lock_sha256=digest((ROOT/'rust/Cargo.lock').read_bytes()),
                scope='Job/Result/Progress wire codec; approved result-wide credential admission; no runner or worker')
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps(report,sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except (GateFailure,subprocess.CalledProcessError,OSError,ValueError,KeyError) as error:
        print('R12-S01 wire gate failed: '+str(error),file=sys.stderr)
        raise SystemExit(1)
