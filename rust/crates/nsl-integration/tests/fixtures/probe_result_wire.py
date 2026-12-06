"""Synthetic R12-S01 investigation. No genuine secrets or live provider calls."""
import sys, json, asyncio, hashlib
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.core import STRING,Completeness,DataClassification as C,Presence,ExecutionStatus
from nsl.compiler import NslCompiler
from nsl.runtime import RuntimeEngine,ExecutionRequest
from nsl.runtime_models import ExecutionResult,RuntimeErrorInfo,ResourceUsage,EmitRecord
from nsl.core import ValueEnvelope
from nsl.integration import RuntimeResultEnvelope,StructuredInputs,ProgressEvent,ProgressState
from nsl.security import ExecutionPrincipal,PrincipalVerification,DataHandlingPolicy
from nsl.tools import ToolContract,ToolContractCatalog,ToolResultEnvelope,tool_result_hash
from nsl.audit import InMemoryAuditSink
from nsl.data_protection import find_credential_path
from dataclasses import replace
sys.stdout.reconfigure(encoding='utf-8',newline='\n')
SYNTHETIC='Bearer SYNTHETIC_TEST_ONLY'
SAFE='ordinary business text'
principal=ExecutionPrincipal('tenant-a','subject-a','USER',frozenset({'reader'}),frozenset({'read','nsl:skill:execute'}),'auth:reference',PrincipalVerification.VERIFIED)
rows=[]
def observe(name,result,calls=0):
 envelope=RuntimeResultEnvelope(result)
 raw=envelope.to_bytes()
 rows.append(dict(name=name,accepted=True,status=result.status.value,provider_calls=calls,live_write_calls=0,synthetic_marker_present=SYNTHETIC.encode() in raw,credential_path=find_credential_path(envelope.to_data()),canonical_bytes_sha256=hashlib.sha256(raw).hexdigest(),byte_length=len(raw)))
base=ExecutionResult('exec-a','TEST.WIRE','1.0.0','sha256:'+'1'*64,ExecutionStatus.COMPLETED,Completeness.COMPLETE,(),(),ResourceUsage(0,0,0,0))
for name,result in [
 ('control',base),
 ('execution-identity',replace(base,execution_id=SYNTHETIC)),
 ('runtime-error',replace(base,status=ExecutionStatus.FAILED,error=RuntimeErrorInfo('NSL-E8002','RUNTIME',SYNTHETIC))),
 ('output-value',replace(base,outputs=(EmitRecord({'value':ValueEnvelope.complete(SYNTHETIC,STRING,C.PUBLIC)}),))),
]: observe(name,result)
class Provider:
 def __init__(self,value):self.calls=0;self.value=value
 async def execute(self,r):
  self.calls+=1
  return ToolResultEnvelope(r.invocation_id,r.tool_id,r.tool_version,self.value,STRING,Presence.PRESENT,Completeness.COMPLETE,C.PUBLIC,tool_result_hash(self.value))
async def run(language,value):
 catalog=ToolContractCatalog((ToolContract('TEST.READ','1.0.0','READ',(),STRING,'read',C.PUBLIC),))
 source=f'''language NSL "{language}"; skill TEST.WIRE {{version "1.0.0";risk {'READ_VALIDATE' if language=='0.1' else 'READ_ONLY'};requires {{tool TEST.READ version "1.0.0";}} limits {{tool_calls 1;loop_iterations 1;emitted_rows 1;collection_size 1;}} input {{}} output {{value: String classification PUBLIC;}} let result = read TEST.READ(); emit {{value: result;}} }}'''
 compiled=NslCompiler(catalog).compile(source)
 provider=Provider(value)
 result=await RuntimeEngine(catalog).execute(compiled.skill,ExecutionRequest('exec-a',{}, {},principal,DataHandlingPolicy()),provider,InMemoryAuditSink())
 observe(language+('-runtime-sensitive' if value==SYNTHETIC else '-runtime-control'),result,provider.calls)
for language in ('0.1','0.2'):
 for value in (SAFE,SYNTHETIC):asyncio.run(run(language,value))
controls={}
for name,fn in [('structured-input',lambda:StructuredInputs({'value':SYNTHETIC})),('progress',lambda:ProgressEvent(SYNTHETIC,1,ProgressState.STARTED,'TEST.WIRE','1.0.0'))]:
 try:fn();controls[name]='accepted'
 except Exception as e:controls[name]=type(e).__name__
print(json.dumps(dict(cases=rows,controls=controls),ensure_ascii=False,sort_keys=True,separators=(',',':')))
