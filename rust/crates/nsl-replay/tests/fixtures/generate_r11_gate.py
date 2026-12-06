"""R11-S05 frozen port-boundary evidence from actual Python executions.
Raw audit inputs are captured before redaction; expected events stay unmodified.
Synthetic data only. Rust rejection metadata is separate from Oracle observations.
"""
import asyncio
from copy import deepcopy
from dataclasses import asdict,replace
from datetime import UTC,datetime
from pathlib import Path
import runpy
import sys
sys.stdout.reconfigure(encoding="utf-8", newline="\n")
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.audit import AuditRecorder,InMemoryAuditSink,InMemorySnapshotStore
from nsl.compiler import NslCompiler
from nsl.core import INT,BOOL,Completeness,DataClassification as C,Presence,encode_value
from nsl.ir import canonical_json
from nsl.replay import RecordingToolExecutor,ReplayToolExecutor,create_replay_bundle,replay_and_compare
from nsl.runtime import RuntimeEngine,ExecutionRequest
from nsl.security import DataHandlingPolicy,ExecutionPrincipal,PrincipalVerification
from nsl.tools import ToolContract,ToolContractCatalog,ToolResultEnvelope,tool_result_hash
import nsl.runtime as runtime_module
import nsl.replay as replay_module

NOW=datetime(2026,1,1,tzinfo=UTC)
POLICY=DataHandlingPolicy()
PRINCIPAL=ExecutionPrincipal('tenant-a','subject-a','USER',frozenset({'reader'}),frozenset({'read','nsl:skill:execute','nsl:replay:read'}),'auth:reference',PrincipalVerification.VERIFIED)
STREAMS=[];REPLAYS=[]
class CaptureAudit(AuditRecorder):
 def __init__(self,*args,**kwargs):super().__init__(*args,**kwargs);self.frames=[];STREAMS.append(self)
 def emit(self,event_type,payload,classification=C.INTERNAL,*,secure_snapshot_ref=None,redacted_metadata=None):
  super().emit(event_type,payload,classification,secure_snapshot_ref=secure_snapshot_ref,redacted_metadata=redacted_metadata)
  self.frames.append({'event_type':event_type,'payload':encode_value(deepcopy(payload)),'classification':classification.value,'snapshot':None if secure_snapshot_ref is None else asdict(secure_snapshot_ref),'redacted_metadata':None if redacted_metadata is None else encode_value(deepcopy(redacted_metadata)),'expected':self.sink.events[-1].to_data()})
class CaptureReplay(ReplayToolExecutor):
 def __init__(self,*args):super().__init__(*args);self.requests=[];self.results=[];REPLAYS.append(self)
 async def execute(self,request):
  self.requests.append(call_data(request));result=await super().execute(request);self.results.append(result_data(result));return result
runtime_module.AuditRecorder=CaptureAudit
replay_module.ReplayToolExecutor=CaptureReplay

def result_data(r):return {'invocation_id':r.invocation_id,'tool_id':r.tool_id,'tool_version':r.tool_version,'value':encode_value(r.value),'type':r.type_info.to_data(),'presence':r.presence.value,'completeness':r.completeness.value,'classification':r.classification.value,'result_hash':r.result_hash,'snapshot_ref':r.snapshot_ref}
def call_data(r):return {'execution_id':r.execution_id,'invocation_id':r.invocation_id,'node_id':r.node_id,'tool_id':r.tool_id,'tool_version':r.tool_version,'contract_hash':r.contract_hash,'arguments':{k:{'value':encode_value(v.value),'type':v.type_info.to_data(),'presence':v.presence.value,'completeness':v.completeness.value,'classification':v.classification.value,'provenance_refs':list(v.provenance_refs)} for k,v in r.arguments.items()},'authorization_decision_ref':r.authorization_decision_ref}
def emit(row):print(canonical_json(row).decode())
class Provider:
 def __init__(self,fail_at):self.fail_at=fail_at;self.requests=[];self.results=[]
 async def execute(self,r):
  self.requests.append(call_data(r))
  if len(self.requests)==self.fail_at:raise RuntimeError('synthetic provider failure')
  result=ToolResultEnvelope(r.invocation_id,r.tool_id,r.tool_version,7,INT,Presence.PRESENT,Completeness.COMPLETE,C.CONFIDENTIAL,tool_result_hash(7));self.results.append(result);return result
