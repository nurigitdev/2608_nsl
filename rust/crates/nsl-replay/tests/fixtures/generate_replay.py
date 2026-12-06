"""R11-S03 frozen Oracle observations. argv[1] selects an isolated git archive.
No expected observation is patched. Approved record-before-validation differences
are classified separately by the Rust harness. Synthetic values only.
"""
import asyncio
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
import sys
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from nsl.audit import InMemoryAuditSink, InMemorySnapshotStore
from nsl.compiler import NslCompiler
from nsl.core import INT, STRING, BOOL, DataClassification as C, Completeness, Presence, TypeRef, ValueEnvelope, Money, encode_value
from nsl.ir import canonical_json
from nsl.replay import RecordingToolExecutor, ReplayToolExecutor, ReplayBundle, create_replay_bundle, compare_replay_values, replay_and_compare
from nsl.runtime import ExecutionRequest, RuntimeEngine
from nsl.security import DataHandlingPolicy, ExecutionPrincipal, PrincipalVerification
from nsl.tools import ToolCallRequest, ToolContract, ToolContractCatalog, ToolResultEnvelope, tool_result_hash

NOW=datetime(2026,1,1,tzinfo=UTC)
policy=DataHandlingPolicy()
p=ExecutionPrincipal('tenant-a','subject-a','USER',frozenset({'reader'}),frozenset({'read','nsl:skill:execute','nsl:replay:read'}),'auth:reference',PrincipalVerification.VERIFIED)
values=[('int',INT,7),('bool',BOOL,True),('decimal',TypeRef('primitive',name='Decimal'),Decimal('1.2300')),('money',TypeRef('money',currency='USD'),Money(Decimal('12.500'),'USD')),('date',TypeRef('primitive',name='Date'),date(2026,1,1)),('datetime',TypeRef('primitive',name='DateTime'),datetime(2026,1,1,tzinfo=UTC)),('string',STRING,'검증😀'),('list',TypeRef('list',item=INT),[1,2]),('empty',TypeRef('list',item=INT),[]),('record',TypeRef('record',name='R',fields=(('a',INT),)),{'a':7})]
values += [('year',TypeRef('primitive',name='Year'),2026),('domain',TypeRef('domain',name='Customer'),'CUSTOMER-001'),('enum',TypeRef('enum',name='E',enum_values=('YES','NO')),'YES'),('empty-record',TypeRef('record',name='R'),{})]
def emit(v): print(canonical_json(v).decode())
def contract(ty=INT,classification=C.CONFIDENTIAL):return ToolContract('TEST.READ','1.0.0','READ',(('x',INT),),ty,'read',classification)
def request(c):return ToolCallRequest('exec-a','inv-a','read0001',c.tool_id,c.version,c.contract_hash,{'x':ValueEnvelope.complete(1,INT)},p,'authz:a')
def envelope(c,value):return ToolResultEnvelope('inv-a',c.tool_id,c.version,value,c.output_type,Presence.EMPTY if value==[] or value=={} else Presence.PRESENT,Completeness.COMPLETE,c.output_classification,tool_result_hash(value))
class Provider:
 def __init__(self,result):self.result=result;self.count=0
 async def execute(self,request):self.count+=1;return replace(self.result,invocation_id=request.invocation_id)
def summary(r):return {'value':encode_value(r.value),'type':r.type_info.to_data(),'presence':r.presence.value,'completeness':r.completeness.value,'classification':r.classification.value,'result_hash':r.result_hash,'snapshot_ref':r.snapshot_ref,'invocation_id':r.invocation_id,'tool_id':r.tool_id,'tool_version':r.tool_version}
async def recording():
 for name,ty,value in values:
  for classification in C:
   for completeness in Completeness:
    c=contract(ty,classification);req=request(c);r=replace(envelope(c,value),completeness=completeness);store=InMemorySnapshotStore(lambda:NOW);delegate=Provider(r);rec=RecordingToolExecutor(delegate,store,policy)
    result=await rec.execute(req)
    emit({'kind':'record','name':f'{name}-{classification}-{completeness}','type':ty.to_data(),'value':encode_value(value),'classification':classification.value,'completeness':completeness.value,'expected':{'result':summary(result),'calls':[asdict(x) for x in rec.calls],'provider_calls':delegate.count}})
 for mutation in ('invocation','tool','version','classification','type','value','hash','snapshot'):
  c=contract();req=request(c);r=envelope(c,7)
  changes={'invocation':{'invocation_id':'wrong'},'tool':{'tool_id':'OTHER'},'version':{'tool_version':'2.0.0'},'classification':{'classification':C.PUBLIC},'type':{'type_info':STRING},'value':{'value':True},'hash':{'result_hash':'sha256:'+'0'*64},'snapshot':{'snapshot_ref':''}}
  r=replace(r,**changes[mutation]);store=InMemorySnapshotStore(lambda:NOW)
  class InvalidProvider:
   async def execute(self,request):return r
  rec=RecordingToolExecutor(InvalidProvider(),store,policy);result=await rec.execute(req)
  emit({'kind':'approved-record-rejection','name':mutation,'expected':{'oracle_records':len(rec.calls),'oracle_result':summary(result),'oracle_stored_classification':rec.calls[0].result_ref.classification.value}})
