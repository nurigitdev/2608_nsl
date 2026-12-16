"""PYH-S07: authenticate before claim and bind its returned checkpoint."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime
import json
from pathlib import Path

import pytest

from nsl.approval import (
    ApprovalEvidence, ApprovalResumeCoordinator, ResumeClaimError, ResumeToken,
)
from nsl.checkpoints import CheckpointCoordinator, CheckpointError, ExecutionCheckpoint, _state_payload
from nsl.core import ApprovalDecision, DataClassification, PayloadHash
from nsl.ir import NsoCodec
from nsl.runtime_models import ExecutionRequest
from nsl.security import (
    AuthorizationError, DataHandlingPolicy, ExecutionPrincipal, PrincipalVerification,
)


ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'rust/crates/nsl-runtime/tests/fixtures'
ROWS = {}
for name in ('resumes-oracle.tsv', 'resumes-exceptions.tsv'):
    for line in (FIXTURES / name).read_text().splitlines()[1:]:
        version, case, encoded = line.split('\t')
        ROWS[version, case] = json.loads(bytes.fromhex(encoded))


class RuntimeClock:
    def __init__(self):
        self.calls = 0

    def monotonic_ns(self):
        self.calls += 1
        return 1_000_000_000


class RestoreCounter(CheckpointCoordinator):
    def __init__(self, error=None):
        super().__init__()
        self.calls = 0
        self.error = error
        self.context = None

    def restore(self, *args):
        self.calls += 1
        if self.error is not None:
            raise self.error
        self.context = super().restore(*args)
        return self.context


class Store:
    """In-memory atomic ownership; no provider or operating persistence."""
    def __init__(self, cp, mode='pass'):
        self.cp = self.returned = cp
        self.mode = mode
        self.events = []
        self.arguments = []
        self.state = 'AVAILABLE'
        self.owner = None
        self.latest = cp.checkpoint_version
        self.error = RuntimeError('private cleanup transport')

    async def claim(self, execution, version, claim):
        self.events.append('claim')
        self.arguments.append(('claim', execution, version, claim))
        if self.mode == 'claim-before':
            raise RuntimeError('private claim transport')
        if (execution, version) != (self.cp.execution_id, self.cp.checkpoint_version) or version != self.latest:
            raise ResumeClaimError('stale checkpoint version')
        if self.state == 'LIVE':
            raise ResumeClaimError('checkpoint already has a live claim')
        if self.state == 'CONSUMED':
            raise ResumeClaimError('checkpoint already consumed')
        self.state, self.owner = 'LIVE', claim
        if self.mode == 'claim-after':
            raise RuntimeError('private claim transport')
        return self.returned

    async def release(self, *args):
        await self.finish('release', 'AVAILABLE', *args)

    async def consume(self, *args):
        await self.finish('consume', 'CONSUMED', *args)

    async def finish(self, op, target, execution, version, claim):
        self.events.append(op)
        self.arguments.append((op, execution, version, claim))
        if self.mode in (op + '-before', 'error-' + op + '-before'):
            raise self.error
        if (execution, version) != (self.cp.execution_id, self.cp.checkpoint_version) or self.state != 'LIVE' or self.owner != claim:
            raise ResumeClaimError('claim ownership mismatch')
        self.state, self.owner = target, None
        if self.mode in (op + '-after', 'error-' + op + '-after'):
            raise self.error


class Verifier:
    def __init__(self, store, mode='true'):
        self.store, self.mode, self.calls = store, mode, 0
        self.error = OSError('private verifier transport')

    def verify(self, evidence):
        self.calls += 1
        self.store.events.append('verify')
        if self.mode == 'error':
            self.mode = 'true'
            raise self.error
        return self.mode != 'false'


class Clock:
    def __init__(self, store, value, failed=False):
        self.store, self.value, self.failed, self.calls = store, value, failed, 0
        self.error = OSError('private clock transport')

    def now(self):
        self.calls += 1
        self.store.events.append('clock')
        if self.failed:
            self.failed = False
            raise self.error
        return self.value


def resign(cp, **changes):
    fields = {k: getattr(cp, k) for k in (
        'execution_id', 'business_operation_id', 'checkpoint_version', 'skill_id',
        'skill_version', 'semantic_hash', 'ir_version', 'runtime_version', 'state_payload',
    )}
    fields.update(changes)
    return ExecutionCheckpoint.create(**fields)


def setup(version, case='pass'):
    record = ROWS[version, case]
    inp = record['input']
    cp = ExecutionCheckpoint.from_bytes(bytes.fromhex(inp['checkpoint']))
    security = json.loads(cp.state_payload)['security']
    p = dict(security['principal'])
    p.update(roles=frozenset(p['roles']), scopes=frozenset(p['scopes']), verification=PrincipalVerification(p['verification']))
    principal = ExecutionPrincipal(**p)
    if case.startswith('principal-change-'):
        field = case.removeprefix('principal-change-')
        value = {'tenant_id': 'other', 'subject_id': 'other', 'actor_type': 'SERVICE',
                 'roles': frozenset({'other'}), 'scopes': frozenset({'other'}),
                 'auth_context_ref': 'other', 'on_behalf_of': 'other'}[field]
        principal = replace(principal, **{field: value})
    policy = dict(security['data_policy'])
    policy['max_trace_classification'] = DataClassification(policy['max_trace_classification'])
    if case == 'policy-change':
        policy['snapshot_retention_days'] = 31
    request = ExecutionRequest(
        cp.execution_id, {'year': 2026}, {'user': {'team_id': 'TEAM-FINANCE'}}, principal,
        DataHandlingPolicy(**policy), cp.business_operation_id,
    )
    skill = NsoCodec.decode((ROOT / f'compatibility/v0_2_1/nso/ir-{version}-canonical/expected.nso').read_bytes())
    e = dict(inp['evidence'])
    e.update(decision=ApprovalDecision(e['decision']), decided_at=datetime.fromisoformat(e['decided_at']),
             expires_at=None if e['expires_at'] is None else datetime.fromisoformat(e['expires_at']))
    token = ResumeToken(inp['token_execution'], inp['token_business'], inp['token_version'], ApprovalEvidence(**e))
    store = Store(cp, case)
    if case == 'stale':
        store.latest += 1
    if case == 'live':
        store.state, store.owner = 'LIVE', 'other-claim'
    if case == 'consumed':
        store.state = 'CONSUMED'
    if case == 'returned-version':
        store.returned = resign(cp, checkpoint_version=2)
    if case in ('returned-execution', 'returned-business'):
        store.returned = resign(cp, **{'execution_id' if case == 'returned-execution' else 'business_operation_id': 'other'})
    verifier = Verifier(store, 'error' if case in ('verifier-error', 'error-release-before', 'error-release-after') else
                        'false' if case in ('invalid-proof', 'proof-retry', 'release-before', 'release-after') else 'true')
    clock, runtime, checkpoints = Clock(store, datetime.fromisoformat(inp['now']), case == 'clock-error'), RuntimeClock(), RestoreCounter()
    args = dict(token=token, skill=skill, request=request, approval_id=inp['approval_id'],
                write_node_id=inp['write_node_id'], current_write_intent_hash=inp['current_intent'],
                current_payload_hash=PayloadHash(inp['current_payload']), claim_id=inp['claim_id'],
                checkpoint_port=store, verifier=verifier, clock=clock, runtime_clock=runtime)
    return args, store, verifier, clock, runtime, checkpoints


def resume(args, checkpoints):
    return asyncio.run(ApprovalResumeCoordinator(checkpoints=checkpoints).resume(**args))


@pytest.mark.parametrize(('version', 'case'), sorted(ROWS))
def test_original_resume_observations_and_named_differences(version, case):
    args, store, verifier, clock, runtime, checkpoints = setup(version, case)
    for attempt, original in enumerate(ROWS[version, case]['observations']):
        if attempt and case == 'proof-retry':
            verifier.mode = 'true'
        cause = None
        try:
            result = resume(args, checkpoints)
            v = result.validation
            outcome = ['ok', {'validation': v.validation.value, 'approval_status': v.approval_status.value,
                              'reason_code': v.reason_code}, v.approval_gate_passed, v.requires_reapproval,
                       result.claim_consumed, _state_payload(result.context, result.context.checkpoint.checkpoint_version).hex(),
                       result.checkpoint.to_bytes().hex(), result.claim_id]
        except Exception as error:
            outcome, cause = ['error', type(error).__name__, str(error)], error.__cause__
        observed = dict(outcome=outcome, events=list(store.events), store_state=store.state, owner=store.owner,
                        verifier_calls=verifier.calls, clock_calls=clock.calls, runtime_calls=runtime.calls)
        if case in ('principal-unverified', 'principal-actor'):
            assert outcome[:2] == ['error', 'AuthorizationError']
            assert checkpoints.calls == verifier.calls == clock.calls == runtime.calls == 0
            assert store.events == [] and store.state == 'AVAILABLE' and store.owner is None
        elif case == 'returned-version':
            assert outcome == ['error', 'CheckpointError', '$.checkpoint_version: checkpoint binding mismatch']
            assert checkpoints.calls == verifier.calls == clock.calls == runtime.calls == 0
            assert store.events == ['claim', 'release'] and store.state == 'AVAILABLE' and store.owner is None
        elif case in ('error-release-before', 'error-release-after'):
            assert outcome == ['error', 'OSError', 'private verifier transport']
            assert cause is store.error
            assert {k: v for k, v in observed.items() if k != 'outcome'} == {k: v for k, v in original.items() if k != 'outcome'}
        else:
            assert observed == original


INVALID_PRINCIPALS = [
    {'verification': PrincipalVerification.UNVERIFIED}, {'verification': 'VERIFIED'},
    {'tenant_id': ''}, {'subject_id': ''}, {'actor_type': 'INVALID-ACTOR'},
    {'auth_context_ref': ''}, {'roles': set()}, {'roles': frozenset({''})},
    {'scopes': set()}, {'scopes': frozenset({7})}, {'on_behalf_of': ''},
    {'tenant_id': 'Bearer SYNTHETIC_TEST_ONLY'}, {'subject_id': 'Bearer SYNTHETIC_TEST_ONLY'},
    {'auth_context_ref': 'Bearer SYNTHETIC_TEST_ONLY'}, {'roles': frozenset({'Bearer SYNTHETIC_TEST_ONLY'})},
    {'scopes': frozenset({'Bearer SYNTHETIC_TEST_ONLY'})}, {'on_behalf_of': 'Bearer SYNTHETIC_TEST_ONLY'},
]


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize('changes', INVALID_PRINCIPALS)
def test_invalid_current_principal_never_acquires_or_restores(version, changes):
    args, store, verifier, clock, runtime, checkpoints = setup(version)
    args['request'] = replace(args['request'], principal=replace(args['request'].principal, **changes))
    before = store.cp.to_bytes()
    with pytest.raises(AuthorizationError) as caught:
        resume(args, checkpoints)
    assert 'SYNTHETIC_TEST_ONLY' not in str(caught.value)
    assert store.events == store.arguments == []
    assert checkpoints.calls == verifier.calls == clock.calls == runtime.calls == 0
    assert store.state == 'AVAILABLE' and store.owner is None and store.cp.to_bytes() == before


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize('principal', [None, object()])
def test_wrong_principal_type_is_rejected_before_claim(version, principal):
    args, store, verifier, clock, runtime, checkpoints = setup(version)
    args['request'] = replace(args['request'], principal=principal)
    with pytest.raises(TypeError, match='principal must be an ExecutionPrincipal'):
        resume(args, checkpoints)
    assert store.events == []
    assert checkpoints.calls == verifier.calls == clock.calls == runtime.calls == 0


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize('field', ['execution_id', 'business_operation_id', 'checkpoint_version'])
@pytest.mark.parametrize('failure', ['pass', 'release-before', 'release-after'])
def test_claimed_identity_is_checked_before_restore_and_release_uses_original_token(version, field, failure):
    args, store, verifier, clock, runtime, checkpoints = setup(version)
    store.mode = failure
    value = 2 if field == 'checkpoint_version' else 'Bearer SYNTHETIC_TEST_ONLY'
    store.returned = resign(store.cp, **{field: value})
    returned_before, original_before = store.returned.to_bytes(), store.cp.to_bytes()
    with pytest.raises(CheckpointError) as caught:
        resume(args, checkpoints)
    assert str(caught.value) == f'$.{field}: checkpoint binding mismatch'
    assert 'SYNTHETIC_TEST_ONLY' not in str(caught.value)
    assert caught.value.__cause__ is (None if failure == 'pass' else store.error)
    assert checkpoints.calls == verifier.calls == clock.calls == runtime.calls == 0
    assert store.events == ['claim', 'release']
    token = args['token']
    assert store.arguments == [(op, token.execution_id, token.checkpoint_version, args['claim_id']) for op in ('claim', 'release')]
    assert store.state == ('LIVE' if failure == 'release-before' else 'AVAILABLE')
    assert store.owner == (args['claim_id'] if failure == 'release-before' else None)
    assert store.cp.to_bytes() == original_before and store.returned.to_bytes() == returned_before


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize('bad_version', [None, False, True, 0, -1, 1.0, 2, 10**40])
def test_claim_version_aliases_and_boundaries_are_rejected_before_restore(version, bad_version):
    args, store, verifier, clock, runtime, checkpoints = setup(version)
    # Model constructors reject these aliases; emulate a broken port/tampered object.
    store.returned = resign(store.cp)
    object.__setattr__(store.returned, 'checkpoint_version', bad_version)
    with pytest.raises(CheckpointError, match=r'\$\.checkpoint_version: checkpoint binding mismatch'):
        resume(args, checkpoints)
    assert store.events == ['claim', 'release']
    assert checkpoints.calls == verifier.calls == clock.calls == runtime.calls == 0


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize('returned', [None, object()])
def test_malformed_claim_return_is_released_before_any_restore(version, returned):
    args, store, verifier, clock, runtime, checkpoints = setup(version)
    store.returned = returned
    with pytest.raises(CheckpointError, match=r'\$\.checkpoint: expected an ExecutionCheckpoint'):
        resume(args, checkpoints)
    assert store.events == ['claim', 'release'] and store.state == 'AVAILABLE'
    assert checkpoints.calls == verifier.calls == clock.calls == runtime.calls == 0


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize('source', ['restore', 'verifier', 'clock'])
@pytest.mark.parametrize('failure', ['release-before', 'release-after'])
def test_cleanup_failure_preserves_original_exception_object_and_cleanup_cause(version, source, failure):
    args, store, verifier, clock, runtime, checkpoints = setup(version)
    store.mode = failure
    primary = ValueError('synthetic original boundary failure')
    if source == 'restore':
        checkpoints.error = primary
    elif source == 'verifier':
        verifier.mode, verifier.error = 'error', primary
    else:
        clock.failed, clock.error = True, primary
    with pytest.raises(ValueError) as caught:
        resume(args, checkpoints)
    assert caught.value is primary and caught.value.__cause__ is store.error
    assert str(caught.value) == 'synthetic original boundary failure'
    assert store.events[-1] == 'release' and 'consume' not in store.events
    assert store.state == ('LIVE' if failure == 'release-before' else 'AVAILABLE')
    if failure == 'release-after':
        store.mode, checkpoints.error = 'pass', None
        result = resume(args, checkpoints)
        assert result.claim_consumed and result.validation.approval_gate_passed
    else:
        with pytest.raises(ResumeClaimError, match='live claim'):
            resume(args, checkpoints)


@pytest.mark.parametrize('version', ['1-0', '1-1'])
def test_token_binding_precedence_and_valid_service_principal_are_preserved(version):
    args, store, verifier, clock, runtime, checkpoints = setup(version)
    args['request'] = replace(args['request'], principal=replace(args['request'].principal, verification=PrincipalVerification.UNVERIFIED))
    args['token'] = replace(args['token'], execution_id='other')
    with pytest.raises(ValueError, match='ResumeToken.execution_id binding mismatch'):
        resume(args, checkpoints)
    assert store.events == []
    args, store, verifier, clock, runtime, checkpoints = setup(version)
    request = replace(args['request'], principal=replace(args['request'].principal, actor_type='SERVICE'))
    state = json.loads(store.cp.state_payload)
    state['security']['principal']['actor_type'] = 'SERVICE'
    from nsl.ir import canonical_json
    store.cp = store.returned = resign(store.cp, state_payload=canonical_json(state))
    args['request'] = request
    result = resume(args, checkpoints)
    assert result.claim_consumed and result.validation.approval_gate_passed


@pytest.mark.parametrize('version', ['1-0', '1-1'])
def test_concurrent_and_duplicate_resume_have_one_restore_proof_and_consume(version):
    args, initial, verifier, clock, runtime, checkpoints = setup(version)

    class YieldingStore(Store):
        async def claim(self, *arguments):
            cp = await super().claim(*arguments)
            await asyncio.sleep(0)
            return cp

    store = YieldingStore(initial.cp)
    args['checkpoint_port'] = store
    verifier.store = clock.store = store

    async def competing():
        coordinator = ApprovalResumeCoordinator(checkpoints=checkpoints)
        return await asyncio.gather(coordinator.resume(**args),
                                    coordinator.resume(**dict(args, claim_id='other-claim')),
                                    return_exceptions=True)

    results = asyncio.run(competing())
    assert sum(isinstance(r, ResumeClaimError) for r in results) == 1
    assert sum(not isinstance(r, Exception) and r.claim_consumed for r in results) == 1
    assert store.events == ['claim', 'claim', 'verify', 'clock', 'consume']
    assert checkpoints.calls == verifier.calls == clock.calls == runtime.calls == 1
    assert store.state == 'CONSUMED' and store.owner is None
    with pytest.raises(ResumeClaimError, match='already consumed'):
        resume(args, checkpoints)
    assert checkpoints.calls == verifier.calls == clock.calls == runtime.calls == 1
