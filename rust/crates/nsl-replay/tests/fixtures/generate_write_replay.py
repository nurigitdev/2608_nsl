"""R11-S04 observations from an explicitly selected frozen Oracle archive.
All fixture data is synthetic. Original Oracle observations are never patched.
"""
import asyncio
from collections.abc import Mapping
from dataclasses import asdict, replace
from datetime import timedelta
from pathlib import Path
import runpy
import sys
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
g=runpy.run_path(str(Path(sys.argv[1])/'tests/test_v0_2_write_replay_evidence.py'))
from nsl.core import ApprovalDecision, CommitState, DataClassification as C, VerificationStatus, encode_value
from nsl.ir import canonical_json
from nsl.protected_snapshots import ProtectedSnapshotStore
from nsl.write_replay import WriteReplayEvidenceComposer, WriteReplayEvidenceLoader
from nsl.write_replay_execution import ReplayWriteSession, MockWriteExecutor

def emit(value):print(canonical_json(value).decode())
def data(value):return encode_value(asdict(value)) if value is not None else None
def thaw(v):
 if isinstance(v,Mapping):return {k:thaw(x) for k,x in v.items()}
 if isinstance(v,(tuple,list)):return [thaw(x) for x in v]
 return v
def call_data(r):
 return {k:({name:{'value':encode_value(thaw(e.value)),'type':e.type_info.to_data(),'presence':e.presence.value,'completeness':e.completeness.value,'classification':e.classification.value,'provenance_refs':list(e.provenance_refs)} for name,e in v.items()} if k=='arguments' else encode_value(asdict(v)) if k=='business_preconditions' else encode_value(v)) for k,v in ((f,getattr(r,f)) for f in r.__dataclass_fields__)}
def setup(approval=ApprovalDecision.APPROVED,state=CommitState.COMMITTED,status=VerificationStatus.VERIFIED):
 request,bundle,loader,_=g['_scenario_bundle'](approval_decision=approval,commit_state=state,verification_status=status,verification_reason='SYNTHETIC_UNKNOWN' if status is VerificationStatus.UNKNOWN else 'SYNTHETIC_FAILED' if status is VerificationStatus.FAILED else None)
 e=loader.load(bundle,g['build_principal'](tenant_id='tenant-a'))
 return request,{'identity':bundle.source_identity,'approval':e.approval,'write_request':e.write_request,'commit_outcome':e.commit_outcome,'verification_outcome':e.verification_outcome}
def replacement(field):
 if field=='idempotency_key':return 'idem:sha256:'+'9'*64
 if field in ('payload_hash','write_intent_hash','skill_semantic_hash','requested_record_hash'):return 'sha256:'+'9'*64
 return 'other-'+field

def observe(spec,request,classification=C.CONFIDENTIAL,days=30,micros=0):
 protector=g['VaultProtector']();now=g['NOW'].replace(microsecond=micros);store=ProtectedSnapshotStore(protector,lambda:now);composer=WriteReplayEvidenceComposer(store,retention_days=days,classification=classification);loader=WriteReplayEvidenceLoader(store)
 outcome={'compose_accepted':False,'error':None}
 try:
  bundle=composer.compose(spec['identity'],**{k:v for k,v in spec.items() if k!='identity'})
  outcome.update(compose_accepted=True,bundle=bundle.to_data())
  loaded=loader.load(bundle,g['build_principal'](tenant_id='tenant-a'))
  outcome['loaded_values']=[data(v) for v in (loaded.approval,loaded.write_request,loaded.commit_outcome,loaded.verification_outcome) if v is not None]
  session=ReplayWriteSession.open(bundle,loader,g['build_principal'](tenant_id='tenant-a'))
  outcome['approval_decision']=session.approval().decision.value
  if spec['approval'].decision is ApprovalDecision.APPROVED:
   d=asyncio.run(session.execute_write(request));outcome['decision']={'outcome':data(d.outcome),'source':d.source.value,'automatic_retry_allowed':d.automatic_retry_allowed,'side_effect_performed':d.side_effect_performed,'reconciliation_required':d.reconciliation_required}
  else:outcome['decision']=None
  outcome['verification']=data(session.verification());session.assert_complete();outcome['complete']=True;outcome['recorded_write_calls']=session.write_call_count
 except Exception as e:outcome['error']={'class':type(e).__name__,'message':str(e)}
 outcome.update(snapshot_count=len(store._items),seal_calls=len(protector.seal_calls),live_write_provider_calls=0)
 return outcome
states=[(ApprovalDecision.REJECTED,CommitState.COMMITTED,VerificationStatus.VERIFIED),(ApprovalDecision.APPROVED,CommitState.NOT_COMMITTED,VerificationStatus.VERIFIED),(ApprovalDecision.APPROVED,CommitState.UNKNOWN_COMMIT_STATE,VerificationStatus.VERIFIED)]+[(ApprovalDecision.APPROVED,CommitState.COMMITTED,s) for s in VerificationStatus]
for approval,state,status in states:
 request,spec=setup(approval,state,status)
 for classification in (C.CONFIDENTIAL,C.RESTRICTED):
  for days in (1,30):
   for micros in (0,123456):
    emit({'kind':'lifecycle','name':f'{approval}-{state}-{status}-{classification}-{days}-{micros}','classification':classification.value,'retention_days':days,'microseconds':micros,'spec':{k:data(v) for k,v in spec.items()},'call_request':call_data(request),'expected':observe(spec,request,classification,days,micros)})

