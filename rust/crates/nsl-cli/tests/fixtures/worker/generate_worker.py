"""Frozen Worker and progress observations, separate from approved Rust outcomes."""
import asyncio,json,sys
from pathlib import Path
from dataclasses import replace
sys.stdout.reconfigure(encoding='utf-8',newline='\n')
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.compiler import NslCompiler
from nsl.core import INT,DataClassification,ExecutionStatus
from nsl.tools import ToolContract,ToolContractCatalog,MockToolExecutor
from nsl.runtime import RuntimeEngine
from nsl.runtime_models import RuntimeErrorInfo
from nsl.audit import InMemoryAuditSink
from nsl.nsp import NspBuilder
from nsl.nsp_verification import NspVerifier,NspVerificationPolicy
from nsl.security import RuntimeEnvironment
from nsl.integration import SkillExecutionJob,VerifiedPackageSkillResolver,InMemoryProgressSink,ProgressEvent,ProgressState
from nsl.worker import SkillExecutionWorker
P=dict(tenant_id='tenant-a',subject_id='subject-a',actor_type='USER',roles=['reader'],scopes=['nsl:skill:execute','read'],auth_context_ref='auth:reference',verification='VERIFIED',on_behalf_of=None)
def emit(r):print(json.dumps(r,sort_keys=True,separators=(',',':')))
def progress_data(sink):return [e.to_data()for e in sink.events]
async def worker_case(language,mode):
    catalog=ToolContractCatalog((ToolContract('TEST.READ','1.0.0','READ',(('x',INT),),INT,'read',DataClassification.INTERNAL),))
    read=''if mode=='zero-read'else'let value=read TEST.READ(x:n);'
    check='check RULE {assert false;severity ERROR;on_fail STOP;message "check failed";}'if mode=='check-fail'else''
    source=f'''language NSL "{language}";skill ACTUAL {{version "1.0.0";risk {'READ_VALIDATE'if language=='0.1'else'READ_ONLY'};requires {{tool TEST.READ version "1.0.0";}}limits {{tool_calls 1;loop_iterations 1;emitted_rows 1;collection_size 10;}}input {{n:Int;}}output {{value:Int;}}{read}{check}emit {{value:{'n'if mode=='zero-read'else'value'};}}}}'''
    compiled=NslCompiler(catalog).compile(source);package=NspBuilder().build([compiled.nso_bytes])
    verified=NspVerifier(policy=NspVerificationPolicy(RuntimeEnvironment.DEVELOPMENT,True)).verify(package.data)
    resolver=VerifiedPackageSkillResolver([verified]);skill=resolver.resolve('ACTUAL','1.0.0').skill
    class WrongResolver:
        def resolve(self,skill_id,skill_version):return resolver.resolve('ACTUAL','1.0.0')
    principal=dict(P)
    if mode=='no-execute':principal['scopes']=['read']
    if mode=='no-read':principal['scopes']=['nsl:skill:execute']
    job=SkillExecutionJob.from_data(dict(format='NEX-NSL-SKILL-EXECUTION-JOB',schema_version='1.0',execution_id='exec-a',skill_id='WANTED'if mode in ('wrong-id','unknown')else'ACTUAL',skill_version='9.0.0'if mode=='wrong-version'else'1.0.0',expected_semantic_hash='sha256:'+'0'*64 if mode=='wrong-hash'else skill.semantic_hash,inputs={'n':'bad'if mode=='invalid-input'else 1},input_provenance={'n':'USER'},runtime_context={},principal=principal,data_policy=dict(max_trace_classification='INTERNAL',snapshot_retention_days=30,audit_retention_days=90)))
    tools=MockToolExecutor(catalog,{'TEST.READ':lambda args:7});progress=InMemoryProgressSink();audit=InMemoryAuditSink();calls=[0];attempts=[0]
    class Sink:
        async def publish(self,event):
            attempts[0]+=1
            if mode==f'progress-{attempts[0]}':raise RuntimeError('Bearer SYNTHETIC_TEST_ONLY')
            await progress.publish(event)
    class Runtime(RuntimeEngine):
        async def execute(self,*args,**kwargs):
            calls[0]+=1;r=await super().execute(*args,**kwargs)
            fields={'result-execution':'execution_id','result-skill':'skill_id','result-version':'skill_version','result-hash':'semantic_hash'}
            if mode in fields:r=replace(r,**{fields[mode]:('sha256:'+'2'*64 if mode=='result-hash'else'FOREIGN')})
            if mode=='secret-result':r=replace(r,error=RuntimeErrorInfo('NSL-E8001','RUNTIME','Bearer SYNTHETIC_TEST_ONLY'))
            if mode.startswith('status-'):r=replace(r,status=ExecutionStatus(mode[7:]),error=None)
            return r
    worker=SkillExecutionWorker(runtime=Runtime(catalog),resolver=WrongResolver()if mode in ('wrong-id','wrong-version')else resolver,tools=tools,audit_sink=audit,progress_sink=Sink())
    result=None;error=None
    try:result=(await worker.execute(job)).to_bytes().hex()
    except Exception as e:error=getattr(getattr(e,'code',None),'value',type(e).__name__)
    paths={'wrong-id':'$.resolved.skill_id','wrong-version':'$.resolved.skill_version','wrong-hash':'$.resolved.semantic_hash','result-execution':'$.result.execution_id','result-skill':'$.result.skill_id','result-version':'$.result.skill_version','result-hash':'$.result.semantic_hash','secret-result':'$.result'}
    path=paths.get(mode)
    emit(dict(kind='worker',name=language+'-'+mode,language=language,mode=mode,package_hex=package.data.hex(),job_hex=job.to_bytes().hex(),expected_result_hex=result,expected_error=error,expected_progress=progress_data(progress),runtime_calls=calls[0],mock_calls=tools.call_count,publish_attempts=attempts[0],live_write_calls=0,rust_path=path,rust_runtime_error=mode=='invalid-input',approved_difference='R6-S07-ADMISSION'if mode=='invalid-input'else'R12-S04-BINDING'if path else None))

