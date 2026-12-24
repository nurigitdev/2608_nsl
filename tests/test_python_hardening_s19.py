"""Candidate packaging boundaries; live wheel installation runs after the quality gate."""
from __future__ import annotations

import json
import subprocess
import sys
from zipfile import ZipFile

import pytest

from tests.test_wheel_release import _wheel
from tools import verify_candidate_install as candidate


@pytest.mark.parametrize('source', ['', '0'*39, '0'*41, 'G'*40, '0'*39+'\n'])
def test_s19_invalid_source_identity_rejects_before_environment_creation(tmp_path, source):
    destination=tmp_path/'fresh'
    with pytest.raises(candidate.CandidateInstallError, match='source SHA'):
        candidate.verify(_wheel(tmp_path),destination,source,tmp_path/'missing.json')
    assert not destination.exists()


def test_s19_other_commit_cannot_label_the_candidate_environment(tmp_path):
    destination=tmp_path/'fresh'
    with pytest.raises(candidate.CandidateInstallError,match='checkout HEAD'):
        candidate.verify(_wheel(tmp_path),destination,'0'*40,tmp_path/'missing.json')
    assert not destination.exists()


@pytest.mark.parametrize('field,value', [('status','FAIL'), ('cryptography','46.0.6'), ('PyNaCl','1.6.1')])
def test_s19_unqualified_backend_cannot_start_download_or_install(tmp_path,field,value):
    backend={'status':'PASS','versions':{'cryptography':'46.0.7','PyNaCl':'1.6.2'}}
    if field=='status':backend[field]=value
    else:backend['versions'][field]=value
    evidence=tmp_path/'evidence.json';evidence.write_text(json.dumps(backend))
    head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=candidate.ROOT,text=True).strip()
    with pytest.raises(candidate.CandidateInstallError,match='backend evidence'):
        candidate.verify(_wheel(tmp_path),tmp_path/'fresh',head,evidence)
    assert not (tmp_path/'fresh').exists()


def dependency_wheel(tmp_path,*,name='cffi',version='2.1.1',payload=True,duplicate=False):
    path=tmp_path/'dependency.whl'
    with ZipFile(path,'w') as archive:
        archive.writestr('dependency.dist-info/METADATA',f'Name: {name}\nVersion: {version}\n\n')
        if payload:archive.writestr('cffi/__init__.py',b'qualified dependency payload')
        if duplicate:
            with pytest.warns(UserWarning,match='Duplicate'):
                archive.writestr('cffi/__init__.py',b'different payload')
    return path


@pytest.mark.parametrize('changes,message', [({'name':'unrelated'},'identity'),({'version':'0'},'identity'),({'payload':False},'payload is missing'),({'duplicate':True},'duplicate')])
def test_s19_dependency_identity_and_complete_unique_payload_are_required(tmp_path,changes,message):
    with pytest.raises(candidate.CandidateInstallError,match=message):
        candidate.dependency_payload(dependency_wheel(tmp_path,**changes),'cffi','2.1.1')


@pytest.mark.parametrize('actual', [b'qualified dependency payload',b'tampered dependency payload'])
def test_s19_downloaded_payload_must_equal_the_qualified_environment(tmp_path,actual,monkeypatch):
    installed=tmp_path/'installed';(installed/'cffi').mkdir(parents=True)
    (installed/'cffi/__init__.py').write_bytes(actual)
    class Distribution:
        def locate_file(self,path):return installed/path
    monkeypatch.setattr(candidate,'distribution',lambda _:Distribution())
    path=dependency_wheel(tmp_path)
    if actual.startswith(b'tampered'):
        with pytest.raises(candidate.CandidateInstallError,match='differs from qualified'):
            candidate.dependency_payload(path,'cffi','2.1.1')
    else:
        assert candidate.dependency_payload(path,'cffi','2.1.1')=={'cffi/__init__.py':candidate.digest(actual)}


@pytest.mark.parametrize('exit_code',[0,1,23])
def test_s19_failed_child_command_preserves_log_and_never_reports_success(tmp_path,exit_code):
    log=tmp_path/'child.log'
    args=[sys.executable,'-c',f'import sys;print("child evidence");sys.exit({exit_code})']
    if exit_code:
        with pytest.raises(candidate.CandidateInstallError,match='command failed'):
            candidate.command(args,tmp_path,log)
    else:
        assert b'child evidence' in candidate.command(args,tmp_path,log)
    assert b'child evidence' in log.read_bytes()


