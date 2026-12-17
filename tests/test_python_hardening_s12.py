"""PYH-S12: complete evidence binding before put, after load and before readiness."""
from __future__ import annotations

from contextlib import redirect_stdout
from dataclasses import replace
from datetime import timedelta
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

import pytest

from nsl.core import ApprovalDecision, CommitState, DataClassification, VerificationStatus
from nsl.write_replay import (WriteReplayError, WriteReplayEvidenceComposer, WriteReplayEvidenceLoader,
                              RehydratedWriteReplayEvidence, WriteReplaySnapshotRecord, WriteReplayEvidenceKind,
                              ProtectedWriteReplayBundle)
from nsl.write_replay_execution import (ReplayWriteSession, ReplaySideEffectError,
                                        RecordedWriteReplayExecutor, ReplayControlEvidenceProvider)
from tests import test_v0_2_write_replay_evidence as m

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'rust/crates/nsl-replay/tests/fixtures'
ORACLE = [json.loads(line) for line in (FIXTURES/'write-replay-oracle.jsonl').read_text().splitlines()]
# Run the preserved generator as-is with the selected current Python modules.
out = StringIO()
with patch.object(sys, 'argv', [str(FIXTURES/'generate_write_replay.py'), str(ROOT)]), patch.object(sys, 'path', list(sys.path)), redirect_stdout(out):
    runpy.run_path(str(FIXTURES/'generate_write_replay.py'))
CURRENT = [json.loads(line) for line in out.getvalue().splitlines()]


@pytest.mark.parametrize('index', range(111))
def test_fixed_oracle_rows_preserve_102_cases_and_reject_nine_bindings_before_storage(index):
    prior, actual = ORACLE[index], CURRENT[index]
    assert {k:v for k,v in actual.items() if k not in {'expected','kind'}} == {k:v for k,v in prior.items() if k not in {'expected','kind'}}
    if prior['kind'] == 'approved-binding':
        assert actual['kind'] == 'binding-reject'
        observed = actual['expected']
        assert not observed['compose_accepted']
        assert observed['error']['class'] == 'WriteReplayError'
        assert prior['rust_rejection_path'] in observed['error']['message']
        assert observed['snapshot_count'] == observed['seal_calls'] == 0
        assert observed['live_write_provider_calls'] == 0
    else:
        assert actual == prior


def fields(state=CommitState.COMMITTED, status=VerificationStatus.VERIFIED):
    verification = m._verification(status, reason_code='UNCONFIRMED' if status in {VerificationStatus.UNKNOWN, VerificationStatus.FAILED} else None)
    return dict(approval=m._approval(), write_request=m._write_request(), commit_outcome=m._commit(state),
                verification_outcome=verification if state is CommitState.COMMITTED else None)


def change(field):
    return 'idem:sha256:'+'9'*64 if field=='idempotency_key' else 'sha256:'+'9'*64 if field.endswith('hash') else 'other-'+field


IDENTIFIERS = tuple(m._outcome_identity().__dataclass_fields__)


@pytest.mark.parametrize('state', list(CommitState))
@pytest.mark.parametrize('field', IDENTIFIERS)
def test_all_commit_identity_fields_reject_before_any_protection_or_snapshot_put(state, field):
    protector, store, composer, _ = m._components()
    values = fields(state)
    outcome = values['commit_outcome']
    values['commit_outcome'] = replace(outcome, identity=replace(outcome.identity, **{field:change(field)}))
    with pytest.raises(WriteReplayError, match='identity mismatch') as caught:
        composer.compose(m._identity(), **values)
    assert store._counter == 0 and store._items == {} and protector.seal_calls == []
    assert 'other-' not in str(caught.value)


@pytest.mark.parametrize('status', list(VerificationStatus))
@pytest.mark.parametrize('field', IDENTIFIERS)
def test_verification_matches_every_commit_identifier_even_for_not_requested(status, field):
    protector, store, composer, _ = m._components()
    values = fields(status=status)
    verified = values['verification_outcome']
    values['verification_outcome'] = replace(verified, identity=replace(verified.identity, **{field:change(field)}))
    with pytest.raises(WriteReplayError, match='identity mismatch'):
        composer.compose(m._identity(), **values)
    assert store._counter == 0 and store._items == {} and protector.seal_calls == []


