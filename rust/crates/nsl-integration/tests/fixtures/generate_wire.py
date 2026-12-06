"""Frozen R12-S01 wire observations. Synthetic data; no pytest invocation.
Oracle output and approved native rejection paths are recorded separately.
Large boundaries use recipes with exact canonical byte digests.
"""
import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import date,datetime,timezone,timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import sys
sys.stdout.reconfigure(encoding='utf-8',newline='\n')
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.integration import *
from nsl.core import *
from nsl.runtime_models import *
from nsl.security import ExecutionPrincipal,PrincipalVerification,DataHandlingPolicy
from nsl.ir import canonical_json
from nsl.compiler import NslCompiler
from nsl.runtime import RuntimeEngine
from nsl.tools import ToolContract,ToolContractCatalog,ToolResultEnvelope,tool_result_hash
from nsl.audit import InMemoryAuditSink

PRINCIPAL=dict(tenant_id='tenant-a',subject_id='subject-a',actor_type='USER',roles=['reader','reviewer'],scopes=['nsl:skill:execute','read'],auth_context_ref='auth:reference',verification='VERIFIED',on_behalf_of=None)
POLICY=dict(max_trace_classification='INTERNAL',snapshot_retention_days=30,audit_retention_days=90)
JOB=dict(format=NEX_SKILL_EXECUTION_JOB_FORMAT,schema_version='1.0',execution_id='exec-a',skill_id='TEST.WIRE',skill_version='1.0.0',expected_semantic_hash='sha256:'+'1'*64,inputs={'n':1},input_provenance={'n':'USER'},runtime_context={'user':{'label':'검증😀'}},principal=PRINCIPAL,data_policy=POLICY)
PROGRESS=dict(format=NEX_PROGRESS_EVENT_FORMAT,schema_version='1.0',execution_id='exec-a',sequence=1,state='STARTED',skill_id='TEST.WIRE',skill_version='1.0.0',runtime_status=None,error_code=None)
CONTRACTS={'job':SkillExecutionJob,'progress':ProgressEvent,'inputs':StructuredInputs,'context':StructuredRuntimeContext,'principal':VerifiedPrincipalContext,'policy':ExplicitDataHandlingPolicy,'provenance':InputProvenance}

def emit(row):print(canonical_json(row).decode('utf-8'))
def observe(kind,name,value,recipe=None):
    row=dict(kind=kind,name=name)
    if recipe is None:row['input']=value
    else:row['recipe']=recipe
    try:
        model=CONTRACTS[kind].from_data(value)
        data=model.to_data()
        encoded=model.to_bytes() if hasattr(model,'to_bytes') else canonical_json(data)
        row['expected']=dict(ok=True,size=len(encoded),sha256=sha256(encoded).hexdigest())
        if len(encoded)<20_000:row['expected']['data']=data
        if kind in ('job','progress'):
            try:CONTRACTS[kind].from_json(canonical_json(value));row['canonical_input_accepted']=True
            except Exception:row['canonical_input_accepted']=False
    except Exception as e:row['expected']=dict(ok=False,error=type(e).__name__)
    emit(row)

def change(base,path,value):
    result=deepcopy(base);parent=result
    for key in path[:-1]:parent=parent[key]
    parent[path[-1]]=value;return result

for kind,base in [('job',JOB),('progress',PROGRESS),('principal',PRINCIPAL),('policy',POLICY)]:
    observe(kind,'normal',deepcopy(base))
    for field in base:
        v=deepcopy(base);del v[field];observe(kind,'missing-'+field,v)
    observe(kind,'extra',{**deepcopy(base),'extra':True})
    for i,v in enumerate([None,[],False,0,'text']):observe(kind,'root-'+str(i),v)

for path,values in [
    (['format'],['OTHER',None]),(['schema_version'],['2.0',1]),
    (['execution_id'],['',' ','x'*255,'x'*256,'x'*257,'한글','Bearer SYNTHETIC_TEST_ONLY','\tE\t']),
    (['skill_id'],['','x'*256,'x'*257,'技能',' S ']),
    (['skill_version'],['', ' 1 ', 'v-custom','x'*257]),
    (['expected_semantic_hash'],['','sha256:'+'A'*64,'sha256:'+'1'*63,'sha256:'+'1'*65]),
    (['input_provenance'],[{}, {'n':'MODEL'},{'n':'USER','extra':'DEFAULT'}]),
    (['inputs'],[[],{'n':None},{'n':{'$type':'Decimal','value':'1E+2'}},{'n':{'$type':'DateTime','value':'2026-01-01'}},{'n':{'$type':None,'v':1}},{'n':{'$type':'Unknown','value':'x'}},{'n':'Bearer SYNTHETIC_TEST_ONLY'}]),
    (['runtime_context'],[[],{'token':None},{'token':''},{'Authorization':'Bearer SYNTHETIC_TEST_ONLY'}]),
]:
    for i,v in enumerate(values):observe('job','mutation-'+'.'.join(path)+'-'+str(i),change(JOB,path,v))

