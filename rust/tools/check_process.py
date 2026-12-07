"""R12-S03: frozen isolation classifications and bounded native deadline gates."""
from __future__ import annotations
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT=Path(__file__).resolve().parents[2]
FIXTURES=ROOT/'rust/crates/nsl-integration/tests/fixtures/process'
PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
class GateFailure(Exception):pass
def digest(b):return hashlib.sha256(b).hexdigest()
def inventory(data):
    rows=[json.loads(line)for line in data.splitlines()]
    counts={k:sum(r['kind']==k for r in rows)for k in ('frame','spawn','config')}
    if len({r['name']for r in rows})!=56 or len(rows)!=56 or counts!={'frame':40,'spawn':6,'config':10}:raise GateFailure('case identity/count changed')
    if {r['name']for r in rows if r['kind']=='spawn'}!={'spawn-'+n for n in ('completed','target','crashed','timeout','invalid','oversize')}:raise GateFailure('missing process category')
    for r in rows:
        if r['kind']=='spawn'and(r['live_write_calls']or r['automatic_retries']):raise GateFailure('side effect or retry')
        if 'expected'not in r:continue
        e=r['expected']
        if e['status']not in ('COMPLETED','TARGET_ERROR','CRASHED','TIMED_OUT','PROTOCOL_ERROR'):raise GateFailure('unknown status')
        if e['status']=='COMPLETED':
            if e['payload_hex']is None or e['exit_code']!=0 or e['error_code']is not None:raise GateFailure('invalid completion')
        elif e['payload_hex']is not None or e['error_code']not in ('ISOLATED_RUNTIME_TARGET_ERROR','ISOLATED_RUNTIME_CRASH','ISOLATED_RUNTIME_TIMEOUT','ISOLATED_RUNTIME_PROTOCOL_ERROR'):raise GateFailure('unsafe failure')
    return counts
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--oracle-repository',type=Path,default=ROOT);p.add_argument('--output',type=Path);args=p.parse_args()
    m=json.loads((FIXTURES/'manifest.json').read_bytes());lock=ROOT/'rust-transition/baseline/python-oracle-lock.json'
    expected={'oracle.jsonl','generate_process.py','probe_deadline.py','deadline-observation-1.json','deadline-observation-2.json','python-oracle-lock.json'}
    if set(m['files'])!=expected:raise GateFailure('incomplete inventory')
    for name,sha in m['files'].items():
        if digest((lock if name==lock.name else FIXTURES/name).read_bytes())!=sha:raise GateFailure('fingerprint mismatch: '+name)
    data=(FIXTURES/'oracle.jsonl').read_bytes();counts=inventory(data)
    baseline=json.loads(lock.read_bytes());tree=subprocess.check_output(['git','-C',str(args.oracle_repository),'rev-parse',PIN+'^{tree}'],text=True).strip()
    if baseline['commit']!=PIN or baseline['tree']!=tree or m['oracle_commit']!=PIN:raise GateFailure('Oracle lock/tree changed')
    generated=[]
    for _ in range(2):
        with tempfile.TemporaryDirectory(prefix='nsl-process-oracle-')as d:
            with tarfile.open(fileobj=io.BytesIO(subprocess.check_output(['git','-C',str(args.oracle_repository),'archive',PIN])))as a:a.extractall(d,filter='data')
            generated.append(subprocess.check_output([sys.executable,'-I','-B',str(FIXTURES/'generate_process.py'),str(Path(d).resolve())],timeout=45))
    if generated[0]!=generated[1]or generated[0]!=data:raise GateFailure('independent observation bytes/hash differ')
    subprocess.run(['cargo','test','--locked','-p','nsl-integration','--test','process_classification','--test','process_oracle','-p','nsl-cli','--test','process_deadline'],cwd=ROOT/'rust',check=True)
    report=dict(slice='R12-S03',status='PASS',oracle_commit=PIN,case_count=56,case_counts=counts,independent_archives=2,identical_bytes_and_sha256=True,corpus_sha256=digest(data),cargo_lock_sha256=digest((ROOT/'rust/Cargo.lock').read_bytes()),approved_difference='end-to-end deadline; no payload on late exit',automatic_retries=0,live_write_calls=0,scope='transport-independent classifier + cooperative host process session; OS adapter obligations remain explicit')
    if args.output:args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps(report,sort_keys=True))
if __name__=='__main__':
    try:main()
    except(GateFailure,subprocess.CalledProcessError,subprocess.TimeoutExpired,OSError,ValueError,KeyError)as e:print('process gate failed: '+str(e),file=sys.stderr);raise SystemExit(1)
