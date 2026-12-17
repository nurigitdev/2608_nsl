"""PYH-S11: retained summary evidence and governed WRITE terminal states."""
from __future__ import annotations

import asyncio
from contextlib import redirect_stdout
import dataclasses
from dataclasses import replace
from datetime import datetime, timedelta
from collections.abc import Mapping
from io import StringIO
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from nsl.core import (ApprovalDecision, ApprovalRequestId, ApprovalStatus, CheckStatus, CommitState,
                      Completeness, DataClassification, ExecutionStatus, INT, Presence, PreWriteEligibility,
                      RiskLevel, ValueEnvelope, VerificationStatus)
from nsl.ir import LetStatement, NsoCodec, canonical_json, ForeachStatement
from nsl.audit import AuditRecorder, InMemoryAuditSink, InMemorySnapshotStore
from nsl.approval import (ApprovalRequest, ApprovalEvidence, ApprovalSuspensionCoordinator,
                          ApprovalResumeCoordinator, ResumeToken, RecordedApprovalClock)
from nsl.checkpoints import CheckpointCoordinator
from nsl.idempotency import IdempotencyCoordinator, ProviderIdempotencyEvidence
from nsl.validation import WriteGuard, WriteGuardRequest
from nsl.verification import PostWriteVerifier, VerificationObservation
from nsl.runtime import RuntimeEngine, _ExecutionServices
from nsl.runtime_models import (CheckResult, EmitRecord, ExecutionContext, RuntimeErrorInfo,
                                ValidationSummary, ValidationSummaryStatus)
from nsl.tools import ToolContractCatalog, ToolResultEnvelope, tool_result_hash
from nsl.write_execution import (WriteNotCommitted, WriteOutcomeIdentity, WriteCommitted,
                                 TrustedCommitAwareWriteExecutor, TrustedWriteExecutionCoordinator,
                                 WriteExecutionCoordinator, WriteOutcomeCoordinator, WriteCallRequestBuilder)
from nsl.integration import RuntimeResultEnvelope
from tests import test_python_hardening_s09 as reference
from tests import test_v0_2_controlled_runtime as controlled

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'rust/crates/nsl-runtime/tests/fixtures'
R, h, NOW = reference.R, vars(controlled), controlled.NOW


def rows(name):
    return [line.split('\t') for line in (FIXTURES / name).read_text().splitlines()[1:]]


SUMMARY_ROWS = rows('runtime-summary-oracle.tsv')
CONTROLLED_ROWS = rows('controlled-runtime-oracle.tsv')


