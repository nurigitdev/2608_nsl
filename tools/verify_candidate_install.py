"""PYH-S19 development/CI wheel installation; never targets a Platform environment."""
from __future__ import annotations

import argparse
from dataclasses import asdict
from email.parser import BytesParser
import hashlib
from importlib.metadata import distribution, version
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import venv
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.wheel_release import inspect_wheel, _validate_archive_paths

DEPENDENCIES = ('cryptography', 'PyNaCl', 'cffi', 'pycparser')
REVIEW = ROOT/'docs/security/python_hardening_s05_dependency_review.json'


class CandidateInstallError(ValueError):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def command(args, cwd, log):
    result = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, check=False)
    log.write_bytes(result.stdout + result.stderr)
    if result.returncode:
        raise CandidateInstallError(f'{log.name}: command failed with exit code {result.returncode}')
    return result.stdout


def dependency_payload(wheel, name, expected_version):
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        _validate_archive_paths(tuple(names))
        if len(set(names)) != len(names):
            raise CandidateInstallError('dependency wheel has duplicate paths')
        metadata, = [n for n in names if n.endswith('.dist-info/METADATA')]
        document = BytesParser().parsebytes(archive.read(metadata))
        normalize = lambda s: re.sub(r'[-_.]+', '-', s).lower()
        if normalize(document.get('Name', '')) != normalize(name) or document['Version'] != expected_version:
            raise CandidateInstallError('dependency wheel identity mismatch')
        payload = {p: digest(archive.read(p)) for p in names
                   if not p.endswith('/') and not p.split('/')[0].endswith('.dist-info')}
        if not payload:
            raise CandidateInstallError('dependency wheel payload is missing')
    baseline = distribution(name)
    for p, h in payload.items():
        if digest(Path(baseline.locate_file(p)).read_bytes()) != h:
            raise CandidateInstallError('downloaded dependency payload differs from qualified environment')
    return payload


# This child imports only installed distributions (-I) from outside the checkout.
INSTALLED_PROBE = r'''
from pathlib import Path
from importlib.metadata import distribution,version
import hashlib,json,sys
import nsl,nsl.api
from nsl.cli import main
spec=json.loads(Path(sys.argv[1]).read_text())
prefix=Path(sys.prefix).resolve()
for module in [nsl,nsl.api]:
 assert Path(module.__file__).resolve().is_relative_to(prefix)
assert nsl.__version__==nsl.api.__version__==spec['version']
dist=distribution('nex-skill-language')
assert dist.version==spec['version']
scripts=[e for e in dist.entry_points if e.group=='console_scripts']
assert len(scripts)==1 and scripts[0].name=='nsl' and scripts[0].value=='nsl.cli:main'
assert scripts[0].load() is main
for name,data in spec['distributions'].items():
 installed=distribution(name)
 assert installed.version==data['version']
 for p,h in data['payload_sha256'].items():
  path=Path(installed.locate_file(p)).resolve()
  assert path.is_relative_to(prefix)
  assert hashlib.sha256(path.read_bytes()).hexdigest()==h
print(json.dumps({'version':nsl.__version__,'metadata_version':dist.version,'nsl_module':str(Path(nsl.__file__).resolve()),'api_module':str(Path(nsl.api.__file__).resolve()),'prefix':str(prefix),'entry_point':'nsl=nsl.cli:main','dependency_versions':{n:version(n) for n in spec['distributions'] if n!='nex-skill-language'},'all_installed_payloads_equal_wheels':True},sort_keys=True))
'''