for field,values in [
    ('verification',['UNKNOWN','UNVERIFIED',None]),('actor_type',['SERVICE','ROBOT','user']),
    ('tenant_id',['',' ','tenant-b','Bearer SYNTHETIC_TEST_ONLY']),('on_behalf_of',[None,'','delegate-a']),
    ('roles',[[],['b','a'],['a','a'],[''],[' '],['Bearer SYNTHETIC_TEST_ONLY'],None]),
    ('scopes',[[],['b','a'],['a','a'],'read',[1]]),('auth_context_ref',['', 'Bearer SYNTHETIC_TEST_ONLY']),
]:
    for i,v in enumerate(values):observe('principal',field+'-'+str(i),{**PRINCIPAL,field:v})
for field,values in [('max_trace_classification',['PUBLIC','INTERNAL','CONFIDENTIAL','RESTRICTED','SECRET',1]),('snapshot_retention_days',[-1,0,1,True,'30']),('audit_retention_days',[-1,0,1,True,'90'])]:
    for i,v in enumerate(values):observe('policy',field+'-'+str(i),{**POLICY,field:v})
for i,v in enumerate([{}, {'a':'USER','b':'CONTEXT','c':'DEFAULT'},{'':'USER'},{' ':'DEFAULT'},{'api_key':'USER'},{'n':'MODEL'},{'n':None},[]]):observe('provenance',str(i),v)

TYPED=[None,True,False,0,-7,'검증😀','',[],{}, {'nested':[1,'x',None]},
       {'$type':'Decimal','value':'-0.00'},{'$type':'Decimal','value':'1_000.2500'},
       {'$type':'Decimal','value':'1e-6'},{'$type':'Decimal','value':'NaN'},
       {'$type':'Money','amount':'1.2500','currency':'USD'},
       {'$type':'Money','amount':'1','currency':'usd'},
       {'$type':'Date','value':'20260102'}, {'$type':'Date','value':'2026-02-29'},
       {'$type':'DateTime','value':'2026-01-02T03:04:05.123456+09:00'},
       {'$type':'DateTime','value':'2026-01-02T03:04:05Z'},
       {'$type':'DateTime','value':'2026-01-02'},
       {'$type':'Decimal','value':1},{'$type':'Decimal','value':'1','extra':1},
       {'$type':None,'value':1},{'$type':True,'value':1},
       {'api_key':None},{'api_key':''},{'api_key':'SYNTHETIC_TEST_ONLY'},
       'Bearer SYNTHETIC_TEST_ONLY']