@pytest.mark.parametrize('status', list(VerificationStatus))
@pytest.mark.parametrize('target', ['verification', 'commit', 'missing-commit'])
def test_business_reference_is_bound_for_all_four_verification_states(status, target):
    protector, store, composer, _ = m._components()
    values = fields(status=status)
    key = 'verification_outcome' if target=='verification' else 'commit_outcome'
    values[key] = replace(values[key], business_reference=None if target=='missing-commit' else 'DRAFT-FOREIGN')
    with pytest.raises(WriteReplayError, match=r'\$\.verification_outcome.business_reference'):
        composer.compose(m._identity(), **values)
    assert store._counter == 0 and not store._items and not protector.seal_calls


@pytest.mark.parametrize('field', ['execution_id','contract_hash','precondition_evidence_id','requested_at'])
def test_request_record_hash_binds_remaining_execution_contract_and_time_metadata(field):
    _, store, composer, _ = m._components()
    values = fields()
    value = m.NOW+timedelta(microseconds=1) if field=='requested_at' else change(field)
    values['write_request'] = replace(values['write_request'], **{field:value})
    with pytest.raises(WriteReplayError):
        composer.compose(m._identity(), **values)
    assert store._counter == 0 and not store._items


def raw_bundle(store, identity, values):
    records=[]
    for kind, key in zip(WriteReplayEvidenceKind, ['approval','write_request','commit_outcome','verification_outcome'], strict=True):
        value=values[key]
        if value is not None:
            ref=store.put(identity.tenant_id,value,DataClassification.CONFIDENTIAL,30)
            records.append(WriteReplaySnapshotRecord.create(len(records)+1,kind,identity,ref))
    return ProtectedWriteReplayBundle.create(identity,tuple(records))


@pytest.mark.parametrize('target', ['commit_outcome','verification_outcome'])
@pytest.mark.parametrize('field', IDENTIFIERS)
def test_loading_hash_consistent_legacy_snapshots_rejects_all_foreign_identifiers(target, field):
    _, store, _, loader = m._components()
    values=fields();obj=values[target]
    values[target]=replace(obj,identity=replace(obj.identity,**{field:change(field)}))
    # Legitimate per-snapshot hashes and a recomputed manifest cannot replace links.
    bundle=raw_bundle(store,m._identity(),values)
    before=store._counter, tuple(store._items)
    with pytest.raises(WriteReplayError):
        loader.load(bundle,m.build_principal(tenant_id='tenant-a'))
    with pytest.raises(WriteReplayError):
        ReplayWriteSession.open(bundle,loader,m.build_principal(tenant_id='tenant-a'))
    assert (store._counter,tuple(store._items))==before


@pytest.mark.parametrize('status', list(VerificationStatus))
def test_loading_rejects_foreign_business_reference_with_valid_snapshot_hashes(status):
    _, store, _, loader=m._components()
    values=fields(status=status)
    values['verification_outcome']=replace(values['verification_outcome'],business_reference='FOREIGN-BUSINESS')
    bundle=raw_bundle(store,m._identity(),values)
    with pytest.raises(WriteReplayError, match=r'\$\.verification_outcome.business_reference'):
        loader.load(bundle,m.build_principal(tenant_id='tenant-a'))


@pytest.fixture
def loaded():
    _, store, loader, bundle=m._committed_bundle()
    return store, loader, bundle, loader.load(bundle,m.build_principal(tenant_id='tenant-a'))


@pytest.mark.parametrize('factory',[ReplayWriteSession,ReplayControlEvidenceProvider,RecordedWriteReplayExecutor])
@pytest.mark.parametrize('field', IDENTIFIERS)
def test_ready_factories_revalidate_mutated_loaded_verification_before_exposing_it(loaded, factory, field):
    store, _, _, evidence=loaded
    verification=replace(evidence.verification_outcome,identity=replace(evidence.verification_outcome.identity,**{field:change(field)}))
    changed=replace(evidence,verification_outcome=verification)
    before=store._counter
    with pytest.raises(ReplaySideEffectError):
        factory(changed)
    assert store._counter==before


