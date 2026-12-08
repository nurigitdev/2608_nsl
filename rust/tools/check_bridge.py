"""R12-S05 Python -> real Rust child smoke and R12 exit gate (no pytest)."""
from __future__ import annotations
import argparse,asyncio,hashlib,json,os,shutil,subprocess,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from bridge_harness import canonical,decode_result,run_child,run_bridge,strict_json
from check_runner import export,PIN,ROOT,GateFailure
F=ROOT/'rust/crates/nsl-cli/tests/fixtures/bridge'
sys.path.insert(0,str(ROOT))
from nsl.data_protection import ensure_no_credential_material as core_credential_screen

def ensure_no_credential_material(data):
    core_credential_screen(data,'bridge_result')

def digest(b):return hashlib.sha256(b).hexdigest()
def build(feature,destination):
    args=['cargo','build','--locked','-p','nsl-cli','--bin','nsl-rs-runner']
    if feature:args+=['--features','bridge-smoke']
    subprocess.run(args,cwd=ROOT/'rust',check=True)
    meta=json.loads(subprocess.check_output(['cargo','metadata','--locked','--no-deps','--format-version','1'],cwd=ROOT/'rust'))
    name='nsl-rs-runner.exe'if os.name=='nt'else'nsl-rs-runner'
    path=destination/('feature-'+name if feature else'default-'+name)
    shutil.copy2(Path(meta['target_directory'])/'debug'/name,path)
    return path

def invoke(exe,row,directory):
    for name,data in row['assets_hex'].items():(directory/name).write_bytes(bytes.fromhex(data))
    profile=directory/'host.json';profile.write_bytes(canonical(row['profile']))
    return asyncio.run(run_bridge([str(exe),'--host-profile',str(profile)],bytes.fromhex(row['job_hex']),ensure_no_credential_material))

def prior_reports(directory):
    reports={}
    for s,label in (('01','wire'),('02','runner'),('03','process'),('04','worker')):
        name=f'r12-s{s}-{label}-report.json';r=json.loads((directory/name).read_bytes())
        if r.get('status')!='PASS'or r.get('oracle_commit',r.get('oracle'))!=PIN or r.get('cargo_lock_sha256')!=digest((ROOT/'rust/Cargo.lock').read_bytes()):raise GateFailure('R12 prerequisite report failed: '+label)
        reports[label]=dict(status='PASS',report_sha256=digest((directory/name).read_bytes()))
    return reports

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--oracle-repository',type=Path,default=ROOT);p.add_argument('--prior-reports',type=Path,default=ROOT/'test');p.add_argument('--output',type=Path);a=p.parse_args()
    manifest=json.loads((F/'manifest.json').read_bytes())
    required={'generate_bridge.py','oracle.json','controlled.json','job.json','trust.json','skill.nsp','host.json'}
    if set(manifest['files'])!=required:raise GateFailure('bridge inventory changed')
    for name,h in manifest['files'].items():
        if digest((F/name).read_bytes())!=h:raise GateFailure('bridge fingerprint mismatch')
    generated=[]
    for _ in range(2):
        with tempfile.TemporaryDirectory(prefix='nsl-s05-oracle-')as t:
            archive=Path(t).resolve();export(a.oracle_repository.resolve(),archive)
            generated.append(subprocess.check_output([sys.executable,'-I','-B',str(F/'generate_bridge.py'),str(archive),'base']))
    if generated[0]!=generated[1]or generated[0]!=(F/'oracle.json').read_bytes():raise GateFailure('bridge Oracle bytes/hash changed')
    row=json.loads(generated[0]);expected=bytes.fromhex(row['expected_result_hex'])
    if row['mock_write_calls']!=1 or row['live_write_calls']!=0 or row['automatic_retry_allowed']:raise GateFailure('write smoke inventory changed')
    matches=0;ordinary=[]
    frozen=[json.loads(l)for l in(ROOT/'rust/crates/nsl-cli/tests/fixtures/runner-oracle.jsonl').read_bytes().splitlines()]
    for name in ('0.2-1-normal-False-INTERNAL-COMPLETE','0.2-1-check-fail-False-INTERNAL-COMPLETE','0.2-1-missing-case-False-INTERNAL-COMPLETE'):
        ordinary.append(next(r for r in frozen if r['name']==name))
    with tempfile.TemporaryDirectory(prefix='nsl-s05-native-')as t:
        tmp=Path(t);default=build(False,tmp);feature=build(True,tmp)
        for i,item in enumerate(ordinary):
            directory=tmp/str(i);directory.mkdir()
            for exe in (default,feature):
                observed=invoke(exe,item,directory)
                if observed.kind!='RECEIVED'or observed.cleanup_failed or observed.result!=bytes.fromhex(item['expected_result_hex']):raise GateFailure('READ process mismatch: '+item['name']+' / '+observed.kind)
                decoded=decode_result(observed.result,strict_json(bytes.fromhex(item['job_hex'])),ensure_no_credential_material)
                if i==1 and (decoded['runtime_result']['status']!='COMPLETED'or decoded['runtime_result']['validation']['status']!='HAS_FAIL'):raise GateFailure('CHECK semantics changed')
                matches+=1
        directory=tmp/'write';directory.mkdir()
        denied=invoke(default,row,directory)
        if denied.kind!='CHILD_FAILED'or denied.result is not None:raise GateFailure('default WRITE boundary weakened')
        observed=invoke(feature,row,directory)
        if observed.kind!='RECEIVED'or observed.cleanup_failed or observed.result!=expected:raise GateFailure('Controlled WRITE process mismatch')
        decode_result(observed.result,strict_json(bytes.fromhex(row['job_hex'])),ensure_no_credential_material);matches+=1
        # Changed host evidence/proof is rejected before any native provider exists.
        changed=json.loads((directory/'controlled.json').read_bytes());changed['proof']['payload_hash']='sha256:'+'f'*64
        (directory/'controlled.json').write_bytes(canonical(changed))
        bad=asyncio.run(run_child([str(feature),'--host-profile',str(directory/'host.json')],bytes.fromhex(row['job_hex'])))
        if bad.kind!='CHILD_FAILED'or bad.result is not None:raise GateFailure('mock proof allowlist weakened')
    subprocess.run([sys.executable,'-m','unittest','discover','-s',str(ROOT/'rust/tools'),'-p','test_bridge_harness.py'],check=True)
    subprocess.run(['cargo','test','--locked','-p','nsl-cli','--features','bridge-smoke','--test','bridge_smoke'],cwd=ROOT/'rust',check=True)
    prerequisites=prior_reports(a.prior_reports)
    report=dict(slice='R12-S05',status='PASS',r12_exit='PASS',oracle_commit=PIN,prerequisites=prerequisites,independent_archives=2,identical_bytes_and_sha256=True,corpus_sha256=digest(generated[0]),oracle_result_byte_matches=matches,controlled_write_mock_calls=1,write_requested_records=1,write_outcome_records=1,live_write_calls=0,automatic_write_retries=0,default_feature_disabled=True,public_wire_schema='1.0 unchanged',cargo_lock_sha256=digest((ROOT/'rust/Cargo.lock').read_bytes()),process_scope='single child; whole monotonic deadline plus bounded cleanup; no commit inference')
    if a.output:a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_bytes(json.dumps(report,indent=2).encode()+b'\n')
    print(json.dumps(report,sort_keys=True))
if __name__=='__main__':
    try:main()
    except(GateFailure,subprocess.CalledProcessError,OSError,ValueError,KeyError)as e:print('R12-S05 bridge gate failed: '+str(e),file=sys.stderr);raise SystemExit(1)
