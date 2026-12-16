"""PYH-S10: fixed model/hash vectors and an explicit current-host bridge."""
from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import fields, is_dataclass, replace
from datetime import datetime, timedelta, UTC
import json
from pathlib import Path

import pytest

from nsl.core import CommitState, VerificationStatus, TypeRef, ValueEnvelope, ToolCapability, STRING, DataClassification, PreWriteEligibility
from nsl.ir import canonical_json, encode_value
from nsl.tools import PostWriteVerification, OperationKind
from nsl.validation import WriteGuardDecision
from nsl.verification import PostWriteVerifier, VerificationRequest, VerificationObservation, VerificationResult, VerificationError
from nsl.write_execution import WriteOutcomeIdentity, WriteCommitted, WriteNotCommitted, WriteAttemptRecord, WriteExecutionCoordinator, WriteOutcomeCoordinator
from tests import test_v0_2_write_execution as write_models
from tests import test_v0_2_post_write_verification as models

FIXTURES = Path(__file__).resolve().parents[1] / 'rust/crates/nsl-write/tests/fixtures'
w = vars(write_models)


def rows(mode):
    return [line.split('\t') for line in (FIXTURES / f'verification-{mode}-oracle.tsv').read_text().splitlines()[1:]]


def thaw(value):
    if isinstance(value, Mapping):
        return {key: thaw(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [thaw(item) for item in value]
    return value


def plain(value):
    if isinstance(value, ValueEnvelope):
        return dict(value=encode_value(thaw(value.value)), type=value.type_info.to_data(), presence=value.presence,
                    completeness=value.completeness, classification=value.classification, provenance_refs=list(value.provenance_refs))
    if isinstance(value, TypeRef):
        return value.to_data()
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value):
        return {field.name: plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(item) for item in value]
    return value


def instant(value):
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return value


def model(kind, data):
    data = dict(data)
    if 'identity' in data:
        data['identity'] = WriteOutcomeIdentity(**data['identity'])
    if data.get('reference_schema') is not None:
        data['reference_schema'] = TypeRef.from_data(data['reference_schema'])
    if 'observed_at' in data:
        data['observed_at'] = instant(data['observed_at'])
    for key, enum in [('commit_state', CommitState), ('status', VerificationStatus)]:
        if key in data:
            try:
                data[key] = enum(data[key])
            except ValueError:
                pass
    return {'request': VerificationRequest, 'observation': VerificationObservation, 'result': VerificationResult}[kind](**data)


def hashed(request):
    identity = plain(request.identity)
    identity['write_tool_id'] = identity.pop('tool_id')
    identity.update({field.name: plain(getattr(request, field.name)) for field in fields(request) if field.name != 'identity'})
    return dict(request=plain(request), canonical=canonical_json(identity).hex(), request_hash=request.request_hash)


@pytest.mark.parametrize('row', rows('models'))
def test_all_229_original_model_observations_remain_identical(row):
    name, data, expected = row
    data, expected = json.loads(bytes.fromhex(data)), json.loads(bytes.fromhex(expected))
    try:
        actual = ['ok', plain(model(data['kind'], data['value']))]
    except Exception as error:
        actual = ['error', type(error).__name__, str(error)]
    assert actual == expected, name


@pytest.mark.parametrize('row', rows('hashes'))
def test_all_27_original_request_canonical_bytes_and_hashes_remain_identical(row):
    name, data, expected = row
    request = model('request', json.loads(bytes.fromhex(data)))
    assert ['ok', hashed(request)] == json.loads(bytes.fromhex(expected)), name


# Explicit maintenance bridge: retained request + public CREATED preparation.
def outcome(x):return dict(kind='committed' if isinstance(x,WriteCommitted) else 'not-committed' if isinstance(x,WriteNotCommitted) else 'unknown',commit_state=x.commit_state.value,data=plain(x.result if isinstance(x,WriteCommitted) else x))
async def scenario(c):
 hint=PostWriteVerification(tool_id='FINANCE.GET_DRAFT',reference_schema=STRING,consistency_hint='READ_AFTER_WRITE_STRONG')
 case=c['case'];verification=hint
 if case=='not-requested':verification=None
 if case=='schema-only':verification=PostWriteVerification(reference_schema=STRING)
 if case=='hint-only':verification=PostWriteVerification(consistency_hint='EVENTUAL')
 original=replace(w['_tool_contract'](),write_semantics=replace(w['_tool_contract']().write_semantics,verification=verification))
 selected=original
 if case=='contract-removed':selected=replace(original,write_semantics=replace(original.write_semantics,verification=None))
 if case=='contract-redirected':selected=replace(original,write_semantics=replace(original.write_semantics,verification=replace(hint,tool_id='FINANCE.GET_OTHER')))
 if case=='contract-timeout':selected=replace(original,timeout_ms=original.timeout_ms+1)
 if case=='contract-tool':selected=replace(original,tool_id='OTHER.WRITE')
 if case=='contract-read':selected=w['_tool_contract'](capability=ToolCapability.READ)
 ctx=w['_context']();request=w['_request'](context=ctx,contract=w['_contract_evidence'](original));w['_seed_idempotency'](ctx,request)
 raw=w['_not_committed'](request) if case=='not-committed' else w['_unknown'](request) if case=='unknown-commit' else w['_committed'](request)
 events=[];inv=await WriteExecutionCoordinator(w['_WritePort'](events,result=raw),w['_EvidencePort'](events)).execute(prepared=w['_prepared_for'](request),decision=WriteGuardDecision(PreWriteEligibility.ALLOWED),context=ctx,requested_at=w['NOW'])
 decision=await WriteOutcomeCoordinator(w['_OutcomePort'](events)).finalize(request=request,context=ctx,requested_record_hash=WriteAttemptRecord.from_request(request,w['NOW']).record_hash,outcome=inv,recorded_at=w['NOW']+timedelta(seconds=2))
 if case=='tenant':ctx.security_context=replace(ctx.security_context,principal=replace(ctx.security_context.principal,tenant_id='other-tenant'))
 if case in ('business','business-missing'):ctx.identity=replace(ctx.identity,business_operation_id=None if case.endswith('missing') else 'other-business')
 for kind,mapping in [('key',ctx.idempotency.keys_by_write_node),('payload',ctx.idempotency.payload_hashes_by_write_node)]:
  if case=='missing-'+kind:mapping.clear()
  if case=='foreign-'+kind:mapping[request.node_id]='other'
 requests=[]
 class Read:
  async def read(self,r):
   requests.append(hashed(r))
   if case=='timeout':raise TimeoutError('protected timeout')
   if case=='dependency':raise ConnectionError('protected dependency')
   if case=='cancelled':raise asyncio.CancelledError()
   if case=='malformed':return object()
   return VerificationObservation('sha256:'+'0'*64 if case in ('wrong-hash','wrong-hash-stale') else r.request_hash,'OTHER' if case=='wrong-reference' else r.business_reference,c.get('matched',True),'verification:0053',w['NOW']+timedelta(seconds=1,microseconds=c.get('delta',1_000_000)),None if c.get('matched',True) else 'PROVIDER_STATE_MISMATCH')
 before=plain(ctx.writes.entries)
 try:
  res=await PostWriteVerifier().verify(decision.outcome.result if isinstance(decision.outcome,WriteCommitted) else decision.outcome,selected,ctx,None if case=='missing-port' else Read(),original_request=request)
  observed=['ok',plain(res)];summary=plain(res.to_summary())
 except asyncio.CancelledError:observed=['error','CancelledError'];summary=None
 except Exception as e:observed=['error',type(e).__name__];summary=None
 assert before==plain(ctx.writes.entries)
 assert events.count('PROVIDER_WRITE') == 1  # Initial synthetic WRITE only; verifier never retries it.
 return dict(config=c,original_contract=original.to_canonical_data(),selected_contract=selected.to_canonical_data(),input_outcome=outcome(raw),context=dict(tenant_id=ctx.tenant_id,business_operation_id=ctx.identity.business_operation_id,keys_by_write_node=plain(ctx.idempotency.keys_by_write_node),payload_hashes_by_write_node=plain(ctx.idempotency.payload_hashes_by_write_node)),observed=dict(result=observed,summary=summary,requests=requests,journal_unchanged=True))


@pytest.mark.parametrize('row', rows('normal'))
def test_all_28_normal_host_observations_match_oracle_with_original_request(row):
    name, expected = row
    expected = json.loads(bytes.fromhex(expected))
    actual = asyncio.run(scenario(expected['config']))
    assert actual == expected, name


@pytest.mark.parametrize('row', rows('exceptions'))
def test_all_five_original_exceptions_are_explicitly_hardened(row):
    name, expected = row
    expected = json.loads(bytes.fromhex(expected))
    actual = asyncio.run(scenario(expected['config']))
    assert actual['input_outcome'] == expected['input_outcome']
    assert actual['original_contract'] == expected['original_contract']
    assert actual['selected_contract'] == expected['selected_contract']
    assert actual['context'] == expected['context']
    if expected['config']['case'].startswith('contract-'):
        assert actual['observed'] == dict(result=['error', 'VerificationError'], summary=None, requests=[], journal_unchanged=True)
    else:
        result = actual['observed']['result'][1]
        assert actual['observed']['result'][0] == 'ok'
        assert result['commit_state'] == 'COMMITTED' and result['status'] == 'UNKNOWN'
        assert result['reason_code'] == 'VERIFICATION_OBSERVATION_STALE'
        assert result['evidence_ref'] is None and result['observed_at'] is None
        assert actual['observed']['requests'] == expected['observed']['requests']
        assert actual['observed']['journal_unchanged']


def inputs(verification=True):
    contract = models._contract(verification=models._verification_hint() if verification else None)
    request = models._original_request(contract)
    result = models._committed(committed_at=models.NOW)
    context = models._context(result.identity)
    context.writes.entries.append('already-committed-evidence')
    return request, result, contract, context


def state(context):
    return (context.identity, context.security_context, dict(context.idempotency.keys_by_write_node),
            dict(context.idempotency.payload_hashes_by_write_node), tuple(context.writes.entries))


class Read:
    def __init__(self, at=models.NOW, matched=True, binding='valid'):
        self.at, self.matched, self.binding, self.calls = at, matched, binding, []

    async def read(self, request):
        self.calls.append(request)
        return VerificationObservation(
            'sha256:' + '0' * 64 if self.binding == 'hash' else request.request_hash,
            'foreign-reference' if self.binding == 'reference' else request.business_reference,
            self.matched, 'verification:test', self.at, None if self.matched else 'MISMATCH')


DRIFTS = [
    lambda c: replace(c, timeout_ms=c.timeout_ms - 1),
    lambda c: replace(c, timeout_ms=c.timeout_ms + 1),
    lambda c: replace(c, version='1.0.1'),
    lambda c: replace(c, required_scope='finance:other:write'),
    lambda c: replace(c, output_classification=DataClassification.PUBLIC),
    lambda c: replace(c, operation_kind=OperationKind.CREATE_DRAFT),
    lambda c: replace(c, operation_kind=OperationKind.UPDATE),
    lambda c: replace(c, write_semantics=replace(c.write_semantics, verification=None)),
    lambda c: replace(c, write_semantics=replace(c.write_semantics, verification=PostWriteVerification(reference_schema=STRING))),
    lambda c: replace(c, write_semantics=replace(c.write_semantics, verification=replace(c.write_semantics.verification, tool_id='FINANCE.GET_OTHER'))),
    lambda c: replace(c, write_semantics=replace(c.write_semantics, verification=replace(c.write_semantics.verification, consistency_hint='EVENTUAL'))),
    lambda c: replace(c, write_semantics=replace(c.write_semantics, verification=replace(c.write_semantics.verification, reference_schema=None))),
]


@pytest.mark.parametrize('mutate', DRIFTS)
@pytest.mark.parametrize('port_present', [False, True])
def test_contract_drift_is_rejected_before_read_or_not_requested(mutate, port_present):
    request, result, contract, context = inputs()
    selected = mutate(contract)
    port = Read()
    before = state(context)
    with pytest.raises(VerificationError, match='original_request.contract_hash') as caught:
        asyncio.run(PostWriteVerifier().verify(result, selected, context, port if port_present else None, original_request=request))
    assert state(context) == before and result.commit_state is CommitState.COMMITTED
    assert port.calls == []
    assert contract.tool_id not in str(caught.value) and request.invocation_id not in str(caught.value)


@pytest.mark.parametrize('field', list(WriteOutcomeIdentity.__dataclass_fields__))
@pytest.mark.parametrize('verification', [True, False])
def test_every_result_identity_field_is_bound_to_the_original_request(field, verification):
    request, result, contract, context = inputs(verification)
    old = getattr(result.identity, field)
    changed = 'sha256:' + 'a' * 64 if field.endswith('hash') else 'idem:sha256:' + 'a' * 64 if field == 'idempotency_key' else old + '-other'
    result = replace(result, identity=replace(result.identity, **{field: changed}))
    port, before = Read(), state(context)
    with pytest.raises(VerificationError, match='original_request.identity'):
        asyncio.run(PostWriteVerifier().verify(result, contract, context, port, original_request=request))
    assert port.calls == [] and state(context) == before and result.commit_state is CommitState.COMMITTED


@pytest.mark.parametrize('verification', [True, False])
def test_original_execution_identity_is_checked_before_port_and_not_requested(verification):
    request, result, contract, context = inputs(verification)
    request = replace(request, execution_id='foreign-execution')
    port, before = Read(), state(context)
    with pytest.raises(VerificationError, match='original_request.execution_id'):
        asyncio.run(PostWriteVerifier().verify(result, contract, context, port, original_request=request))
    assert port.calls == [] and state(context) == before


@pytest.mark.parametrize('value', [None, object(), {'token': 'synthetic-value'}])
def test_original_request_is_a_required_typed_argument(value):
    request, result, contract, context = inputs()
    with pytest.raises(TypeError, match='original_request'):
        asyncio.run(PostWriteVerifier().verify(result, contract, context, None, original_request=value))
    with pytest.raises(TypeError, match='original_request'):
        PostWriteVerifier().verify(result, contract, context, None)


@pytest.mark.parametrize('delta', [-1, 0, 1])
@pytest.mark.parametrize('matched', [True, False])
@pytest.mark.parametrize('binding', ['valid', 'hash', 'reference'])
def test_zero_microsecond_tolerance_preserves_binding_precedence_and_commit(delta, matched, binding):
    request, result, contract, context = inputs()
    port, before = Read(models.NOW + timedelta(microseconds=delta), matched, binding), state(context)
    actual = asyncio.run(PostWriteVerifier().verify(result, contract, context, port, original_request=request))
    assert state(context) == before and result.commit_state is actual.commit_state is CommitState.COMMITTED
    assert len(port.calls) == 1
    if binding != 'valid':
        reason = 'VERIFICATION_BINDING_MISMATCH'
    elif delta < 0:
        reason = 'VERIFICATION_OBSERVATION_STALE'
    else:
        reason = None if matched else 'MISMATCH'
    assert actual.reason_code == reason
    if binding != 'valid' or delta < 0:
        assert actual.status is VerificationStatus.UNKNOWN and actual.evidence_ref is actual.observed_at is None
    else:
        assert actual.status is (VerificationStatus.VERIFIED if matched else VerificationStatus.FAILED)
        assert actual.observed_at == port.at and actual.evidence_ref == 'verification:test'


@pytest.mark.parametrize('at', [datetime.min.replace(tzinfo=UTC), datetime.max.replace(tzinfo=UTC)])
def test_datetime_extremes_use_comparison_without_overflow_or_new_future_policy(at):
    request, result, contract, context = inputs()
    actual = asyncio.run(PostWriteVerifier().verify(result, contract, context, Read(at), original_request=request))
    assert actual.status is (VerificationStatus.UNKNOWN if at < result.committed_at else VerificationStatus.VERIFIED)
    assert actual.commit_state is CommitState.COMMITTED