@pytest.mark.parametrize('field', ['tenant_id','execution_id','business_operation_id','skill_semantic_hash','approval_request_id','payload_hash','write_intent_hash'])
def test_loaded_source_anchor_survives_dataclass_replace_and_binds_approval(loaded, field):
    _, _, _, evidence=loaded
    changed=replace(evidence,approval=replace(evidence.approval,**{field:change(field)}))
    assert changed._source_identity is evidence._source_identity
    with pytest.raises(ReplaySideEffectError):
        ReplayWriteSession(changed)


@pytest.mark.parametrize('value',[None,object()])
def test_loaded_nested_identity_types_reject_without_attribute_error(loaded,value):
    _, _, _, evidence=loaded
    changed=replace(evidence.commit_outcome)
    object.__setattr__(changed,'identity',value)
    with pytest.raises(TypeError,match='WriteOutcomeIdentity'):
        ReplayWriteSession(replace(evidence,commit_outcome=changed))


@pytest.mark.parametrize('bad', ['missing-request','request-type','approval-type','rejected-with-write','foreign-reference','source-type'])
def test_direct_unanchored_evidence_is_still_validated(bad):
    values=fields()
    if bad=='missing-request':values['write_request']=None
    elif bad=='request-type':values['write_request']=object()
    elif bad=='approval-type':values['approval']=object()
    elif bad=='rejected-with-write':values['approval']=m._approval(ApprovalDecision.REJECTED)
    elif bad=='foreign-reference':values['verification_outcome']=replace(values['verification_outcome'],business_reference='FOREIGN')
    evidence=RehydratedWriteReplayEvidence(**values)
    if bad=='source-type':evidence=replace(evidence,_source_identity=object())
    with pytest.raises((ReplaySideEffectError,TypeError)):
        ReplayWriteSession(evidence)


def test_unanchored_rejected_and_complete_recorded_chains_keep_legacy_constructor():
    rejected=RehydratedWriteReplayEvidence(m._approval(ApprovalDecision.REJECTED),None,None,None)
    session=ReplayWriteSession(rejected);session.assert_complete()
    assert session.write_call_count==0 and session.verification() is None
    complete=RehydratedWriteReplayEvidence(**fields())
    session=ReplayWriteSession(complete)
    assert session.verification()==complete.verification_outcome and session.write_call_count==0


@pytest.mark.parametrize('anchored',[True,False])
def test_session_open_compares_replacement_loader_result_to_original_bundle(loaded, anchored):
    store, _, bundle, evidence=loaded
    changed=replace(evidence,approval=replace(evidence.approval,skill_semantic_hash='sha256:'+'9'*64),
                    _source_identity=replace(evidence._source_identity,skill_semantic_hash='sha256:'+'9'*64) if anchored else None)
    class Loader(WriteReplayEvidenceLoader):
        def load(self,bundle,principal):return changed
    with pytest.raises(ReplaySideEffectError):
        ReplayWriteSession.open(bundle,Loader(store),m.build_principal(tenant_id='tenant-a'))


def test_session_checks_current_access_before_and_after_loader_callback(loaded):
    store, _, bundle, evidence=loaded
    class Loader(WriteReplayEvidenceLoader):
        calls=0
        def load(self,bundle,principal):
            self.calls+=1
            object.__setattr__(principal,'scopes',frozenset())
            return evidence
    loader=Loader(store)
    principal=m.build_principal(tenant_id='tenant-a')
    with pytest.raises(PermissionError,match='nsl:replay:read'):
        ReplayWriteSession.open(bundle,loader,principal)
    assert loader.calls==1
    with pytest.raises(PermissionError,match='nsl:replay:read'):
        ReplayWriteSession.open(bundle,loader,principal)
    assert loader.calls==1


def test_session_open_rechecks_loader_result_type(loaded):
    store, _, bundle, _=loaded
    class Loader(WriteReplayEvidenceLoader):
        def load(self,bundle,principal):return object()
    with pytest.raises(TypeError,match='RehydratedWriteReplayEvidence'):
        ReplayWriteSession.open(bundle,Loader(store),m.build_principal(tenant_id='tenant-a'))