async def runtime_case(language,count,mode):
 STREAMS.clear();REPLAYS.clear()
 c=ToolContract('TEST.READ','1.0.0','READ',(('x',INT),),INT,'read',C.CONFIDENTIAL);catalog=ToolContractCatalog((c,))
 reads='\n'.join(f'let v{i} = read TEST.READ(x: n);' for i in range(count));risk='READ_VALIDATE' if language=='0.1' else 'READ_ONLY'
 check='check RULE { assert false; severity ERROR; on_fail STOP; message "검증"; }' if mode=='business-failure' else ''
 source=f'''language NSL "{language}"; skill TEST.R11_GATE {{ version "1.0.0"; risk {risk}; requires {{tool TEST.READ version "1.0.0";}} limits {{tool_calls 3;loop_iterations 1;emitted_rows 1;collection_size 10;}} input {{n: Int classification INTERNAL;}} context {{label: String from "user.label" classification INTERNAL;}} output {{value: Int classification CONFIDENTIAL;label: String classification INTERNAL;}} {reads} {check} emit {{value: {f'v{count-1}' if count else '7'};label: label;}} }}'''
 compiled=NslCompiler(catalog).compile(source);skill=compiled.skill;store=InMemorySnapshotStore(lambda:NOW);provider=Provider(count if mode=='provider-failure' else None);recorder=RecordingToolExecutor(provider,store,POLICY);engine=RuntimeEngine(catalog);request=ExecutionRequest('exec-a',{'n':1},{'user':{'label':'검증😀'}},PRINCIPAL,POLICY)
 original=await engine.execute(skill,request,recorder,InMemoryAuditSink());bundle=create_replay_bundle(skill,request,original,recorder,store)
 original_frames=STREAMS[0].frames;mutated=None;rust_error=None
 if mode=='provider-failure':rust_error={'kind':'ExtraCall','path':f'$.calls[{count-1}]'}
 if mode=='extra':bundle=replace(bundle,tool_calls=());rust_error={'kind':'ExtraCall','path':'$.calls[0]'}
 if mode in ('tool','version','arguments'):
  field={'tool':'tool_id','version':'tool_version','arguments':'argument_hash'}[mode];value={'tool':'OTHER','version':'2.0.0','arguments':'sha256:'+'9'*64}[mode];bundle=replace(bundle,tool_calls=(replace(bundle.tool_calls[0],**{field:value}),));rust_error={'kind':'Invocation','path':'$.calls[0].'+{'tool':'tool_id','version':'tool_version','arguments':'arguments'}[mode]}
 if mode=='unconsumed':bundle=replace(bundle,tool_calls=bundle.tool_calls+(bundle.tool_calls[0],));rust_error={'kind':'Unconsumed','path':'$.calls'}
 if mode=='missing':
  call=bundle.tool_calls[0];bundle=replace(bundle,tool_calls=(replace(call,result_ref=replace(call.result_ref,snapshot_id='missing')),));rust_error={'kind':'Snapshot','path':'$.calls[0].snapshot.reference.snapshot_id'}
 if mode in ('result-tool','result-version','result-hash','result-type','result-class','semantic-difference','malformed'):
  r=provider.results[0]
  changes={'result-tool':{'tool_id':'OTHER'},'result-version':{'tool_version':'2.0.0'},'result-hash':{'result_hash':'sha256:'+'0'*64},'result-type':{'type_info':BOOL},'result-class':{'classification':C.PUBLIC},'semantic-difference':{'value':8,'result_hash':tool_result_hash(8)}}.get(mode,{})
  r=replace(r,**changes);mutated=result_data(r)
  material={'tool_id':r.tool_id,'tool_version':r.tool_version,'value':r.value,'presence':r.presence.value,'completeness':r.completeness.value,'result_hash':r.result_hash}
  reference=store.put('tenant-a',r if mode!='malformed' else {'bad':True},r.classification,30,hash_material=material if mode!='malformed' else None)
  bundle=replace(bundle,tool_calls=(replace(bundle.tool_calls[0],result_ref=reference),))
  fields={'result-tool':'tool_id','result-version':'tool_version','result-hash':'result_hash','result-type':'value','result-class':'contract'}
  if mode in fields:rust_error={'kind':'Invocation','path':'$.calls[0].result.'+fields[mode]}
  if mode=='malformed':rust_error={'kind':'InvalidSnapshot','path':'$.calls[0].result'}
 report=None;failure=None
 try:
  value=await replay_and_compare(bundle,skill,replay_execution_id='exec-b',principal=PRINCIPAL,policy=POLICY,snapshots=store,runtime=engine,audit_sink=InMemoryAuditSink())
  report={'matches':value.matches,'differences':[asdict(d) for d in value.differences],'result':value.execution.result.semantic_view(),'tool_call_count':value.execution.tool_call_count}
 except Exception as e:failure={'class':type(e).__name__,'message':str(e)}
 emit({'kind':'runtime','name':f'{language}-{count}-{mode}','language':language,'count':count,'mode':mode,'nso':compiled.nso_bytes.hex(),'bundle':asdict(bundle),'original':original.semantic_view(),'provider_requests':provider.requests,'provider_results':[result_data(r) for r in provider.results],'replay_requests':REPLAYS[-1].requests,'replay_results':REPLAYS[-1].results,'original_audit':original_frames,'replay_audit':STREAMS[-1].frames if len(STREAMS)>1 else [],'mutated_result':mutated,'rust_rejection':rust_error,'oracle_report':report,'oracle_error':failure,'live_read_provider_calls':len(provider.requests),'live_write_provider_calls':0})

