"""Read-only fixed-Oracle Worker/resolver/progress fault injection.
No pytest regression, live provider or production source mutation.
"""
import asyncio
import json
from pathlib import Path
import sys
sys.stdout.reconfigure(encoding='utf-8',newline='\n')
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.compiler import NslCompiler
from nsl.core import INT,DataClassification
from nsl.tools import ToolContract,ToolContractCatalog,MockToolExecutor
from nsl.runtime import RuntimeEngine
from nsl.audit import InMemoryAuditSink
from nsl.nsp import NspBuilder
from nsl.nsp_verification import NspVerifier,NspVerificationPolicy
from nsl.security import RuntimeEnvironment
from nsl.integration import SkillExecutionJob,VerifiedPackageSkillResolver,InMemoryProgressSink,ProgressEvent,ProgressState
from nsl.worker import SkillExecutionWorker

PRINCIPAL=dict(tenant_id='tenant-a',subject_id='subject-a',actor_type='USER',roles=['reader'],scopes=['nsl:skill:execute','read'],auth_context_ref='auth:reference',verification='VERIFIED',on_behalf_of=None)

async def worker_case(language,mode):
    contract=ToolContract('TEST.READ','1.0.0','READ',(('x',INT),),INT,'read',DataClassification.INTERNAL)
    catalog=ToolContractCatalog((contract,))
    source=f'''language NSL "{language}";skill ACTUAL {{version "1.0.0";risk {'READ_VALIDATE'if language=='0.1'else'READ_ONLY'};requires {{tool TEST.READ version "1.0.0";}}limits {{tool_calls 1;loop_iterations 1;emitted_rows 1;collection_size 10;}}input {{n:Int;}}output {{value:Int;}}let value=read TEST.READ(x:n);emit {{value:value;}}}}'''
    compiled=NslCompiler(catalog).compile(source)
    package=NspBuilder().build([compiled.nso_bytes])
    verified=NspVerifier(policy=NspVerificationPolicy(RuntimeEnvironment.DEVELOPMENT,True)).verify(package.data)
    actual=VerifiedPackageSkillResolver([verified])
    skill=actual.resolve('ACTUAL','1.0.0').skill
    class WrongSelectorResolver:
        def resolve(self,skill_id,skill_version):return actual.resolve('ACTUAL','1.0.0')
    job=SkillExecutionJob.from_data(dict(format='NEX-NSL-SKILL-EXECUTION-JOB',schema_version='1.0',execution_id='exec-a',skill_id='WANTED'if mode=='wrong-id'else'ACTUAL',skill_version='9.0.0'if mode=='wrong-version'else'1.0.0',expected_semantic_hash=skill.semantic_hash,inputs={'n':1},input_provenance={'n':'USER'},runtime_context={},principal=PRINCIPAL,data_policy=dict(max_trace_classification='INTERNAL',snapshot_retention_days=30,audit_retention_days=90)))
    tools=MockToolExecutor(catalog,{'TEST.READ':lambda arguments:7})
    progress=InMemoryProgressSink();audit=InMemoryAuditSink()
    worker=SkillExecutionWorker(runtime=RuntimeEngine(catalog),resolver=actual if mode=='normal'else WrongSelectorResolver(),tools=tools,audit_sink=audit,progress_sink=progress)
    result=await worker.execute(job)
    return dict(language=language,mode=mode,job=dict(skill_id=job.skill_id,skill_version=job.skill_version,semantic_hash=job.expected_semantic_hash),result=dict(skill_id=result.runtime_result.skill_id,skill_version=result.runtime_result.skill_version,semantic_hash=result.runtime_result.semantic_hash,status=result.runtime_result.status.value),progress=[e.to_data()for e in progress.events],mock_read_calls=tools.call_count,live_write_calls=0)

async def progress_case(field):
    sink=InMemoryProgressSink()
    await sink.publish(ProgressEvent('exec-a',1,ProgressState.STARTED,'ACTUAL','1.0.0'))
    await sink.publish(ProgressEvent('exec-a',2,ProgressState.RUNNING,'FOREIGN'if field=='skill_id'else'ACTUAL','9.0.0'if field=='skill_version'else'1.0.0'))
    return dict(field=field,accepted=True,events=[e.to_data()for e in sink.events])

async def main():
    workers=[await worker_case(language,mode)for language in ('0.1','0.2')for mode in ('normal','wrong-id','wrong-version')]
    sinks=[await progress_case(field)for field in ('skill_id','skill_version')]
    print(json.dumps(dict(workers=workers,progress_identity_drift=sinks),sort_keys=True,separators=(',',':')))
asyncio.run(main())
