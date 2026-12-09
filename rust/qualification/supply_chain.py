"""R13-S04 frozen dependency/advisory review and compiler-enforced unsafe guard."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
import tomllib

ROOT=Path(__file__).resolve().parents[2]
ADVISORY_COMMIT="35cac1c5054654c38bccc4e77818412dd03f1f3d"

class ReviewFailure(Exception): pass

def digest(raw): return hashlib.sha256(raw).hexdigest()
def version(text):
    if not re.fullmatch(r"\d+(?:\.\d+){0,2}",text):raise ReviewFailure("unsupported nonstable version")
    parts=tuple(map(int,text.split('.')))
    return parts+(0,)*(3-len(parts))

def matches(locked,requirement):
    current=version(locked)
    for clause in requirement.split(','):
        m=re.fullmatch(r"\s*(>=|<=|>|<|=|\^)\s*(\d+(?:\.\d+){0,2})\s*",clause)
        if not m:raise ReviewFailure("unsupported advisory range; explicit review required")
        op,text=m.groups();target=version(text)
        if op!='>=' and len(text.split('.'))!=3:raise ReviewFailure("unsupported partial advisory range")
        if op=='^':
            major,minor,patch=target
            upper=(major+1,0,0) if major else ((0,minor+1,0) if minor else (0,0,patch+1))
            ok=target<=current<upper
        else:ok={'>=':current>=target,'<=':current<=target,'>':current>target,'<':current<target,'=':current==target}[op]
        if not ok:return False
    return True

def lock_inventory(path):
    result={}
    for row in tomllib.loads(path.read_text())['package']:
        if 'source' not in row:continue
        key=row['name'],row['version']
        if key in result:raise ReviewFailure("duplicate locked external package")
        if row['source']!='registry+https://github.com/rust-lang/crates.io-index' or not re.fullmatch(r'[a-f0-9]{64}',row['checksum']):
            raise ReviewFailure("unreviewed package source/checksum")
        result[key]={'source':row['source'],'checksum':row['checksum']}
    return result

def advisory_review(database,packages):
    head=subprocess.check_output(['git','-C',str(database),'rev-parse','HEAD'],text=True).strip()
    if head!=ADVISORY_COMMIT:raise ReviewFailure("advisory snapshot changed")
    # Read the pinned tree and blobs, never checkout bytes. Windows may convert
    # LF to CRLF; dirty, missing or untracked files must not change the review.
    listing=subprocess.check_output(['git','-C',str(database),'ls-tree','-r','-z','--name-only',ADVISORY_COMMIT,'--','crates/'])
    paths=sorted(PurePosixPath(p.decode('utf-8')) for p in listing.split(b'\0') if p)
    records=[]
    for name,locked in sorted(packages):
        for path in paths:
            if path.parent!=PurePosixPath('crates',name) or not path.match('RUSTSEC-*.md'):continue
            raw=subprocess.check_output(['git','-C',str(database),'cat-file','blob',ADVISORY_COMMIT+':'+path.as_posix()]);text=raw.decode('utf-8')
            if not text.startswith('```toml\n'):raise ReviewFailure("invalid advisory envelope")
            value=tomllib.loads(text.split('```toml\n',1)[1].split('```',1)[0]);advisory=value['advisory']
            if advisory['package']!=name or advisory['id']!=path.stem:raise ReviewFailure("advisory identity mismatch")
            ranges=value.get('versions',{});safe=any(matches(locked,r)for r in ranges.get('patched',[])+ranges.get('unaffected',[]))
            withdrawn=advisory.get('withdrawn')
            if not safe and withdrawn is None:raise ReviewFailure('affected locked package: '+advisory['id'])
            records.append(dict(id=advisory['id'],package=name,version=locked,sha256=digest(raw),ranges=ranges,
                                informational=advisory.get('informational'),withdrawn=str(withdrawn)if withdrawn else None,not_affected=safe))
    return records

def unsafe_controls():
    controls={
        'safe':'pub fn marker() -> i32 { 1 }',
        'unsafe-function':'pub unsafe fn marker() {}',
        'unsafe-block':'pub fn marker() -> i32 { unsafe { 1 } }',
        'allow-cannot-override':'#[allow(unsafe_code)] pub unsafe fn marker() {}',
    }
    result={}
    with tempfile.TemporaryDirectory(prefix='nsl-r13-s04-unsafe-')as t:
        base=Path(t)
        for label,code in controls.items():
            source=base/'control.rs';source.write_text(code)
            run=subprocess.run(['rustc','+1.99.1','--edition=2024','--crate-type=lib','--forbid=unsafe_code',str(source),'-o',str(base/'control.rlib')],cwd=ROOT/'rust',capture_output=True,timeout=30)
            if label=='safe':
                if run.returncode:raise ReviewFailure("safe compiler control failed")
            elif run.returncode==0 or not any(token in run.stderr for token in (b'unsafe_code',b'unsafe-code')):
                raise ReviewFailure("unsafe compiler control did not fail for the expected lint")
            result[label]={'status':'PASS','compiler_exit':run.returncode,'stderr_sha256':digest(run.stderr)}
    return result

def metadata(manifest):
    return json.loads(subprocess.check_output(['cargo','+1.99.1','metadata','--locked','--offline','--all-features','--format-version','1','--manifest-path',str(manifest)],cwd=ROOT/'rust'))

def review(database):
    prod=lock_inventory(ROOT/'rust/Cargo.lock');test=lock_inventory(ROOT/'rust/qualification/Cargo.lock')
    if len(prod)!=55 or prod!=test:raise ReviewFailure("external lock inventory changed")
    data=[metadata(ROOT/'rust/Cargo.toml'),metadata(ROOT/'rust/qualification/Cargo.toml')]
    packages=[];feature_sets=[]
    for index,meta in enumerate(data):
        ids={p['id']:p for p in meta['packages']};features={}
        for node in meta['resolve']['nodes']:
            p=ids[node['id']]
            if p['source'] is None:
                path=Path(p['manifest_path']).resolve()
                if not(path.is_relative_to(ROOT/'rust/crates')or path==ROOT/'rust/qualification/Cargo.toml'):
                    raise ReviewFailure("unreviewed path dependency")
                continue
            key=p['name'],p['version']
            if key not in prod:raise ReviewFailure("metadata/lock identity mismatch")
            features[key]=sorted(node['features'])
            if index==0:
                if not p['license'] or not p['repository']:raise ReviewFailure("dependency license/provenance missing")
                packages.append(dict(name=p['name'],version=p['version'],license=p['license'],repository=p['repository'],features=features[key],**prod[key]))
        feature_sets.append(features)
    if feature_sets[0]!=feature_sets[1]:raise ReviewFailure("external feature set differs between production tests and qualification")
    config=tomllib.loads((ROOT/'rust/qualification/Cargo.toml').read_text())
    if config['lints']['rust']['unsafe_code']!='forbid':raise ReviewFailure("qualification unsafe policy changed")
    subprocess.run([sys.executable,'-I','-B',str(ROOT/'rust/tools/check_architecture.py')],cwd=ROOT/'rust',check=True)
    return dict(slice='R13-S04',phase='dependency-and-unsafe',status='PASS',advisory_commit=ADVISORY_COMMIT,
                production_lock_sha256=digest((ROOT/'rust/Cargo.lock').read_bytes()),
                qualification_lock_sha256=digest((ROOT/'rust/qualification/Cargo.lock').read_bytes()),
                external_packages=sorted(packages,key=lambda p:p['name']),new_external_packages=[],external_features_unchanged=True,
                advisory_records=advisory_review(database,prod),unsafe_controls=unsafe_controls(),architecture='PASS')

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--advisory-database',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    try:
        result=review(args.advisory_database.resolve());args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps({'status':'PASS','external_packages':len(result['external_packages']),'advisories':len(result['advisory_records']),'unsafe_controls':len(result['unsafe_controls'])}))
    except(ReviewFailure,OSError,KeyError,ValueError,subprocess.SubprocessError)as error:
        print('R13-S04 dependency/unsafe gate failed: '+str(error));raise SystemExit(1)