async def sink_case(name,specs):
    sink=InMemoryProgressSink();accepted=[]
    events=[]
    for seq,state,skill,version in specs:
        e=ProgressEvent('exec-a',seq,ProgressState(state),skill,version);events.append(e.to_data())
        try:await sink.publish(e);accepted.append(True)
        except Exception:accepted.append(False)
    emit(dict(kind='sink',name=name,events=events,accepted=accepted,stored=progress_data(sink),approved_difference='R12-S04-BINDING'if name in ('id-drift','version-drift')else None))

async def main():
    modes=['normal','zero-read','check-fail','no-execute','no-read','unknown','wrong-id','wrong-version','wrong-hash','invalid-input','result-execution','result-skill','result-version','result-hash','secret-result',*[f'progress-{n}'for n in range(1,5)],*['status-'+s.value for s in ExecutionStatus]]
    for language in ('0.1','0.2'):
        for mode in modes:await worker_case(language,mode)
    e=lambda seq,state='RUNNING',skill='ACTUAL',version='1.0.0':(seq,state,skill,version)
    await sink_case('normal-terminal',[e(1,'STARTED'),e(2),e(3,'COMPLETED'),e(4)])
    for state in ProgressState:await sink_case('first-'+state.value,[e(1,state.value)])
    for name,seqs in [('gap',[1,3,2]),('duplicate',[1,1,2]),('first-two',[2,1])]:await sink_case(name,[e(s)for s in seqs])
    await sink_case('id-drift',[e(1,'STARTED'),e(2,skill='FOREIGN')])
    await sink_case('version-drift',[e(1,'STARTED'),e(2,version='9.0.0')])
asyncio.run(main())