def verify(wheel, work_dir, source_sha, backend_evidence):
    inspection = inspect_wheel(wheel)
    if not re.fullmatch('[0-9a-f]{40}', source_sha):
        raise CandidateInstallError('source SHA must be 40 lowercase hexadecimal characters')
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    if source_sha != head:
        raise CandidateInstallError('source SHA does not match checkout HEAD')
    backend = json.loads(backend_evidence.read_text())
    review = json.loads(REVIEW.read_text())
    if backend['status'] != 'PASS' or backend['versions']['cryptography'] != '46.0.7' or backend['versions']['PyNaCl'] != '1.6.2':
        raise CandidateInstallError('qualified backend evidence is required')
    chosen, = [a for a in review['artifacts'] if a['filename'] == backend['wheel'] and a['sha256'] == backend['wheel_sha256']]
    versions = {name: version(name) for name in DEPENDENCIES}
    if versions != backend['versions']:
        raise CandidateInstallError('runtime dependency versions differ from quality evidence')
    dirty = subprocess.check_output(
        ['git','diff','--name-only',source_sha,'--','nsl','pyproject.toml','README.md',
         'tools/wheel_release.py','tools/verify_candidate_install.py'],cwd=ROOT,text=True
    )
    if dirty.strip():
        raise CandidateInstallError('candidate inputs differ from the source commit')
    tracked = subprocess.check_output(['git', 'ls-files', 'nsl'], cwd=ROOT, text=True).splitlines()
    with ZipFile(wheel) as archive:
        members = sorted(p for p in archive.namelist() if p.startswith('nsl/') and not p.endswith('/'))
        if members != sorted(tracked) or any(archive.read(p) != (ROOT/p).read_bytes() for p in tracked):
            raise CandidateInstallError('candidate wheel differs from checkout NSL sources')
        nsl_payload = {p: digest(archive.read(p)) for p in tracked}
    work_dir.mkdir(parents=True, exist_ok=False)
    wheelhouse = work_dir/'wheelhouse'
    wheelhouse.mkdir()
    requirements = [f'{n}=={v}' for n,v in versions.items() if n!='PyNaCl']
    requirements.append(chosen['url']+'#sha256='+chosen['sha256'])
    command([sys.executable,'-m','pip','download','--disable-pip-version-check','--only-binary=:all:','--no-deps','--dest',wheelhouse,*requirements], ROOT, work_dir/'download.log')
    runtime_wheels = sorted(wheelhouse.glob('*.whl'))
    if len(runtime_wheels) != len(DEPENDENCIES):
        raise CandidateInstallError('exactly four runtime dependency wheels are required')
    dependencies = {}
    for name,v in versions.items():
        normalized = name.lower().replace('-', '_')
        matching = [p for p in runtime_wheels if p.name.lower().startswith(normalized+'-')]
        if len(matching)!=1:
            raise CandidateInstallError('runtime wheel inventory mismatch')
        p=matching[0]
        if name=='PyNaCl' and digest(p.read_bytes()) != chosen['sha256']:
            raise CandidateInstallError('PyNaCl wheel is not the approved artifact')
        dependencies[name] = {'version':v,'wheel':p.name,'wheel_sha256':digest(p.read_bytes()),'payload_sha256':dependency_payload(p,name,v)}
    spec={'version':inspection.version,'distributions':{'nex-skill-language':{'version':inspection.version,'payload_sha256':nsl_payload},**dependencies}}
    spec_path=work_dir/'installed-payload-spec.json'
    spec_path.write_text(json.dumps(spec,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    env_dir=work_dir/'venv'
    venv.EnvBuilder(with_pip=True,system_site_packages=False).create(env_dir)
    python=env_dir/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    outside=work_dir/'outside-checkout'
    outside.mkdir()
    command([python,'-I','-m','pip','install','--disable-pip-version-check','--no-index','--no-deps',*runtime_wheels,wheel],outside,work_dir/'install.log')
    command([python,'-I','-m','pip','check'],outside,work_dir/'pip-check.log')
    probe=json.loads(command([python,'-I','-c',INSTALLED_PROBE,spec_path],outside,work_dir/'probe.log'))
    executable=env_dir/('Scripts/nsl.exe' if os.name=='nt' else 'bin/nsl')
    command([executable,'--help'],outside,work_dir/'entry-point.log')
    return {'schema_version':'1.0','slice':'PYH-S19','status':'PASS','source_sha':source_sha,'wheel':asdict(inspection),'installed':probe,'runtime_wheels':dependencies,'backend_evidence_sha256':digest(backend_evidence.read_bytes()),'backend_review_sha256':digest(REVIEW.read_bytes()),'nsl_payload_sha256':nsl_payload,'pip_check':'PASS','entry_point_help':'PASS','offline_install':True,'system_site_packages':False,'source_checkout_imported':False,'platform_installed':False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheel',required=True,type=Path)
    parser.add_argument('--work-dir',required=True,type=Path)
    parser.add_argument('--source-sha',required=True)
    parser.add_argument('--backend-evidence',type=Path,default=Path('test/crypto_backend_qualification.json'))
    parser.add_argument('--output',type=Path,default=Path('test/candidate-install.json'))
    args=parser.parse_args(argv)
    try:
        if args.output.exists():
            raise CandidateInstallError('candidate output already exists; use a new evidence path')
        report=verify(args.wheel.resolve(),args.work_dir.resolve(),args.source_sha,args.backend_evidence.resolve())
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({'status':'FAIL','error_type':type(error).__name__,'message':'candidate installation verification failed; inspect local development evidence'}),file=sys.stderr)
        return 1
    print(json.dumps({'status':'PASS','version':report['wheel']['version'],'wheel_sha256':report['wheel']['sha256'],'source_sha':args.source_sha}))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
