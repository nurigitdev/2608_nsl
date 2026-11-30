"""R9-S06 full Runtime differential/fault exit gate.
Python3.12 -I -B SCRIPT ARCHIVE. Synthetic host adapters only.
"""
import asyncio,sys,runpy,dataclasses,json
from pathlib import Path
from datetime import datetime,timedelta
from collections.abc import Mapping
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.core import *
from nsl.ir import NsoCodec,canonical_json,encode_value
from nsl.runtime import RuntimeEngine
from nsl.checkpoints import CheckpointCoordinator
from nsl.approval import *
from nsl.validation import *
from nsl.idempotency import *
from nsl.write_execution import *
from nsl.verification import *
from nsl.audit import InMemoryAuditSink
h=runpy.run_path(str(Path(sys.argv[1])/'tests/test_v0_2_controlled_runtime.py'));NOW=h['NOW']
PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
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

async def run(c):
 mode=c['mode']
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
 events=['policy'];counts=dict(writes=0,mutations=0,cleanups=0,verification=0)
 class Reservation:
  async def reserve(self,r):
   events.append('reserve')
   return IdempotencyReservation(IdempotencyDisposition.CONFLICT if c['disposition']=='conflict' else IdempotencyDisposition.REUSED if c['disposition'] in ('reused','pending') else IdempotencyDisposition.CREATED,r,'result:original' if c['disposition']=='reused' else None)
 class Requested:
  records=[]
  async def record_requested(self,r):
   events.append('requested');self.records.append(r)
   return WriteRequestedReceipt(r.record_hash,'write-request:0063',r.requested_at,True)
 class Outcomes:
  records=[]
  async def record_outcome(self,r):
   events.append('outcome');self.records.append(r)
   return WriteOutcomeReceipt(r.record_hash,'write-outcome:0063',r.recorded_at)
 requested=Requested();outcomes=Outcomes();phase='idempotency'
 provider_evidence=ProviderIdempotencyEvidence(contract.tool_id,contract.contract_hash,'PROVIDER_DEFINED','provider-idempotency:0063',NOW,NOW+timedelta(days=30),True)
 decision=WriteGuard().evaluate(WriteGuardRequest(intent,ctx,ce,h['_execution_evidence'](ctx),policy,pre),now=NOW)
 try:
  reservation=await IdempotencyCoordinator(Reservation()).reserve(intent=intent,context=ctx,contract=contract,provider_evidence=provider_evidence,now=NOW,required_until=NOW+timedelta(days=7))
  call=WriteCallRequestBuilder().build(intent=intent,context=ctx,contract_evidence=ce,reservation=reservation,approval_request_id='approval-voucher-0063',invocation_id='write-invocation-0063',business_preconditions=pre,trace_refs=('trace-voucher:0063',))
 except Exception as e:
  return dict(config=c,phase=phase,error_code=getattr(e,'detail_code',None),error_type=type(e).__name__,result=None,semantic=None,events=events,**counts,requested=[],outcomes=[],journal=[],requested_hashes=[],outcome_hashes=[],automatic_retry_allowed=False)
 started=asyncio.Event()
 def returned(r):
  if mode=='committed':
   return WriteCommitted(WriteResultEnvelope(WriteOutcomeIdentity.from_request(r),ValueEnvelope.complete({'voucher_no':'V-20261021-0063'},h['VOUCHER_DRAFT'],DataClassification.CONFIDENTIAL),'V-20261021-0063','provider-tx-voucher-0063',NOW+timedelta(seconds=2),('provider-commit:0063',)))
  if mode=='not-committed':return WriteNotCommitted(WriteOutcomeIdentity.from_request(r),'BUSINESS_REJECTED','provider confirmed no mutation')
  if mode=='unknown-report':return WriteCommitUnknown(WriteOutcomeIdentity.from_request(r),'PROVIDER_STATUS_UNKNOWN','provider cannot determine mutation')
  if mode=='malformed':return object()
  raise {'timeout-error':TimeoutError('synthetic timeout'),'connection-error':ConnectionError('synthetic connection loss'),'cancelled-error':asyncio.CancelledError('synthetic cancellation'),'propagate':asyncio.CancelledError('synthetic cancellation'),'exception-error':RuntimeError('synthetic provider error'),'cleanup-error':RuntimeError('synthetic cleanup error')}[mode]
 class Provider:
  async def operation(self,r):
   events.append('provider');counts['writes']+=1
   if c['mutate']:counts['mutations']+=1;events.append('possible-mutation')
   started.set()
   if c['trigger']=='direct':return returned(r)
   try:await asyncio.Event().wait()
   except asyncio.CancelledError:
    events.extend(('cancel-received','cleanup-started'))
    for _ in range(c['cleanup_turns']):await asyncio.sleep(0)
    counts['cleanups']+=1;events.append('cleanup-completed');return returned(r)
  async def execute(self,r):
   if c['trigger']=='timeout':return await asyncio.wait_for(self.operation(r),timeout=0.001)
   return await self.operation(r)
 artifact,profile=h['_trust'](skill)
 executor=TrustedCommitAwareWriteExecutor(TrustedWriteExecutionCoordinator(WriteExecutionCoordinator(Provider(),requested)),WriteOutcomeCoordinator(outcomes))
 task=asyncio.create_task(executor.execute(artifact=artifact,profile=profile,trust_checked_at=NOW,request=call,decision=decision,context=ctx,requested_at=NOW,recorded_at=NOW+timedelta(seconds=2)))
 if c['trigger']=='cancel':await started.wait();task.cancel()
 commit=await task
 class Read:
  async def read(self,r):
   events.append('verification');counts['verification']+=1
   if c['verification']=='unknown':raise TimeoutError('synthetic READ timeout')
   return VerificationObservation(r.request_hash,r.business_reference,c['verification']!='failed','verification:0063',NOW+timedelta(seconds=3),None if c['verification']!='failed' else 'PROVIDER_STATE_MISMATCH')
 verification=None
 if isinstance(commit.outcome,WriteCommitted):verification=await PostWriteVerifier().verify(commit.outcome.result,contract,ctx,Read())
 result=await engine.complete_controlled_execution(context=ctx,approval_request_id='approval-voucher-0063',commit=commit,verification=verification,tools=tools,audit_sink=InMemoryAuditSink())
 return dict(config=c,phase='result',error_code=None,error_type=None,result=result.to_data(),semantic=result.semantic_view(),events=events,**counts,requested=plain(requested.records),outcomes=plain(outcomes.records),journal=plain(ctx.writes.entries),requested_hashes=[r.record_hash for r in requested.records],outcome_hashes=[r.record_hash for r in outcomes.records],automatic_retry_allowed=commit.automatic_retry_allowed)

async def main():
 print('# Python Oracle '+PIN)
 cases=[]
 for mutate in (False,True):
  for mode in ('committed','not-committed','unknown-report','timeout-error','connection-error','cancelled-error','exception-error','malformed'):
   cases.append(dict(mode=mode,trigger='direct',mutate=mutate,cleanup_turns=0,verification='verified',disposition='created'))
  for trigger in ('timeout','cancel'):
   for mode in ('committed','not-committed','unknown-report','cleanup-error','propagate'):
    for turns in (0,1,3):cases.append(dict(mode=mode,trigger=trigger,mutate=mutate,cleanup_turns=turns,verification='verified',disposition='created'))
  for verification in ('failed','unknown'):cases.append(dict(mode='committed',trigger='direct',mutate=mutate,cleanup_turns=0,verification=verification,disposition='created'))
 for disposition in ('reused','pending','conflict'):cases.append(dict(mode='committed',trigger='direct',mutate=True,cleanup_turns=0,verification='verified',disposition=disposition))
 for i,c in enumerate(cases):print(str(i)+'-'+c['trigger']+'-'+c['mode']+'-'+c['disposition']+'-'+c['verification'],canonical_json(plain(await run(c))).hex(),sep='\t')
asyncio.run(main())