# Each field is changed independently; original acceptance/persistence is retained.
for target,fields in [('approval',('tenant_id','execution_id','business_operation_id','skill_semantic_hash','approval_request_id','payload_hash','write_intent_hash')),('write_request',('tenant_id','execution_id','business_operation_id','node_id','approval_request_id','payload_hash','write_intent_hash','idempotency_key','invocation_id','tool_id')),('commit_outcome',('tenant_id','business_operation_id','invocation_id','node_id','tool_id','idempotency_key','payload_hash','approval_request_id','write_intent_hash')),('verification_outcome',('tenant_id','business_operation_id','invocation_id','node_id','tool_id','idempotency_key','payload_hash','approval_request_id','write_intent_hash'))]:
 for field in fields:
  request,spec=setup();v=spec[target]
  if target in ('commit_outcome','verification_outcome'):spec[target]=replace(v,identity=replace(v.identity,**{field:replacement(field)}))
  else:spec[target]=replace(v,**{field:replacement(field)})
  # Isolate full-identity admission from the existing requested-record hash check.
  if target=='write_request' and field in ('invocation_id','tool_id'):spec['commit_outcome']=replace(spec['commit_outcome'],requested_record_hash=spec['write_request'].record_hash)
  path=f'$.{target}'+('.identity' if target in ('commit_outcome','verification_outcome') else '')+'.'+field
  if target=='write_request' and field in ('invocation_id','tool_id'):path='$.commit_outcome.identity.'+field
  expected=observe(spec,request);approved=expected['compose_accepted']
  emit({'kind':'approved-binding' if approved else 'binding-reject','name':f'{target}.{field}','rust_rejection_path':path,'spec':{k:data(v) for k,v in spec.items()},'call_request':call_data(request),'expected':expected})
for name in ('verification-reference','commit-reference','missing-commit-reference','request-hash','missing-request','missing-outcome','missing-verification','unexpected-verification','rejected-with-write','missing-idempotency'):
 request,spec=setup()
 path={'verification-reference':'$.verification_outcome.business_reference','commit-reference':'$.verification_outcome.business_reference','missing-commit-reference':'$.verification_outcome.business_reference','request-hash':'$.commit_outcome.requested_record_hash','missing-request':'$.write_request','missing-outcome':'$.commit_outcome','missing-verification':'$.verification_outcome','unexpected-verification':'$.verification_outcome','rejected-with-write':'$.approval.decision','missing-idempotency':'$.write_request.idempotency_key'}[name]
 if name=='verification-reference':spec['verification_outcome']=replace(spec['verification_outcome'],business_reference='DRAFT-OTHER')
 elif name in ('commit-reference','missing-commit-reference'):spec['commit_outcome']=replace(spec['commit_outcome'],business_reference=None if name.startswith('missing') else 'DRAFT-OTHER')
 elif name=='request-hash':spec['commit_outcome']=replace(spec['commit_outcome'],requested_record_hash=replacement('requested_record_hash'))
 elif name=='unexpected-verification':spec['commit_outcome']=replace(spec['commit_outcome'],commit_state=CommitState.NOT_COMMITTED)
 elif name=='rejected-with-write':spec['approval']=replace(spec['approval'],decision=ApprovalDecision.REJECTED)
 elif name=='missing-idempotency':spec['identity']=replace(spec['identity'],idempotency_key=None)
 else:spec[{'missing-request':'write_request','missing-outcome':'commit_outcome','missing-verification':'verification_outcome'}[name]]=None
 expected=observe(spec,request)
 emit({'kind':'approved-binding' if expected['compose_accepted'] else 'binding-reject','name':name,'rust_rejection_path':path,'spec':{k:data(v) for k,v in spec.items()},'call_request':call_data(request),'expected':expected})

for name,count,ops,duplicate in [('zero',0,[],False),('one',1,[0],False),('max-minus-one',63,list(range(63)),False),('max',64,list(range(64)),False),('max-plus-one',65,[],False),('duplicate',2,[],True),('missing',1,[],False),('extra',1,[0,0],False),('wrong-order',2,[1,0],False),('retry-after-failure',1,[-1,0],False)]:
 requests=[g['_call_request'](f'invoke-{0 if duplicate else i:03}') for i in range(count)]
 exchanges=tuple(g['_exchange'](r) for r in requests);events=[];executor=None;ctor_error=None
 try:executor=MockWriteExecutor(exchanges)
 except Exception as e:ctor_error=type(e).__name__
 if executor is not None:
  for op in ops:
   request=requests[op] if op>=0 else g['_call_request']('other')
   try:d=asyncio.run(executor.execute(request));events.append({'ok':True,'source':d.source.value,'retry':d.automatic_retry_allowed,'side_effect':d.side_effect_performed,'outcome':data(d.outcome)})
   except Exception as e:events.append({'ok':False,'error':type(e).__name__})
  try:executor.assert_consumed();complete=True
  except Exception:complete=False
  calls=executor.call_count
 else:complete=False;calls=0
 emit({'kind':'strict','name':name,'count':count,'duplicate':duplicate,'operations':ops,'requests':[call_data(r) for r in requests],'expected':{'constructor_error':ctor_error,'events':events,'complete':complete,'call_count':calls,'live_write_provider_calls':0}})