for kind in ('inputs','context'):
    for i,v in enumerate(TYPED):observe(kind,str(i),{'value':v})
    for v,name in [({'':1},'empty-key'),({},'empty'),([], 'non-object')]:observe(kind,name,v)
    for n in (0,1,31,32,33):
        value=1
        for _ in range(max(0,n-1)):value=[value]
        data={} if n==0 else {'value':value}
        observe(kind,'depth-'+str(n),data,dict(type='depth',n=n))
    for n in (0,1,9999,10000,10001):
        data={} if n==0 else ({'v':None} if n==1 else {'v':[None]*(n-2)})
        observe(kind,'nodes-'+str(n),data,dict(type='nodes',n=n))
    for n in (0,1,1048575,1048576,1048577):
        observe(kind,'string-'+str(n),{'value':'x'*n},dict(type='string',n=n))
    for n in (1048575,1048576,1048577):
        observe(kind,'utf8-'+str(n),{'value':'😀'*(n//4)+'x'*(n%4)},dict(type='utf8',n=n))

for state in ProgressState:
    for status in (None,'COMPLETED','custom-status'):
        for error in (None,'NSL-E8002'):
            observe('progress',f'{state}-{status}-{error}',{**PROGRESS,'state':state.value,'runtime_status':status,'error_code':error})
for field,values in [('sequence',[-1,0,1,999999,1000000,1000001,True,'1']),('state',['UNKNOWN',False,None]),('execution_id',['','x'*256,'x'*257,'Bearer SYNTHETIC_TEST_ONLY']),('runtime_status',[0,'','Bearer SYNTHETIC_TEST_ONLY']),('error_code',[0,'','Bearer SYNTHETIC_TEST_ONLY'])]:
    for i,v in enumerate(values):observe('progress','mutation-'+field+'-'+str(i),{**PROGRESS,field:v})

# Raw JSON negative controls include values that an integer-only fixture parser
# deliberately cannot represent as native ValueData.
for kind,base in [('job',JOB),('progress',PROGRESS)]:
    raw=canonical_json(base)
    variants=[('newline',raw+b'\n'),('whitespace',b' '+raw),('invalid-utf8',b'\xff'),('trailing',raw+raw),('duplicate',raw[:-1]+b',"format":"OTHER"}'),('float',raw.replace(b'"sequence":1',b'"sequence":1.0') if kind=='progress' else raw.replace(b'"n":1',b'"n":1.5')),('nonfinite',raw.replace(b'"sequence":1',b'"sequence":NaN') if kind=='progress' else raw.replace(b'"n":1',b'"n":NaN'))]
    for name,b in variants:
        try:CONTRACTS[kind].from_json(b);ok=True
        except Exception:ok=False
        emit(dict(kind=kind+'-bytes',name=name,input_hex=b.hex(),expected=dict(ok=ok)))

# Exercise 8 MiB-1, exact 8 MiB and +1 with individually legal 1 MiB strings.
for target in (8388607,8388608,8388609):
    data=deepcopy(JOB);data['inputs']={f'v{i}':'x'*1048576 for i in range(7)};data['inputs']['tail']='';data['input_provenance']={k:'USER' for k in data['inputs']}
    header=len(canonical_json(data))-7*1048576
    data['inputs']['tail']='x'*(target-header-7*1048576)
    assert len(canonical_json(data))==target
    observe('job','document-'+str(target),data,dict(type='document',target=target,header=header))

BASE=ExecutionResult('exec-a','TEST.WIRE','1.0.0','sha256:'+'1'*64,ExecutionStatus.COMPLETED,Completeness.COMPLETE,(),(),ResourceUsage(0,0,0,0))
def result_case(name,r,path=None,extra=None):
    b=RuntimeResultEnvelope(r).to_bytes()
    row=dict(kind='result',name=name,result=r.to_data(),expected=dict(ok=True,size=len(b),sha256=sha256(b).hexdigest()),rust_rejection_path=path)
    if extra:row.update(extra)
    emit(row)
for status in ExecutionStatus:result_case('status-'+status.value,replace(BASE,status=status))
for cls in DataClassification:
    for completeness in Completeness:
        values={'text':'검증😀','amount':Money(Decimal('-0.00'),'KRW'),'when':datetime(2026,1,2,3,4,5,123456,tzinfo=timezone(timedelta(hours=9))),'date':date(2026,1,2),'items':[None,True,1,Decimal('1.2500')]}
        typ=record_type('Payload',text=STRING,amount=money_type('KRW'),when=DATETIME,date=DATE,items=list_type(INT))
        # Result envelope delegates to the existing result codec, not a second
        # semantic type checker for manually constructed Runtime models.
        out=EmitRecord({'payload':ValueEnvelope(values,typ,Presence.PRESENT,completeness,cls,('snapshot-1',))})
        result_case(f'typed-{cls}-{completeness}',replace(BASE,outputs=(out,),completeness=completeness))
for status in VerificationStatus:
    result_case('extensions-'+status.value,replace(BASE,validation=ValidationSummary(ValidationSummaryStatus.NO_CHECK,0,0,0,0),pre_write_eligibility=PreWriteEligibility.ALLOWED,approval=ApprovalSummary(ApprovalStatus.APPROVED,'A','approval-a'),write=WriteSummary(CommitState.COMMITTED,'TEST.WRITE','write0001',IdempotencyKey('idem:sha256:'+'2'*64),PayloadHash('sha256:'+'3'*64),'provider-a','business-a'),verification=VerificationSummary(status),suspension=SuspensionInfo('AWAITING_APPROVAL',1,'A','approval-a')))
SECRET='Bearer SYNTHETIC_TEST_ONLY'
for field in ('execution_id','skill_id','skill_version','semantic_hash'):result_case('approved-'+field,replace(BASE,**{field:SECRET}),'$.runtime_result.'+field)
for field in ('code','category','message','node_id','detail_code'):
    error=RuntimeErrorInfo('NSL-E8002','RUNTIME','safe','read0001','SAFE')
    result_case('approved-error-'+field,replace(BASE,error=replace(error,**{field:SECRET})),'$.runtime_result.error.'+field)
for value,name,path in [(SECRET,'value','$.runtime_result.outputs[0].fields[0].value'),({'nested':[{'password':'SYNTHETIC_TEST_ONLY'}]},'nested','$.runtime_result.outputs[0].fields[0].value.nested[0].password')]:
    result_case('approved-output-'+name,replace(BASE,outputs=(EmitRecord({'value':ValueEnvelope.complete(value,STRING,DataClassification.PUBLIC)}),)),path)
result_case('approved-field-name',replace(BASE,outputs=(EmitRecord({'api_key':ValueEnvelope.complete('SYNTHETIC_TEST_ONLY',STRING,DataClassification.PUBLIC)}),)),'$.runtime_result.outputs[0].fields[0].name')


for field in ('check_id','severity','message','condition_node_id','reason_code'):
    c=CheckResult('C',CheckStatus.PASS,'ERROR','safe','expr0001',Presence.PRESENT,Completeness.COMPLETE,(),'SAFE')
    result_case('approved-check-'+field,replace(BASE,checks=(replace(c,**{field:SECRET}),)),'$.runtime_result.checks[0].'+field)
result_case('approved-provenance',replace(BASE,outputs=(EmitRecord({'value':ValueEnvelope('safe',STRING,Presence.PRESENT,Completeness.COMPLETE,DataClassification.PUBLIC,(SECRET,))}),)),'$.runtime_result.outputs[0].fields[0].provenance_refs[0]')
result_case('approved-redacted-key',replace(BASE,outputs=(EmitRecord({'value':ValueEnvelope.complete({SECRET:1},STRING,DataClassification.PUBLIC)}),)),'$.runtime_result.outputs[0].fields[0].value.Bearer [REDACTED]')
for value,name in [(None,'null'),('','empty')]:
    result_case('credential-key-exception-'+name,replace(BASE,outputs=(EmitRecord({'api_key':ValueEnvelope.complete(value,STRING,DataClassification.PUBLIC)}),)))

# Actual frozen compilation and Runtime executions, with mock READ only.
class Provider:
    def __init__(self,value):self.value=value;self.calls=0
    async def execute(self,r):
        self.calls+=1
        return ToolResultEnvelope(r.invocation_id,r.tool_id,r.tool_version,self.value,STRING,Presence.PRESENT,Completeness.COMPLETE,DataClassification.PUBLIC,tool_result_hash(self.value))
async def runtime(language,sensitive):
    c=ToolContract('TEST.READ','1.0.0','READ',(),STRING,'read',DataClassification.PUBLIC);catalog=ToolContractCatalog((c,))
    source=f'''language NSL "{language}";skill TEST.WIRE {{version "1.0.0";risk {'READ_VALIDATE' if language=='0.1' else 'READ_ONLY'};requires {{tool TEST.READ version "1.0.0";}} limits {{tool_calls 1;loop_iterations 1;emitted_rows 1;collection_size 1;}} input {{}} output {{value: String classification PUBLIC;}} let result=read TEST.READ();emit {{value: result;}} }}'''
    compiled=NslCompiler(catalog).compile(source);provider=Provider(SECRET if sensitive else 'ordinary business text')
    p=VerifiedPrincipalContext.from_data(PRINCIPAL).principal
    r=await RuntimeEngine(catalog).execute(compiled.skill,ExecutionRequest('exec-a',{}, {},p,DataHandlingPolicy()),provider,InMemoryAuditSink())
    result_case(f'runtime-{language}-{sensitive}',r,'$.runtime_result.outputs[0].fields[0].value' if sensitive else None,dict(nso_hex=compiled.nso_bytes.hex(),provider_value=provider.value,provider_calls=provider.calls,live_write_calls=0))
for language in ('0.1','0.2'):
    for sensitive in (False,True):asyncio.run(runtime(language,sensitive))