def test_s19_main_does_not_write_a_pass_record_when_verification_fails(tmp_path,monkeypatch,capsys):
    def fail(*args):raise candidate.CandidateInstallError('synthetic private detail')
    monkeypatch.setattr(candidate,'verify',fail)
    output=tmp_path/'candidate.json'
    code=candidate.main(['--wheel',str(tmp_path/'missing.whl'),'--work-dir',str(tmp_path/'fresh'),'--source-sha','0'*40,'--output',str(output)])
    captured=capsys.readouterr()
    assert code==1 and not output.exists() and not captured.out
    assert json.loads(captured.err)['status']=='FAIL'
    assert 'synthetic private detail' not in captured.err


def test_s19_success_record_is_written_only_from_verified_installation(tmp_path,monkeypatch):
    report={'status':'PASS','wheel':{'version':'0.3.0rc1','sha256':'f'*64},'source_sha':'a'*40}
    monkeypatch.setattr(candidate,'verify',lambda *args:report)
    output=tmp_path/'candidate.json'
    assert candidate.main(['--wheel',str(tmp_path/'candidate.whl'),'--work-dir',str(tmp_path/'fresh'),'--source-sha','a'*40,'--output',str(output)])==0
    assert json.loads(output.read_text())==report


def test_s19_existing_evidence_is_preserved_and_not_reported_as_a_new_success(tmp_path,monkeypatch,capsys):
    output=tmp_path/'previous.json';output.write_text('{"status":"PASS","source_sha":"previous"}')
    original=output.read_bytes()
    def unexpected(*args):pytest.fail('existing evidence must be rejected before installation')
    monkeypatch.setattr(candidate,'verify',unexpected)
    assert candidate.main(['--wheel',str(tmp_path/'candidate.whl'),'--work-dir',str(tmp_path/'fresh'),'--source-sha','a'*40,'--output',str(output)])==1
    captured=capsys.readouterr()
    assert not captured.out and json.loads(captured.err)['status']=='FAIL'
    assert output.read_bytes()==original


def test_s19_completed_slice_records_and_frozen_material_are_preserved():
    root=candidate.ROOT
    audit=json.loads((root/'docs/security/python_hardening_s19_prerequisite_review.json').read_text())
    assert len(audit['slice_evidence'])==18
    for row in audit['slice_evidence']:
        raw=(root/row['report']).read_bytes()
        assert candidate.digest(raw)==row['report_sha256']
        report=json.loads(raw)
        assert report['status']=='COMPLETE'
        assert report['source']['qualified_code_commit']==row['qualified_code_commit']==report['ci']['head_sha']
        assert report['ci']['conclusion']=='success'
    for path,h in audit['preserved_sha256'].items():
        assert candidate.digest((root/path).read_bytes())==h
    # The Platform hold document is local ignored material, absent from a clean CI checkout.
    # Its committed digest/state is pinned; the local collector also checks its actual bytes.
    previous=json.loads((root/'docs/security/python_hardening_s18_verification.json').read_text())
    assert audit['operating_hold_decision']==previous['scope']['operating_hold_decision']
    assert audit['operating_status']=={'r15_s02':'INCOMPLETE','r15_s03':'OPERATING_ACCEPTANCE_DEFERRED','r15_s04':'NOT_READY'}


def test_s19_distribution_identity_is_the_only_nsl_source_change_since_s18():
    root=candidate.ROOT
    old=json.loads((root/'docs/security/python_hardening_s18_verification.json').read_text())
    def same_source(path, expected):
        raw=(root/path).read_bytes()
        if candidate.digest(raw)==expected:
            return True
        canonical=raw.replace(b'\r\n',b'\n')
        return raw==canonical.replace(b'\n',b'\r\n') and candidate.digest(canonical)==expected
    changed={p for p,h in old['source']['nsl_file_sha256'].items() if not same_source(p,h)}
    assert changed=={'nsl/_version.py'}

