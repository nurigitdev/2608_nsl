"""R12-S04 fixed Worker/progress differential gate with explicit binding denials."""
from __future__ import annotations
import argparse,hashlib,io,json,subprocess,sys,tarfile,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
FIXTURES=ROOT/'rust/crates/nsl-cli/tests/fixtures/worker'
PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
class GateFailure(Exception):pass
def digest(b):return hashlib.sha256(b).hexdigest()
def inventory(data):
    rows=[json.loads(l)for l in data.splitlines()]
    workers=[r for r in rows if r['kind']=='worker'];sinks=[r for r in rows if r['kind']=='sink']
    if len(rows)!=69 or len({r['name']for r in rows})!=69 or len(workers)!=58 or len(sinks)!=11:raise GateFailure('case identity/count changed')
    paths={'wrong-id':'$.resolved.skill_id','wrong-version':'$.resolved.skill_version','wrong-hash':'$.resolved.semantic_hash','result-execution':'$.result.execution_id','result-skill':'$.result.skill_id','result-version':'$.result.skill_version','result-hash':'$.result.semantic_hash','secret-result':'$.result'}
    for r in workers:
        inherited=r['mode']=='invalid-input'
        expected='R6-S07-ADMISSION'if inherited else'R12-S04-BINDING'if r['mode']in paths else None
        if r['approved_difference']!=expected or r['rust_path']!=paths.get(r['mode'])or r['rust_runtime_error']!=inherited:raise GateFailure('unapproved rejection waiver')
        if r['live_write_calls']!=0:raise GateFailure('live WRITE detected')
    for r in sinks:
        if r['approved_difference']!=('R12-S04-BINDING'if r['name']in('id-drift','version-drift')else None):raise GateFailure('unapproved sink waiver')
    return dict(case_count=69,worker_cases=58,sink_cases=11,ordinary_cases=49,approved_binding_rejections=18,inherited_input_rejections=2,live_write_calls=0)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--oracle-repository',type=Path,default=ROOT);p.add_argument('--output',type=Path);a=p.parse_args()
    m=json.loads((FIXTURES/'manifest.json').read_bytes());lock=ROOT/'rust-transition/baseline/python-oracle-lock.json'
    if set(m['files'])!={'generate_worker.py','oracle.jsonl','probe_identity.py','identity-observation.json','python-oracle-lock.json'}:raise GateFailure('incomplete fingerprints')
    for name,sha in m['files'].items():
        if digest((lock if name==lock.name else FIXTURES/name).read_bytes())!=sha:raise GateFailure('fingerprint mismatch: '+name)
    baseline=json.loads(lock.read_bytes());tree=subprocess.check_output(['git','-C',str(a.oracle_repository),'rev-parse',PIN+'^{tree}'],text=True).strip()
    if baseline['commit']!=PIN or baseline['tree']!=tree or m['oracle_commit']!=PIN:raise GateFailure('Oracle lock/tree changed')
    result=inventory((FIXTURES/'oracle.jsonl').read_bytes());generated=[];probes=[]
    for _ in range(2):
        with tempfile.TemporaryDirectory(prefix='nsl-worker-oracle-')as d:
            with tarfile.open(fileobj=io.BytesIO(subprocess.check_output(['git','-C',str(a.oracle_repository),'archive',PIN])))as t:t.extractall(d,filter='data')
            generated.append(subprocess.check_output([sys.executable,'-I','-B',str(FIXTURES/'generate_worker.py'),str(Path(d).resolve())],timeout=45))
            probes.append(subprocess.check_output([sys.executable,'-I','-B',str(FIXTURES/'probe_identity.py'),str(Path(d).resolve())],timeout=30))
    if generated[0]!=generated[1]or generated[0]!=(FIXTURES/'oracle.jsonl').read_bytes()or probes[0]!=probes[1]or probes[0]!=(FIXTURES/'identity-observation.json').read_bytes():raise GateFailure('independent original bytes/hash differ')
    subprocess.run(['cargo','test','--locked','-p','nsl-cli','--test','worker_oracle','--test','worker_boundaries','-p','nsl-integration','--test','progress_sink','--lib'],cwd=ROOT/'rust',check=True)
    report=dict(slice='R12-S04',status='PASS',oracle_commit=PIN,**result,independent_archives=2,identical_bytes_and_sha256=True,corpus_sha256=digest(generated[0]),original_identity_probe_sha256=digest(probes[0]),cargo_lock_sha256=digest((ROOT/'rust/Cargo.lock').read_bytes()),automatic_retries=0,scope='native Worker wrapper + verified resolver + bounded tenant-scoped progress ports; native Runtime adapter and host evidence policy')
    if a.output:a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps(report,sort_keys=True))
if __name__=='__main__':
    try:main()
    except(GateFailure,subprocess.CalledProcessError,subprocess.TimeoutExpired,OSError,ValueError,KeyError)as e:print('worker gate failed: '+str(e),file=sys.stderr);raise SystemExit(1)