for language in ('0.1','0.2'):
 for count in (0,1,2):
  modes=['normal','business-failure']
  if count:modes+=['provider-failure']
  if count==1:modes+=['extra','tool','version','arguments','missing','result-tool','result-version','result-hash','result-type','result-class','semantic-difference','malformed']
  if count==2:modes+=['unconsumed']
  for mode in modes:asyncio.run(runtime_case(language,count,mode))

# Explicit host composition of WRITE replay evidence and Audit ports. These
# frames are not claimed to be emitted automatically by RuntimeEngine.
g=runpy.run_path(str(Path(sys.argv[1])/'tests/test_v0_2_write_replay_evidence.py'))
from nsl.core import ApprovalDecision,CommitState,VerificationStatus
from nsl.write_replay_execution import ReplayWriteSession
for approval,state,status in [(ApprovalDecision.REJECTED,CommitState.COMMITTED,VerificationStatus.VERIFIED),(ApprovalDecision.APPROVED,CommitState.NOT_COMMITTED,VerificationStatus.VERIFIED),(ApprovalDecision.APPROVED,CommitState.UNKNOWN_COMMIT_STATE,VerificationStatus.VERIFIED)]+[(ApprovalDecision.APPROVED,CommitState.COMMITTED,s) for s in VerificationStatus]:
 request,bundle,loader,_=g['_scenario_bundle'](approval_decision=approval,commit_state=state,verification_status=status,verification_reason='SYNTHETIC_REASON' if status in (VerificationStatus.FAILED,VerificationStatus.UNKNOWN) else None)
 e=loader.load(bundle,g['build_principal'](tenant_id='tenant-a'));session=ReplayWriteSession.open(bundle,loader,g['build_principal'](tenant_id='tenant-a'));decision=None
 if approval is ApprovalDecision.APPROVED:decision=asyncio.run(session.execute_write(request))
 session.assert_complete();sink=InMemoryAuditSink();audit=CaptureAudit(sink,POLICY,execution_id=bundle.source_identity.execution_id,skill_id='TEST.WRITE_REPLAY',skill_version='1.0.0',semantic_hash=bundle.source_identity.skill_semantic_hash,principal=PRINCIPAL)
 for record in bundle.records:audit.emit('REPLAY_EVIDENCE_RECORDED',record.to_data(),C.CONFIDENTIAL,secure_snapshot_ref=record.snapshot_ref,redacted_metadata={'kind':record.kind.value,'sequence':record.sequence})
 payload={'manifest_hash':bundle.manifest_hash,'write_call_count':session.write_call_count,'automatic_retry_allowed':False,'side_effect_performed':False,'reconciliation_required':False if decision is None else decision.reconciliation_required,'commit_state':None if decision is None else decision.outcome.commit_state.value,'verification_status':None if session.verification() is None else session.verification().status.value}
 audit.emit('REPLAY_COMPLETED',payload)
 emit({'kind':'write','name':f'{approval}-{state}-{status}','spec':{ 'identity':bundle.source_identity.to_data(),'approval':encode_value(asdict(e.approval)),'write_request':None if e.write_request is None else encode_value(asdict(e.write_request)),'commit_outcome':None if e.commit_outcome is None else encode_value(asdict(e.commit_outcome)),'verification_outcome':None if e.verification_outcome is None else encode_value(asdict(e.verification_outcome))},'call_request':g['_call_request']().invocation_id,'bundle':bundle.to_data(),'audit':audit.frames,'payload':payload,'live_write_provider_calls':0})
