"""PYH-S08: current contract/Skill admission precedes policy and WRITE effects."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import fields, is_dataclass, replace
from datetime import datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path

import pytest

from tests import test_v0_2_write_guard as legacy
from tests import test_v0_2_controlled_runtime as flow
from nsl.api import CurrentWriteContract
from nsl.approval import ApprovalEvidence, ApprovalEvidenceValidator, ApprovalResumeBindings, RecordedApprovalClock
from nsl.cli_config import load_tool_catalog_document
from nsl.core import (
    ApprovalDecision, ApprovalStatus, CheckStatus, Completeness, DataClassification,
    PayloadHash, PreWriteEligibility, Presence, RiskLevel, ToolCapability, TypeRef, ValueEnvelope, decode_value,
)
from nsl.idempotency import IdempotencyCoordinator, IdempotencyDisposition, IdempotencyReservation, ProviderIdempotencyEvidence
from nsl.ir import NsoCodec, canonical_json
from nsl.runtime_models import CheckResult, ExecutionContext, ExecutionRequest, ValidationSummary, ValidationSummaryStatus
from nsl.security import AuthorizationError, ExecutionPrincipal, PrincipalVerification
from nsl.validation import (
    BusinessPreconditionEvidence, BusinessPreconditionMechanism, PolicyDecision, PolicyEffect,
    PreWriteEvaluator, PreWriteEvidence, RiskAcceptancePolicy, WriteContractEvidence,
    WriteEligibilityError, WriteEligibilityGate, WriteGuard, WriteGuardDecision, WriteGuardRequest, WritePolicyRequest,
)
from nsl.write_execution import WriteCallRequestBuilder, WriteExecutionCoordinator, WriteRequestedReceipt
from nsl.write_intent import WriteIntent, canonical_write_arguments, compute_write_intent_hash

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'rust/crates/nsl-write/tests/fixtures'
GATE = ROOT / 'rust/crates/nsl-integration/tests/fixtures'
BASE = json.loads((GATE / 'write-gate-base.json').read_text())
NOW = datetime.fromisoformat(BASE['now'])
US = timedelta(microseconds=1)
ROWS = {}
for mode in ['models', 'decisions', 'prewrite', 'exceptions']:
    rows = []
    for line in (FIXTURES / f'write-guard-{mode}-oracle.tsv').read_text().splitlines()[1:]:
        case, inp, expected = line.split('\t')
        rows.append((case, json.loads(bytes.fromhex(inp)), json.loads(bytes.fromhex(expected))))
    ROWS[mode] = rows


def plain(v):
    if is_dataclass(v):
        return {f.name: plain(getattr(v, f.name)) for f in fields(v)}
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    return v


def model(kind, values):
    d = dict(values)
    if kind == 'decision':
        return WriteGuardDecision(PreWriteEligibility(d['eligibility']), d['reason_code'])
    for key in ('evaluated_at', 'expires_at', 'observed_at'):
        if key in d:
            d[key] = datetime.fromisoformat(d[key])
    if 'risk_level' in d:
        d['risk_level'] = RiskLevel(d['risk_level'])
    if kind == 'contract':
        d['capability'] = ToolCapability(d['capability'])
        return WriteContractEvidence(**d)
    if kind == 'request':
        return WritePolicyRequest(**d)
    if kind == 'policy':
        d['effect'] = PolicyEffect(d['effect'])
        return PolicyDecision(**d)
    d['mechanism'] = BusinessPreconditionMechanism(d['mechanism'])
    return BusinessPreconditionEvidence(**d)


def execution(d):
    d = dict(d)
    status = d.pop('validation')
    counts = {'NO_CHECK': (0, 0, 0, 0), 'ALL_PASS': (1, 1, 0, 0), 'HAS_FAIL': (1, 0, 1, 0),
              'HAS_UNKNOWN': (1, 0, 0, 1), 'HAS_FAIL_AND_UNKNOWN': (2, 0, 1, 1)}[status]
    d['validation'] = ValidationSummary(ValidationSummaryStatus(status), *counts,
                                      failed_check_ids=tuple(f'F{i}' for i in range(counts[2])),
                                      unknown_check_ids=tuple(f'U{i}' for i in range(counts[3])))
    d['approval_status'] = ApprovalStatus(d['approval_status'])
    return PreWriteEvidence(**d)


def observed(fn):
    try:
        return ['ok', plain(fn())]
    except Exception as error:
        return ['error', type(error).__name__, str(error)]


@pytest.mark.parametrize(('case', 'inp', 'expected'), ROWS['models'])
def test_oracle_evidence_model_bytes_are_preserved(case, inp, expected):
    assert observed(lambda: model(inp['kind'], inp['value'])) == expected


@pytest.mark.parametrize(('case', 'inp', 'expected'), ROWS['prewrite'])
def test_oracle_prewrite_axes_are_preserved(case, inp, expected):
    assert observed(lambda: PreWriteEvaluator().evaluate(execution(inp))) == expected


@pytest.mark.parametrize(('case', 'inp', 'expected'), ROWS['decisions'])
def test_original_decision_axes_with_explicit_maintenance_skill_bridge(case, inp, expected):
    # The original unit fixture uses a READ-only shell and fabricated Skill hash.
    # Supply a real compiled WRITE witness and rebind only the original matching
    # intent hash. Deliberate mismatches remain mismatches; old files are untouched.
    c = legacy._contract(risk_level=RiskLevel(inp['current_contract']['risk_level']))
    skill = legacy._skill(c)
    p = dict(inp['context']['principal'])
    p.update(roles=frozenset(p['roles']), scopes=frozenset(p['scopes']), verification=PrincipalVerification(p['verification']))
    ctx = ExecutionContext(skill, ExecutionRequest('maintenance-guard', {}, {}, ExecutionPrincipal(**p),
                           business_operation_id=inp['context']['business_operation_id']))
    i = legacy._intent()
    changes = {k: v for k, v in inp['intent'].items() if k != 'node_id'}
    changes['node_id'] = inp['intent']['node_id']
    changes['skill_semantic_hash'] = skill.semantic_hash
    changes['write_intent_hash'] = compute_write_intent_hash(
        skill_semantic_hash=skill.semantic_hash, write_node_id=changes['node_id'],
        tool_id=changes['tool_id'], payload_hash=i.payload_hash,
    )
    i = replace(i, **changes)
    original_hash = ROWS['decisions'][0][1]['policy_decision']['write_intent_hash']
    policy, precondition = deepcopy(inp['policy_decision']), deepcopy(inp['business_preconditions'])
    for d in [policy, precondition]:
        if d is not None and d['write_intent_hash'] == original_hash:
            d['write_intent_hash'] = i.write_intent_hash
    request = WriteGuardRequest(i, ctx, model('contract', inp['contract_evidence']), execution(inp['execution']),
                                None if policy is None else model('policy', policy),
                                None if precondition is None else model('precondition', precondition), current_contract=c)
    policy = None if inp['accepted_levels'] is None else RiskAcceptancePolicy(frozenset(RiskLevel(x) for x in inp['accepted_levels']))
    assert observed(lambda: WriteGuard(policy).evaluate(request, now=datetime.fromisoformat(inp['now']))) == expected


def setup():
    c = load_tool_catalog_document({'tools': [BASE['contract']]}).resolve(BASE['contract']['tool_id'], BASE['contract']['version'])
    p = dict(BASE['principal'])
    p.update(roles=frozenset(p['roles']), scopes=frozenset(p['scopes']), verification=PrincipalVerification(p['verification']))
    skill = NsoCodec.decode((GATE / 'write-gate.nso').read_bytes())
    ctx = ExecutionContext(skill, ExecutionRequest(BASE['execution_id'], {}, {}, ExecutionPrincipal(**p),
                           business_operation_id=BASE['business_operation_id']))
    for entry in BASE['predicates']:
        ctx.checks.append(CheckResult(entry['check_id'], CheckStatus.PASS, 'ERROR', 'reviewed', 'condition',
                                     Presence.PRESENT, Completeness.COMPLETE, (), None))
    i = dict(BASE['intent'])
    i['canonical_arguments'] = {k: ValueEnvelope(decode_value(v['value']), TypeRef.from_data(v['type']), Presence(v['presence']),
                                Completeness(v['completeness']), DataClassification(v['classification']), tuple(v['provenance_refs']))
                                for k, v in i['canonical_arguments'].items()}
    i = WriteIntent(**i)
    ctx.approvals.records[i.approval_id] = ApprovalStatus.APPROVED
    return WriteGuardRequest(i, ctx, model('contract', BASE['contract_evidence']), flow._execution_evidence(ctx),
                             model('policy', BASE['policy']), model('precondition', BASE['precondition']), current_contract=c)


class Policy:
    def __init__(self, decision, callback=None, error=None):
        self.decision, self.callback, self.error = decision, callback, error
        self.calls = []

    def authorize_write(self, request):
        self.calls.append(request)
        if self.callback:
            self.callback()
        if self.error:
            raise self.error
        return self.decision


class View:
    def __init__(self, data, error=None):
        self.data, self.error = data, error

    def to_canonical_data(self):
        if self.error:
            raise self.error
        return deepcopy(self.data)


def with_principal(r, **changes):
    request = replace(r.context.request, principal=replace(r.context.security_context.principal, **changes))
    return replace(r, context=ExecutionContext(r.context.skill, request))


def rebind_skill(r, skill):
    i = replace(r.intent, skill_semantic_hash=skill.semantic_hash, write_intent_hash=compute_write_intent_hash(
        skill_semantic_hash=skill.semantic_hash, write_node_id=r.intent.node_id,
        tool_id=r.intent.tool_id, payload_hash=r.intent.payload_hash,
    ))
    return replace(r, intent=i, context=ExecutionContext(skill, r.context.request),
                   policy_decision=replace(r.policy_decision, write_intent_hash=i.write_intent_hash),
                   business_preconditions=replace(r.business_preconditions, write_intent_hash=i.write_intent_hash))


def test_real_oracle_skill_contract_payload_and_intent_bytes_are_preserved():
    r = setup()
    assert isinstance(r.current_contract, CurrentWriteContract)
    assert NsoCodec.encode(r.context.skill) == (GATE / 'write-gate.nso').read_bytes()
    assert canonical_json(r.current_contract.to_canonical_data()) == canonical_json(BASE['contract'])
    assert 'sha256:' + sha256(canonical_json(BASE['contract'])).hexdigest() == BASE['contract_evidence']['contract_hash']
    assert r.intent.payload_hash == BASE['intent']['payload_hash']
    assert r.intent.write_intent_hash == BASE['intent']['write_intent_hash']
    assert canonical_write_arguments(r.intent.canonical_arguments) == canonical_write_arguments(setup().intent.canonical_arguments)
    assert WriteGuard().evaluate(r, now=NOW) == WriteGuardDecision(PreWriteEligibility.ALLOWED)
    port = Policy(r.policy_decision)
    assert WriteGuard().authorize(r, port, now=NOW) == WriteGuardDecision(PreWriteEligibility.ALLOWED)
    assert len(port.calls) == 1


@pytest.mark.parametrize('entry', ['evaluate', 'authorize'])
@pytest.mark.parametrize('changes', [
    {'verification': PrincipalVerification.UNVERIFIED}, {'actor_type': 'AGENT'}, {'auth_context_ref': ''},
    {'roles': frozenset({''})}, {'scopes': frozenset({''})}, {'on_behalf_of': ''},
    {'subject_id': ''}, {'tenant_id': ''}, {'scopes': frozenset({'Bearer SYNTHETIC_TEST_ONLY'})},
])
def test_bad_principal_fails_before_policy_and_all_write_ports(entry, changes):
    r = with_principal(setup(), **changes)
    port = Policy(r.policy_decision)
    before = r.context.checkpoint.checkpoint_version
    with pytest.raises(AuthorizationError) as caught:
        WriteGuard().evaluate(r, now=NOW) if entry == 'evaluate' else WriteGuard().authorize(r, port, now=NOW)
    assert 'SYNTHETIC_TEST_ONLY' not in str(caught.value)
    assert port.calls == [] and r.context.checkpoint.checkpoint_version == before
    assert r.context.writes.entries == []


@pytest.mark.parametrize('entry', ['evaluate', 'authorize'])
@pytest.mark.parametrize('scopes', [frozenset(), frozenset({'nsl:skill:execute'})])
def test_missing_or_revoked_actual_scope_is_blocked_before_policy(entry, scopes):
    r = with_principal(setup(), scopes=scopes)
    port = Policy(r.policy_decision)
    decision = WriteGuard().evaluate(r, now=NOW) if entry == 'evaluate' else WriteGuard().authorize(r, port, now=NOW)
    assert decision == WriteGuardDecision(PreWriteEligibility.BLOCKED, 'WRITE_SCOPE_DENIED')
    assert port.calls == []


@pytest.mark.parametrize('field', ['tool_id', 'version', 'contract_hash', 'capability', 'risk_level', 'required_scope', 'missing', 'duplicate'])
def test_all_declared_contract_fields_bind_before_policy(field):
    r = setup()
    tools = list(r.context.skill.required_tools)
    at = next(i for i, t in enumerate(tools) if t.tool_ref == r.intent.tool_ref)
    if field == 'missing':
        del tools[at]
    elif field == 'duplicate':
        tools.append(tools[at])
    else:
        value = {'tool_id': 'OTHER.TOOL', 'version': '2.0.0', 'contract_hash': 'sha256:' + 'f' * 64,
                 'capability': ToolCapability.READ, 'risk_level': RiskLevel.R4, 'required_scope': 'other:scope'}[field]
        tools[at] = replace(tools[at], **{field: value})
    skill = replace(r.context.skill, required_tools=tuple(tools)).with_computed_hash()
    r = rebind_skill(r, skill)
    port = Policy(r.policy_decision)
    assert WriteGuard().authorize(r, port, now=NOW).reason_code == 'WRITE_DECLARED_CONTRACT_MISMATCH'
    assert port.calls == []


@pytest.mark.parametrize('tamper', ['intent-semantic', 'skill-hash', 'unhashed-skill', 'wrong-skill-type', 'request-principal', 'request-identity'])
def test_ambiguous_or_changed_context_never_calls_policy(tamper):
    r = setup()
    if tamper == 'intent-semantic':
        r = replace(r, intent=replace(r.intent, skill_semantic_hash='sha256:' + 'f' * 64,
                    write_intent_hash=compute_write_intent_hash(skill_semantic_hash='sha256:' + 'f' * 64,
                    write_node_id=r.intent.node_id, tool_id=r.intent.tool_id, payload_hash=r.intent.payload_hash)))
    elif tamper == 'skill-hash':
        r.context.skill = replace(r.context.skill, semantic_hash='sha256:' + 'f' * 64)
    elif tamper == 'unhashed-skill':
        r.context.skill = replace(r.context.skill, skill_version='2.0.0')
    elif tamper == 'wrong-skill-type':
        r.context.skill = object()
    elif tamper == 'request-principal':
        r.context.request = replace(r.context.request, principal=replace(r.context.request.principal, subject_id='other'))
    else:
        r.context.request = replace(r.context.request, execution_id='other')
    port = Policy(r.policy_decision)
    if tamper == 'wrong-skill-type':
        with pytest.raises(TypeError, match='SkillObject'):
            WriteGuard().authorize(r, port, now=NOW)
    elif tamper.startswith('request-'):
        with pytest.raises(ValueError, match='request binding mismatch'):
            WriteGuard().authorize(r, port, now=NOW)
    else:
        assert WriteGuard().authorize(r, port, now=NOW).reason_code == 'WRITE_SKILL_BINDING_MISMATCH'
    assert port.calls == []


@pytest.mark.parametrize('field', ['tool_id', 'risk_level', 'capability', 'timeout_ms', 'required_scope', 'version'])
def test_actual_contract_changes_cannot_be_hidden_by_old_or_self_consistent_evidence(field):
    r = setup()
    c = r.current_contract
    changes = {'tool_id': 'OTHER.TOOL', 'risk_level': RiskLevel.R4, 'capability': ToolCapability.READ,
               'timeout_ms': c.timeout_ms + 1, 'required_scope': 'other:scope', 'version': '1.0.1'}
    extra = dict(operation_kind=None, write_semantics=None) if field == 'capability' else {}
    changed = replace(c, **{field: changes[field]}, **extra)
    port = Policy(r.policy_decision)
    assert WriteGuard().authorize(replace(r, current_contract=changed), port, now=NOW).reason_code == 'WRITE_CONTRACT_INVALID'
    if field == 'timeout_ms':
        ce = flow._contract_evidence(changed)
        r = replace(r, current_contract=changed, contract_evidence=ce,
                    business_preconditions=replace(r.business_preconditions, contract_hash=changed.contract_hash))
        assert WriteGuard().authorize(r, port, now=NOW).reason_code == 'WRITE_DECLARED_CONTRACT_MISMATCH'
    assert port.calls == []


@pytest.mark.parametrize('data', [None, [], {}, {'write_semantics': None}])
def test_broken_canonical_views_fail_closed(data):
    r = replace(setup(), current_contract=View(data))
    port = Policy(r.policy_decision)
    if isinstance(data, dict):
        assert WriteGuard().authorize(r, port, now=NOW).reason_code == 'WRITE_CONTRACT_INVALID'
    else:
        with pytest.raises(WriteEligibilityError, match='canonical encoding failed'):
            WriteGuard().authorize(r, port, now=NOW)
    assert port.calls == []


@pytest.mark.parametrize('damage', ['error', 'credential', 'not-json', 'semantics', 'preconditions', 'false-preconditions', 'empty-scope', 'blank-scope', 'typed-scope'])
def test_canonical_view_is_checked_and_hashed_instead_of_trusting_an_asserted_hash(damage):
    r = setup()
    data = deepcopy(BASE['contract'])
    if damage == 'credential':
        data['ignored_metadata'] = 'Bearer SYNTHETIC_TEST_ONLY'
    if damage == 'not-json':
        data['ignored_metadata'] = object()
    if damage in ['semantics', 'preconditions', 'false-preconditions']:
        if damage == 'semantics':
            data['write_semantics'] = None
        elif damage == 'preconditions':
            data['write_semantics']['preconditions'] = None
        else:
            data['write_semantics']['preconditions']['supported'] = False
    if damage.endswith('scope'):
        data['required_scope'] = '' if damage == 'empty-scope' else 7 if damage == 'typed-scope' else ' '
    view = View(data, OSError('Bearer SYNTHETIC_TEST_ONLY') if damage == 'error' else None)
    ce = replace(r.contract_evidence, contract_hash='sha256:' + sha256(canonical_json(data)).hexdigest()) if damage not in ['error', 'not-json', 'credential'] else r.contract_evidence
    r = replace(r, current_contract=view, contract_evidence=ce)
    port = Policy(r.policy_decision)
    if damage in ['error', 'credential', 'not-json']:
        with pytest.raises(WriteEligibilityError) as caught:
            WriteGuard().authorize(r, port, now=NOW)
        assert 'SYNTHETIC_TEST_ONLY' not in str(caught.value) and caught.value.__cause__ is not None
    else:
        assert WriteGuard().authorize(r, port, now=NOW).reason_code == ('WRITE_SCOPE_DENIED' if damage.endswith('scope') else 'WRITE_CONTRACT_INVALID')
    assert port.calls == []


@pytest.mark.parametrize('field', ['effect', 'subject_id', 'expires_at', 'evaluated_at'])
def test_authorize_ignores_cached_allow_and_uses_current_policy(field):
    r = setup()
    value = {'effect': PolicyEffect.DENY, 'subject_id': 'other', 'expires_at': NOW,
             'evaluated_at': NOW + US}[field]
    port = Policy(replace(r.policy_decision, **{field: value}))
    expected = {'effect': 'POLICY_DENIED', 'subject_id': 'POLICY_BINDING_MISMATCH',
                'expires_at': 'POLICY_NOT_CURRENT', 'evaluated_at': 'POLICY_NOT_CURRENT'}[field]
    assert WriteGuard().authorize(r, port, now=NOW).reason_code == expected
    assert len(port.calls) == 1


@pytest.mark.parametrize('field', ['expires_at', 'evaluated_at'])
@pytest.mark.parametrize('delta', [-1, 0, 1])
def test_policy_time_boundaries_are_unchanged(field, delta):
    r = setup()
    port = Policy(replace(r.policy_decision, **{field: NOW + delta * US}))
    result = WriteGuard().authorize(r, port, now=NOW)
    allowed = delta > 0 if field == 'expires_at' else delta <= 0
    assert result.eligibility is (PreWriteEligibility.ALLOWED if allowed else PreWriteEligibility.BLOCKED)
    assert len(port.calls) == 1


@pytest.mark.parametrize('failure', ['exception', 'none', 'object', 'scope-revoked', 'skill-changed'])
def test_policy_dependency_failure_or_mid_call_revocation_never_allows(failure):
    r = setup()
    def mutate():
        if failure == 'scope-revoked':
            fresh = with_principal(r, scopes=frozenset())
            r.context.security_context = fresh.context.security_context
            r.context.request = fresh.context.request
        if failure == 'skill-changed':
            r.context.skill = replace(r.context.skill, semantic_hash='sha256:' + 'f' * 64)
    port = Policy(None if failure == 'none' else object() if failure == 'object' else r.policy_decision,
                  mutate, OSError('Bearer SYNTHETIC_TEST_ONLY') if failure == 'exception' else None)
    if failure == 'exception':
        with pytest.raises(WriteEligibilityError) as caught:
            WriteGuard().authorize(r, port, now=NOW)
        assert 'SYNTHETIC_TEST_ONLY' not in str(caught.value) and caught.value.__cause__ is port.error
    elif failure in ['none', 'object']:
        with pytest.raises(TypeError, match='return PolicyDecision'):
            WriteGuard().authorize(r, port, now=NOW)
    else:
        assert WriteGuard().authorize(r, port, now=NOW).eligibility is PreWriteEligibility.BLOCKED
    assert len(port.calls) == 1


def test_new_current_contract_is_mandatory_and_bad_api_types_fail_before_policy():
    r = setup()
    values = {f.name: getattr(r, f.name) for f in fields(r)}
    for value in [None, object()]:
        with pytest.raises(TypeError, match='current_contract'):
            WriteGuardRequest(**dict(values, current_contract=value))
    del values['current_contract']
    with pytest.raises(TypeError, match='current_contract'):
        WriteGuardRequest(**values)
    class NotCallable:
        to_canonical_data = 7
    with pytest.raises(TypeError, match='canonical contract view'):
        replace(r, current_contract=NotCallable())
    with pytest.raises(TypeError, match='WriteGuardRequest'):
        WriteGuard().authorize(object(), Policy(None), now=NOW)
    with pytest.raises(TypeError, match='RuntimePolicyPort'):
        WriteGuard().authorize(r, object(), now=NOW)
    with pytest.raises(ValueError, match='timezone-aware UTC'):
        WriteGuard().authorize(r, Policy(None), now=NOW.replace(tzinfo=None))


class Effects:
    def __init__(self, request, disposition='CREATED', business_ref=None):
        self.request, self.disposition, self.business_ref = request, disposition, business_ref
        self.events, self.records = [], []
        self.policy = Policy(request.policy_decision)

    def authorize_write(self, policy_request):
        self.events.append('policy')
        return self.policy.authorize_write(policy_request)

    async def reserve(self, request):
        self.events.append('reserve')
        return IdempotencyReservation(IdempotencyDisposition(self.disposition), request, self.business_ref)

    async def record_requested(self, record):
        self.events.append('WRITE_REQUESTED')
        self.records.append(record)
        return WriteRequestedReceipt(record.record_hash, 'gate-durable', NOW, True)

    async def execute(self, request):
        self.events.append('provider')
        return 'provider-result'

    async def run(self):
        r = self.request
        decision = WriteGuard().authorize(r, self, now=NOW)
        WriteEligibilityGate.require_allowed(decision)
        guarantee = ProviderIdempotencyEvidence(
            r.intent.tool_id, r.current_contract.contract_hash, 'PROVIDER_DEFINED', 'gate-provider-guarantee',
            NOW, datetime.fromisoformat(BASE['provider_until']), True,
        )
        reservation = await IdempotencyCoordinator(self).reserve(
            intent=r.intent, context=r.context, contract=r.current_contract, provider_evidence=guarantee,
            now=NOW, required_until=datetime.fromisoformat(BASE['required_until']),
        )
        prepared = WriteCallRequestBuilder().build(
            intent=r.intent, context=r.context, contract_evidence=r.contract_evidence, reservation=reservation,
            approval_request_id=BASE['approval']['approval_request_id'], invocation_id='gate-invocation',
            business_preconditions=r.business_preconditions, trace_refs=('gate-trace',),
        )
        if prepared.prepared is None:
            return prepared
        return await WriteExecutionCoordinator(self, self).execute(
            prepared=prepared.require_created(), decision=decision, context=r.context, requested_at=NOW,
        )


@pytest.mark.parametrize('case', ['scope', 'unverified', 'contract-drift', 'skill-drift', 'request-drift'])
def test_hardened_host_rejects_before_real_policy_reservation_storage_and_provider(case):
    r = setup()
    if case == 'scope':
        r = with_principal(r, scopes=frozenset())
    elif case == 'unverified':
        r = with_principal(r, verification=PrincipalVerification.UNVERIFIED)
    elif case == 'contract-drift':
        c = replace(r.current_contract, timeout_ms=r.current_contract.timeout_ms + 1)
        r = replace(r, current_contract=c, contract_evidence=flow._contract_evidence(c),
                    business_preconditions=replace(r.business_preconditions, contract_hash=c.contract_hash))
    elif case == 'skill-drift':
        r.context.skill = replace(r.context.skill, semantic_hash='sha256:' + 'f' * 64)
    else:
        r.context.request = replace(r.context.request, execution_id='other')
    effects = Effects(r)
    before = (r.context.checkpoint.checkpoint_version, len(r.context.checks), len(r.context.outputs), dict(r.context.idempotency.keys_by_write_node))
    with pytest.raises((WriteEligibilityError, AuthorizationError, ValueError)):
        asyncio.run(effects.run())
    assert effects.events == effects.records == effects.policy.calls == []
    assert (r.context.checkpoint.checkpoint_version, len(r.context.checks), len(r.context.outputs), dict(r.context.idempotency.keys_by_write_node)) == before


@pytest.mark.parametrize(('disposition', 'business_ref', 'events'), [
    ('CREATED', None, ['policy', 'reserve', 'WRITE_REQUESTED', 'provider']),
    ('REUSED', 'result:original', ['policy', 'reserve']),
    ('REUSED', None, ['policy', 'reserve']),
    ('CONFLICT', None, ['policy', 'reserve']),
])
def test_admitted_host_preserves_s02_dispositions_and_original_write_record_hash(disposition, business_ref, events):
    r = setup()
    effects = Effects(r, disposition, business_ref)
    if disposition == 'CONFLICT':
        from nsl.idempotency import IdempotencyConflictError
        with pytest.raises(IdempotencyConflictError):
            asyncio.run(effects.run())
    else:
        result = asyncio.run(effects.run())
        if disposition == 'CREATED':
            assert result == 'provider-result'
            row = (GATE / 'write-gate-normal-oracle.tsv').read_text().splitlines()[1]
            original = json.loads(bytes.fromhex(row.split('\t')[1]))
            assert effects.records[0].record_hash == original['observed']['record_hash']
            assert r.context.checkpoint.write_request_durable is True
        else:
            assert result.reservation.business_result_ref == business_ref
    assert effects.events == events
    assert len(effects.policy.calls) == 1


@pytest.mark.parametrize('expired', [False, True])
def test_policy_denial_or_expiry_is_one_lookup_and_no_reservation_or_write(expired):
    r = setup()
    effects = Effects(r)
    effects.policy.decision = replace(r.policy_decision, expires_at=NOW) if expired else replace(r.policy_decision, effect=PolicyEffect.DENY)
    with pytest.raises(WriteEligibilityError):
        asyncio.run(effects.run())
    assert effects.events == ['policy'] and effects.records == []


def test_recompile_and_new_approval_accept_contract_change_and_reject_old_approval():
    from nsl.compiler import NslCompiler
    from nsl.tools import ToolContractCatalog
    r = setup()
    changed = replace(r.current_contract, timeout_ms=r.current_contract.timeout_ms + 1)
    catalog, _ = flow._catalog()
    catalog = ToolContractCatalog(tuple(changed if c.tool_id == changed.tool_id else c for c in catalog._contracts.values()))
    skill = NslCompiler(catalog).compile(flow.SOURCE).skill
    r = rebind_skill(r, skill)
    r = replace(r, current_contract=changed, contract_evidence=flow._contract_evidence(changed),
                business_preconditions=replace(r.business_preconditions, contract_hash=changed.contract_hash))
    bindings = ApprovalResumeBindings(**dict(BASE['approval_bindings'], skill_semantic_hash=skill.semantic_hash,
                                            write_intent_hash=r.intent.write_intent_hash))
    old = dict(BASE['approval'])
    old.update(decision=ApprovalDecision(old['decision']), decided_at=datetime.fromisoformat(old['decided_at']),
               expires_at=datetime.fromisoformat(old['expires_at']))
    evidence = ApprovalEvidence(**old)
    class Proof:
        def verify(self, _):
            return True
    validation = ApprovalEvidenceValidator().validate(evidence, bindings, Proof(), RecordedApprovalClock(NOW))
    assert not validation.approval_gate_passed
    blocked = replace(r, execution_evidence=replace(r.execution_evidence, approval_status=validation.approval_status,
                                                  approval_evidence_valid=validation.approval_gate_passed))
    assert WriteGuard().authorize(blocked, Policy(r.policy_decision), now=NOW).eligibility is not PreWriteEligibility.ALLOWED
    evidence = replace(evidence, skill_semantic_hash=skill.semantic_hash, write_intent_hash=r.intent.write_intent_hash)
    validation = ApprovalEvidenceValidator().validate(evidence, bindings, Proof(), RecordedApprovalClock(NOW))
    assert validation.approval_gate_passed
    assert WriteGuard().authorize(r, Policy(r.policy_decision), now=NOW).eligibility is PreWriteEligibility.ALLOWED
    for line in (GATE / 'write-gate-normal-oracle.tsv').read_text().splitlines()[1:]:
        name, payload = line.split('\t')
        if 'recompiled-approved' in name:
            original = json.loads(bytes.fromhex(payload))
            assert NsoCodec.encode(skill).hex() == original['skill']
            assert r.intent.write_intent_hash == original['intent']['write_intent_hash']
            break
    else:
        raise AssertionError('immutable recompiled Oracle control missing')


def test_policy_port_cannot_rebind_both_current_principal_and_returned_decision():
    r = setup()
    effects = Effects(r)
    def mutate():
        fresh = with_principal(r, subject_id='changed-during-policy')
        r.context.request, r.context.security_context = fresh.context.request, fresh.context.security_context
        effects.policy.decision = replace(r.policy_decision, subject_id='changed-during-policy')
    effects.policy.callback = mutate
    with pytest.raises(WriteEligibilityError, match='POLICY_BINDING_MISMATCH'):
        asyncio.run(effects.run())
    assert len(effects.policy.calls) == 1
    assert effects.policy.calls[0].subject_id == BASE['principal']['subject_id']
    assert effects.events == ['policy'] and effects.records == []