def summary_case(index):
    version, entry = [('1-0', 'read'), ('1-1', 'read'), ('1-1', 'prefix')][index // 4]
    count = index % 4
    return version, entry, count


async def observe_summary(index):
    version, entry, count = summary_case(index)
    out = StringIO()
    with redirect_stdout(out):
        await R.row('repeated-check', version, entry,
                    statements=(LetStatement('read-let', 'unused', R.g.read()), R.g.loop(body=(R.check(), R.g.emit()))),
                    bindings=R.g.bind(['list0', 'int1', 'int2', 'ints'][count]))
    return out.getvalue().strip().split('\t')


@pytest.mark.parametrize('index', range(12))
def test_twelve_oracle_summary_cases_preserve_all_evidence_and_finalize_once(index, monkeypatch):
    original = RuntimeEngine._result
    finalized, audits = [], []
    def finish(self, ctx, status, error=None):
        result = original(self, ctx, status, error)
        finalized.append((ctx, result))
        return result
    def sink():
        audit = InMemoryAuditSink()
        audits.append(audit)
        return audit
    monkeypatch.setattr(RuntimeEngine, '_result', finish)
    monkeypatch.setattr(R, 'InMemoryAuditSink', sink)
    actual, expected = asyncio.run(observe_summary(index)), SUMMARY_ROWS[index]
    assert actual[:-1] == expected[:-1]
    current, prior = json.loads(bytes.fromhex(actual[-1])), json.loads(bytes.fromhex(expected[-1]))
    assert len(finalized) == 1
    ctx, result = finalized[0]
    version, _, count = summary_case(index)
    assert result.checks == tuple(ctx.checks) and result.outputs == tuple(ctx.outputs)
    assert result.resources == ctx.usage()
    assert result.resources.tool_calls == 1
    assert result.resources.loop_iterations == result.resources.emitted_rows == count
    assert len(result.checks) == len(result.outputs) == count
    assert all(check.check_id == 'rule' for check in result.checks)
    assert all(row.values == {'value': 7} for row in result.outputs)
    if version == '1-1' and count > 1:
        assert prior[0] == ['exception', 'ValueError', 'check IDs must be unique non-empty strings']
        assert current[1:] == prior[1:]  # Authority, READs, measurement and clock observations.
        assert current[0][0] == 'ok'
        assert result.status is ExecutionStatus.FAILED and result.completeness is Completeness.PARTIAL
        assert result.error.code == 'NSL-E8001' and result.error.category == 'RUNTIME'
        assert result.error.message == 'Runtime validation summary could not be constructed.'
        assert result.validation is None and 'validation' not in result.to_data()
        assert RuntimeResultEnvelope(result).to_data()['runtime_result']['status'] == 'FAILED'
        names = [event.event_type for audit in audits for event in audit.events]
        assert names.count('EXECUTION_FAILED') == 1 and 'EXECUTION_COMPLETED' not in names
        assert all('check IDs' not in json.dumps(event.payload) for audit in audits for event in audit.events)
    else:
        assert current == prior
        assert result.status is ExecutionStatus.COMPLETED
        assert (result.validation is None) == (version == '1-0')


# Explicit maintenance host: current policy -> reservation -> CREATED, retaining
# the actual original request for S10. Frozen generator and expectations stay intact.
def plain(v):
 if isinstance(v,ValueEnvelope):return dict(value=encode_value(thaw(v.value)),type=v.type_info.to_data(),presence=v.presence,completeness=v.completeness,classification=v.classification,provenance_refs=list(v.provenance_refs))
 if isinstance(v,datetime):return v.isoformat()
 if dataclasses.is_dataclass(v):return {f.name:plain(getattr(v,f.name)) for f in dataclasses.fields(v)}
 if isinstance(v,Mapping):return {k:plain(x) for k,x in v.items()}
 if isinstance(v,(list,tuple)):return [plain(x) for x in v]
 if isinstance(v,(set,frozenset)):return sorted(v)
 return v

def thaw(v):
 if isinstance(v,Mapping):return {k:thaw(x) for k,x in v.items()}
 if isinstance(v,(list,tuple)):return [thaw(x) for x in v]
 return v

async def run(mode):
 catalog,contract,skill=h['_compiled']();request=h['_request']();tools=h['_read_tools'](catalog);engine=RuntimeEngine(catalog)
 prefix=await engine.execute_controlled_prefix(skill,request,tools,InMemoryAuditSink())
 ctx=CheckpointCoordinator().restore(prefix.checkpoint,skill,request)
 intent=await engine.prepare_controlled_write_intent(ctx,tools)
 approval=ApprovalRequest(tenant_id=ctx.tenant_id,execution_id=ctx.identity.execution_id,business_operation_id=intent.business_operation_id,approval_id=intent.approval_id,approval_request_id=ApprovalRequestId('approval-voucher-0063'),skill_id=skill.skill_id,skill_version=skill.skill_version,skill_semantic_hash=skill.semantic_hash,write_node_id=intent.node_id,tool_id=intent.tool_id,payload_hash=intent.payload_hash,write_intent_hash=intent.write_intent_hash,risk_level=RiskLevel.R3,message='Approve voucher draft',expires_at=NOW+timedelta(minutes=5),display_safe_summary={'document_type':'voucher-draft'},protected_payload_ref='approval-payload:0063',data_classification=DataClassification.CONFIDENTIAL)
 lifecycle=h['_LifecyclePort']()
 suspension=await ApprovalSuspensionCoordinator().suspend(ctx,approval,lifecycle,lifecycle,dataclasses.replace(h['_execution_evidence'](ctx),approval_status=ApprovalStatus.NOT_REQUESTED,approval_evidence_valid=False,current_policy_allowed=True,tool_preconditions_passed=True,business_preconditions_passed=True))
 proof=ApprovalEvidence(tenant_id=ctx.tenant_id,execution_id=ctx.identity.execution_id,business_operation_id=intent.business_operation_id,approval_id=intent.approval_id,approval_request_id=approval.approval_request_id,skill_semantic_hash=skill.semantic_hash,decision=ApprovalDecision.APPROVED,approver_id='finance-manager-0063',decided_at=NOW,expires_at=approval.expires_at,payload_hash=intent.payload_hash,write_intent_hash=intent.write_intent_hash,evidence_integrity='approval-signature:0063')
 resumed=await ApprovalResumeCoordinator().resume(token=ResumeToken(request.execution_id,intent.business_operation_id,suspension.checkpoint.checkpoint_version,proof),skill=skill,request=request,approval_id=intent.approval_id,write_node_id=intent.node_id,current_write_intent_hash=intent.write_intent_hash,current_payload_hash=intent.payload_hash,claim_id='claim-voucher-0063',checkpoint_port=lifecycle,verifier=h['_ApprovalVerifier'](),clock=RecordedApprovalClock(NOW+timedelta(seconds=1)))
 ctx=resumed.context;ce=h['_contract_evidence'](contract);pre=h['_business_precondition'](intent,contract);policy=h['_policy_decision'](intent,ctx,ce)
 provider_evidence=ProviderIdempotencyEvidence(contract.tool_id,contract.contract_hash,'PROVIDER_DEFINED','provider-idempotency:0063',NOW,NOW+timedelta(days=30),True)
 class CurrentPolicy:
  def authorize_write(self,request):return h['_policy_decision'](intent,ctx,ce)
 decision=WriteGuard().authorize(WriteGuardRequest(intent,ctx,ce,h['_execution_evidence'](ctx),None,pre,current_contract=contract),CurrentPolicy(),now=NOW)
 assert decision.eligibility is PreWriteEligibility.ALLOWED
 reservation=await IdempotencyCoordinator(h['_IdempotencyPort']()).reserve(intent=intent,context=ctx,contract=contract,provider_evidence=provider_evidence,now=NOW,required_until=NOW+timedelta(days=7))
 prepared=WriteCallRequestBuilder().build(intent=intent,context=ctx,contract_evidence=ce,reservation=reservation,approval_request_id='approval-voucher-0063',invocation_id='write-invocation-0063',business_preconditions=pre,trace_refs=('trace-voucher:0063',)).require_created()
 call=prepared.request
 events=[];requested=h['_WriteEvidencePort'](events);outcomes=h['_OutcomePort']()
 class Provider:
  calls=0
  async def execute(self,r):
   self.calls+=1
   if mode=='not-committed':return WriteNotCommitted(WriteOutcomeIdentity.from_request(r),'BUSINESS_REJECTED','provider confirmed no mutation')
   if mode=='unknown-commit':raise TimeoutError('synthetic uncertainty')
   return await h['_VoucherWritePort'](events).execute(r)
 provider=Provider();artifact,profile=h['_trust'](skill)
 commit=await TrustedCommitAwareWriteExecutor(TrustedWriteExecutionCoordinator(WriteExecutionCoordinator(provider,requested)),WriteOutcomeCoordinator(outcomes)).execute(artifact=artifact,profile=profile,trust_checked_at=NOW,prepared=prepared,decision=decision,context=ctx,requested_at=NOW,recorded_at=NOW+timedelta(seconds=2))
 class Read:
  calls=0
  async def read(self,r):
   self.calls+=1
   if mode=='verification-unknown':raise TimeoutError('synthetic READ timeout')
   return VerificationObservation(r.request_hash,r.business_reference,mode!='verification-failed','verification:0063',NOW+timedelta(seconds=3),None if mode!='verification-failed' else 'PROVIDER_STATE_MISMATCH')
 read=Read();verification=None
 if isinstance(commit.outcome,WriteCommitted):verification=await PostWriteVerifier().verify(commit.outcome.result,contract,ctx,read,original_request=call)
 result=await engine.complete_controlled_execution(context=ctx,approval_request_id='approval-voucher-0063',commit=commit,verification=verification,tools=tools,audit_sink=InMemoryAuditSink())
 return dict(case=mode,result=result.to_data(),semantic=result.semantic_view(),write_calls=provider.calls,verification_calls=read.calls,read_calls=tools.call_count,journal_entries=len(ctx.writes.entries),automatic_retry_allowed=commit.automatic_retry_allowed,requested=[plain(r) for r in requested.records],outcomes=[plain(r) for r in outcomes.records])



@pytest.mark.parametrize('row', CONTROLLED_ROWS)
def test_five_full_controlled_flows_match_oracle_except_approved_terminal_state(row):
    case, expected = row
    prior, actual = json.loads(bytes.fromhex(expected)), asyncio.run(run(case))
    assert actual['write_calls'] == 1 and actual['automatic_retry_allowed'] is False
    if case in {'verification-failed', 'verification-unknown'}:
        for key in ['result', 'semantic']:
            expected_result = dict(prior[key], status='RECONCILIATION_REQUIRED', completeness='PARTIAL')
            assert actual[key] == expected_result
            assert actual[key]['error'] is None and actual[key]['write']['commit_state'] == 'COMMITTED'
        assert {k:v for k,v in actual.items() if k not in {'result','semantic'}} == {k:v for k,v in prior.items() if k not in {'result','semantic'}}
        assert actual['result']['outputs'] == []
    else:
        assert actual == prior


def check(check_id='same', status=CheckStatus.PASS):
    return CheckResult(check_id, status, 'ERROR', 'safe test message', 'condition',
                       Presence.PRESENT, Completeness.COMPLETE, (), None)


def context():
    _, _, skill = controlled._compiled()
    ctx = ExecutionContext(skill, controlled._request())
    ctx.checks.extend([check(), check()])
    ctx.outputs.extend([EmitRecord({'value': ValueEnvelope.complete(7, INT)})] * 2)
    ctx.resources.tool_calls, ctx.resources.loop_iterations, ctx.resources.emitted_rows = 1, 2, 2
    return ctx


@pytest.mark.parametrize('bad_checks', [(check(),check()), (check(''),), (check(status='BAD'),)])
@pytest.mark.parametrize('status', [ExecutionStatus.COMPLETED, ExecutionStatus.FAILED, ExecutionStatus.RECONCILIATION_REQUIRED])
def test_unavailable_summary_preserves_original_checks_outputs_resources(bad_checks, status):
    ctx = context();ctx.checks[:] = bad_checks
    with pytest.raises((ValueError, TypeError)):
        ValidationSummary.from_checks(tuple(ctx.checks))
    result = RuntimeEngine(ToolContractCatalog(()))._result(ctx, status)
    assert result.status is (ExecutionStatus.FAILED if status is ExecutionStatus.COMPLETED else status)
    assert result.validation is None and result.error.code == 'NSL-E8001'
    assert result.checks == tuple(ctx.checks) and result.outputs == tuple(ctx.outputs) and result.resources == ctx.usage()


@pytest.mark.parametrize('status', [s for s in ExecutionStatus if s is not ExecutionStatus.COMPLETED])
@pytest.mark.parametrize('bad_checks', [(check(),check()), (check(status='BAD'),)])
def test_existing_failure_status_error_detail_and_evidence_are_preserved(status, bad_checks):
    ctx = context();ctx.checks[:] = bad_checks
    error = RuntimeErrorInfo('NSL-E8002', 'RUNTIME', 'original safe error', 'original-node', 'ORIGINAL_DETAIL')
    result = RuntimeEngine(ToolContractCatalog(()))._result(ctx, status, error)
    assert result.status is status and result.error is error and result.validation is None
    assert result.checks == tuple(ctx.checks) and result.outputs == tuple(ctx.outputs) and result.resources == ctx.usage()


@pytest.mark.parametrize('kind', ['committed', 'not-committed', 'unknown-commit'])
def test_summary_failure_during_controlled_completion_keeps_commit_and_evidence(kind):
    engine, tools, _, ctx, intent = controlled._prepared_context()
    ctx.checks.append(ctx.checks[0])
    if kind == 'committed':
        commit, verification = controlled._committed(intent)
        status = ExecutionStatus.RECONCILIATION_REQUIRED
    else:
        commit, verification = controlled._not_committed(intent, unknown=kind=='unknown-commit'), None
        status = commit.execution_status
    before = tuple(ctx.checks), tuple(ctx.writes.entries), tools.call_count
    audit = InMemoryAuditSink()
    result = asyncio.run(engine.complete_controlled_execution(context=ctx, approval_request_id='approval-voucher-0063',
                         commit=commit, verification=verification, tools=tools, audit_sink=audit))
    assert result.status is status and result.write == commit.write_summary
    assert result.error.code == 'NSL-E8001' and result.validation is None
    assert result.approval.approval_request_id == 'approval-voucher-0063'
    assert result.verification == (None if verification is None else verification.to_summary())
    assert result.checks == before[0] and tuple(ctx.writes.entries) == before[1] and tools.call_count == before[2]
    assert [event.event_type for event in audit.events].count('EXECUTION_FAILED') == 1
    assert result.completeness is Completeness.PARTIAL


@pytest.mark.parametrize('status', [VerificationStatus.FAILED, VerificationStatus.UNKNOWN])
@pytest.mark.parametrize('reason', ['BUSINESS_MISMATCH', 'VERIFICATION_OBSERVATION_STALE'])
def test_unconfirmed_verification_preserves_reason_evidence_without_suffix_or_retry(status, reason):
    engine, tools, _, ctx, intent = controlled._prepared_context()
    commit, verification = controlled._committed(intent)
    verification = replace(verification, status=status, reason_code=reason)
    before = (tuple(ctx.checks), tuple(ctx.outputs), ctx.usage(), tuple(ctx.writes.entries), tools.call_count)
    result = asyncio.run(engine.complete_controlled_execution(context=ctx, approval_request_id='approval-voucher-0063',
                         commit=commit, verification=verification, tools=tools, audit_sink=InMemoryAuditSink()))
    assert result.status is ExecutionStatus.RECONCILIATION_REQUIRED and result.write.commit_state is CommitState.COMMITTED
    assert result.error is None and result.verification == verification.to_summary()
    assert (result.checks, result.outputs, result.resources, tuple(ctx.writes.entries), tools.call_count) == before


def test_original_failure_audit_occurs_once_and_never_retries_summary(monkeypatch):
    ctx = context();ctx.current_node_id='current-node'
    audit = AuditRecorder(InMemoryAuditSink(), ctx.request.data_policy, execution_id=ctx.request.execution_id,
                          skill_id=ctx.skill.skill_id, skill_version=ctx.skill.skill_version,
                          semantic_hash=ctx.skill.semantic_hash, runtime_version='0.2.1', principal=ctx.request.principal)
    sink = audit.sink
    calls = []
    original = ValidationSummary.from_checks
    def counted(checks):
        calls.append(checks)
        return original(checks)
    monkeypatch.setattr(ValidationSummary, 'from_checks', counted)
    result = RuntimeEngine(ToolContractCatalog(()))._failed(ctx, _ExecutionServices(audit, None), 'NSL-E8001', 'RUNTIME', 'original error', detail_code='OLD_DETAIL')
    assert len(calls) == 1 and result.error.message == 'original error' and result.error.detail_code == 'OLD_DETAIL'
    assert [event.event_type for event in sink.events] == ['EXECUTION_FAILED']
    assert sink.events[0].payload['node_id'] == 'current-node'


@pytest.mark.parametrize('detail', ['VALIDATION_SUMMARY_UNAVAILABLE', 'ORIGINAL_DETAIL', None])
@pytest.mark.parametrize('available', [True, False])
def test_only_explicitly_unavailable_validation_is_omitted_from_extended_wire(detail, available):
    ctx = context()
    result = RuntimeEngine(ToolContractCatalog(()))._result(ctx, ExecutionStatus.COMPLETED)
    commit, verification = controlled._committed(controlled._prepared_context()[-1])
    result = replace(result, status=ExecutionStatus.RECONCILIATION_REQUIRED, write=commit.write_summary,
                     verification=verification.to_summary(),
                     validation=ValidationSummary.from_checks(()) if available else None,
                     error=RuntimeErrorInfo('NSL-E8001', 'RUNTIME', 'safe message', detail_code=detail))
    wire, semantic = result.to_data(), result.semantic_view()
    assert wire['schema_version'] == '1.1'
    omitted = not available and detail == 'VALIDATION_SUMMARY_UNAVAILABLE'
    assert ('validation' not in wire) == omitted
    assert ('validation' not in semantic) == omitted
    assert json.loads(result.to_json()) == wire


def test_actual_worker_publishes_failed_progress_and_retained_summary_evidence():
    from nsl.integration import (SkillExecutionJob, ResolvedSkill, StructuredInputs, InputProvenance, InputSource,
                                 StructuredRuntimeContext, VerifiedPrincipalContext, ExplicitDataHandlingPolicy,
                                 InMemoryProgressSink, ProgressState)
    from nsl.worker import SkillExecutionWorker
    skill = NsoCodec.decode(bytes.fromhex(SUMMARY_ROWS[6][3]))
    collection, loops, emitted, tools, duration = map(int, SUMMARY_ROWS[6][11].split(','))
    skill = replace(skill, limits=replace(skill.limits, collection_size=collection,
                    loop_iterations=loops, emitted_rows=emitted, tool_calls=tools,
                    duration_ms=duration)).with_computed_hash()
    assert skill.semantic_hash == SUMMARY_ROWS[6][-2]
    input_name = skill.inputs[0].name
    principal = replace(controlled._request().principal,
                        scopes=controlled._request().principal.scopes | frozenset({'read'}))
    job = SkillExecutionJob(execution_id='summary-worker', skill_id=skill.skill_id, skill_version=skill.skill_version,
                            expected_semantic_hash=skill.semantic_hash, inputs=StructuredInputs({input_name:[1,2]}),
                            input_provenance=InputProvenance({input_name:InputSource.USER}),
                            runtime_context=StructuredRuntimeContext({}), principal=VerifiedPrincipalContext(principal),
                            data_policy=ExplicitDataHandlingPolicy(controlled._request().data_policy))
    class Resolver:
        def resolve(self, skill_id, skill_version):
            return ResolvedSkill(skill, 'sha256:'+'f'*64, None)
    class Provider:
        calls = 0
        async def execute(self, request):
            self.calls += 1
            return ToolResultEnvelope(request.invocation_id, request.tool_id, request.tool_version, 7, INT,
                                      Presence.PRESENT, Completeness.COMPLETE, DataClassification.INTERNAL,
                                      tool_result_hash(7), None)
    class Clock:
        def monotonic_ns(self):
            return 0
    progress, provider, audit = InMemoryProgressSink(), Provider(), InMemoryAuditSink()
    worker = SkillExecutionWorker(runtime=RuntimeEngine(ToolContractCatalog((R.g.contract('Int'), R.g.contract(inner=True))), runtime_clock=Clock()),
                                  resolver=Resolver(), tools=provider, audit_sink=audit,
                                  snapshot_store=InMemorySnapshotStore(), progress_sink=progress)
    envelope = asyncio.run(worker.execute(job))
    result = envelope.runtime_result
    assert result.status is ExecutionStatus.FAILED and result.error.code == 'NSL-E8001', result.error
    assert result.validation is None and len(result.checks) == len(result.outputs) == 2
    assert provider.calls == 1 and result.resources.tool_calls == 1
    assert progress.events[-1].state is ProgressState.FAILED
    assert progress.events[-1].runtime_status == 'FAILED' and progress.events[-1].error_code == 'NSL-E8001'
    assert all(event.state is not ProgressState.COMPLETED for event in progress.events)
    assert json.loads(envelope.to_bytes())['runtime_result']['checks'] == result.to_data()['checks']