async def replay():
 for mutation in ('valid','invocation','tool','version','arguments','extra','unconsumed','tenant','unverified','scope','expiry','malformed'):
  c=contract();req=request(c);r=envelope(c,7);store=InMemorySnapshotStore(lambda:NOW);rec=RecordingToolExecutor(Provider(r),store,policy);await rec.execute(req)
  if mutation=='malformed':ref=store.put('tenant-a',{'not':'envelope'},C.CONFIDENTIAL,30);rec.calls[0]=replace(rec.calls[0],result_ref=ref)
  calls=tuple(rec.calls);exe=ReplayToolExecutor(calls,store)
  req=replace(req,invocation_id='new-inv')
  if mutation=='tool':req=replace(req,tool_id='OTHER')
  if mutation=='version':req=replace(req,tool_version='2.0.0')
  if mutation=='arguments':req=replace(req,arguments={'x':ValueEnvelope.complete(2,INT)})
  if mutation=='tenant':req=replace(req,principal=replace(p,tenant_id='tenant-b'))
  if mutation=='unverified':req=replace(req,principal=replace(p,verification=PrincipalVerification.UNVERIFIED))
  if mutation=='scope':req=replace(req,principal=replace(p,scopes=frozenset()))
  if mutation=='expiry':store._now_provider=lambda:NOW+timedelta(days=30)
  result=None;failure=None;consumed=True
  try:
   if mutation!='unconsumed':result=summary(await exe.execute(req))
   if mutation=='extra':await exe.execute(req)
  except Exception as e:failure=type(e).__name__
  try:exe.assert_consumed()
  except RuntimeError:consumed=False
  emit({'kind':'replay','name':mutation,'expected':{'result':result,'error':failure,'consumed':consumed,'call_count':exe.call_count}})
async def pipeline():
 for language in ('0.1','0.2'):
  for count in (0,1,2):
   for version in ('0.1.0','0.2.1'):
    c=contract();catalog=ToolContractCatalog((c,));risk='READ_VALIDATE' if language=='0.1' else 'READ_ONLY'
    reads='\n'.join(f'let v{i} = read TEST.READ(x: n);' for i in range(count))
    source=f'''language NSL "{language}"; skill TEST.REPLAY {{version "1.0.0"; risk {risk}; requires {{tool TEST.READ version "1.0.0";}} limits {{tool_calls 2;loop_iterations 1;emitted_rows 1;collection_size 10;}} input {{n: Int classification INTERNAL;}} context {{label: String from "user.label" classification INTERNAL;}} output {{value: Int classification CONFIDENTIAL;label: String classification INTERNAL;}} {reads} emit {{value: {f'v{count-1}' if count else '7'};label: label;}} }}'''
    compiled=NslCompiler(catalog).compile(source);skill=compiled.skill
    req=ExecutionRequest('exec-a',{'n':1,'extra':99},{'user':{'label':'검증😀','extra':False},'extra':99},p,policy)
    store=InMemorySnapshotStore(lambda:NOW);delegate=Provider(envelope(c,7));rec=RecordingToolExecutor(delegate,store,policy);engine=RuntimeEngine(catalog)
    original=await engine.execute(skill,req,rec,InMemoryAuditSink())
    bundle=create_replay_bundle(skill,req,original,rec,store)
    report=await replay_and_compare(bundle,skill,replay_execution_id='exec-b',principal=p,policy=policy,snapshots=store,runtime=engine,audit_sink=InMemoryAuditSink(),runtime_version=version)
    emit({'kind':'pipeline','name':f'{language}-{count}-{version}','nso':compiled.nso_bytes.hex(),'count':count,'version':version,'expected':{'original':original.semantic_view(),'bundle':asdict(bundle),'replayed':report.execution.result.semantic_view(),'matches':report.matches,'differences':[asdict(d) for d in report.differences],'tool_call_count':report.execution.tool_call_count,'provider_calls':delegate.count,'version_changed':report.runtime_version_changed}})
def comparison():
 cases=[(None,None),(True,1),(False,0),(True,2),(1,'1'),([],{}),({},[]),({'z':1,'a/b':{'~x':[0,2]}},{'a/b':{'~x':[1]},'new':None}),([1,2],[1,3,4]),([1,2,3],[1]),({'a':{'$missing':True}},{}),({}, {'a':{'$missing':True}}),([{'a':1}],[{'a':True}]),({'a':None},{}),({'😀':1,'가':2},{'😀':2,'가':3})]
 for i,(a,b) in enumerate(cases):emit({'kind':'comparison','name':str(i),'original':a,'replayed':b,'expected':[asdict(d) for d in compare_replay_values(a,b)]})
asyncio.run(recording());asyncio.run(replay());asyncio.run(pipeline());comparison()
