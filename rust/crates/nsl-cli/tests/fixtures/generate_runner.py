"""R12-S02 frozen Runtime/NSP/wire evidence for explicit mock host composition.
No runner exists in the Oracle: compare real frozen Runtime Result bytes after
verified NSP admission. The new host configuration is separate from Job 1.0.
"""
import asyncio
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json,sys
sys.stdout.reconfigure(encoding='utf-8',newline='\n')
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.core import INT,Completeness,DataClassification as C,decode_value,encode_value
from nsl.compiler import NslCompiler
from nsl.ir import canonical_json
from nsl.integration import SkillExecutionJob,RuntimeResultEnvelope
from nsl.runtime import RuntimeEngine
from nsl.security import RuntimeEnvironment
from nsl.tools import ToolContract,ToolContractCatalog,MockToolExecutor,MockToolResult,ToolExecutionError
from nsl.audit import InMemoryAuditSink
from nsl.nsp import NspBuilder
from nsl.nsp_verification import NspVerifier,NspVerificationPolicy
from nsl.adapters.ed25519 import Ed25519PackageSigner,Ed25519TrustStore
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

PRINCIPAL=dict(tenant_id='tenant-a',subject_id='subject-a',actor_type='USER',roles=['reader'],scopes=['nsl:skill:execute','read'],auth_context_ref='auth:reference',verification='VERIFIED',on_behalf_of=None)
PROFILE=dict(format='NEX-NSL-RUNNER-HOST',schema_version='1.0',mode='DEVELOPMENT_MOCK',packages=['skill.nsp'],tool_contracts='contracts.json',mock_fixture='fixtures.json',trust='trust.json')
# Publicly known synthetic seed, used only by fixture generation; not a host key.
SEED=bytes([17])*32
PUBLIC=Ed25519PrivateKey.from_private_bytes(SEED).public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
KEYID='synthetic-runner-key'

def emit(row):print(canonical_json(row).decode('utf-8'))
async def case(language,count,mode,signed=False,classification='INTERNAL',complete='COMPLETE'):
    cls=C(classification)
    contract=ToolContract('TEST.READ','1.0.0','READ',(('x',INT),),INT,'read',cls)
    catalog=ToolContractCatalog((contract,))
    reads='\n'.join(f'let v{i}=read TEST.READ(x:n);' for i in range(count))
    check='check RULE {assert false;severity ERROR;on_fail STOP;message "검증";}' if mode=='check-fail' else ''
    source=f'''language NSL "{language}"; skill TEST.RUNNER {{version "1.0.0";risk {'READ_VALIDATE' if language=='0.1' else 'READ_ONLY'};requires {{tool TEST.READ version "1.0.0";}} limits {{tool_calls 3;loop_iterations 1;emitted_rows 1;collection_size 10;}}input {{n:Int classification {cls};}}output {{value:Int classification {cls};}}{reads}{check}emit {{value:{f'v{count-1}' if count else 'n'};}} }}'''
    compiled=NslCompiler(catalog).compile(source)
    signer=Ed25519PackageSigner(KEYID,SEED) if signed else None
    package=NspBuilder().build([compiled.nso_bytes],signer=signer)
    trust=dict(format='NEX-NSL-RUNNER-TRUST',schema_version='1.0',environment='DEVELOPMENT',allow_unsigned_development=not signed,verification_keys=[dict(key_id=KEYID,public_key_hex=PUBLIC.hex())] if signed else [])
    verified=NspVerifier(policy=NspVerificationPolicy(RuntimeEnvironment.DEVELOPMENT,not signed),signature_verifier=Ed25519TrustStore({KEYID:PUBLIC}) if signed else None).verify(package.data)
    skill=verified.skills[0].skill
    fixture=dict(format='NEX-NSL-RUNNER-MOCK',schema_version='1.0',tools=[])
    if mode!='missing-handler':fixture['tools']=[dict(tool_id='TEST.READ',version='1.0.0',cases=[dict(arguments={'x':2 if mode=='missing-case' else 1},result=7,completeness=complete)])]
    contract_data=dict(tool_id='TEST.READ',version='1.0.0',capability='READ',inputs=[dict(name='x',type=INT.to_data())],output=INT.to_data(),required_scope='read',output_classification=cls.value,timeout_ms=30000,risk='READ_ONLY',empty_is_valid=True)
    principal=deepcopy(PRINCIPAL)
    if mode=='no-execute-scope':principal['scopes']=['read']
    if mode=='no-read-scope':principal['scopes']=['nsl:skill:execute']
    job_data=dict(format='NEX-NSL-SKILL-EXECUTION-JOB',schema_version='1.0',execution_id='exec-a',skill_id=skill.skill_id,skill_version=skill.skill_version,expected_semantic_hash=skill.semantic_hash,inputs={'n':'invalid' if mode=='invalid-input' else 1},input_provenance={'n':'USER'},runtime_context={},principal=principal,data_policy=dict(max_trace_classification='INTERNAL',snapshot_retention_days=30,audit_retention_days=90))
    job=SkillExecutionJob.from_data(job_data)
    handlers={}
    for tool in fixture['tools']:
        cases={sha256(canonical_json(encode_value(decode_value(c['arguments'])))).hexdigest():c for c in tool['cases']}
        def handler(arguments,cases=cases):
            key=sha256(canonical_json(encode_value(dict(arguments)))).hexdigest()
            if key not in cases:raise ToolExecutionError('MOCK_FIXTURE_NOT_FOUND','no matching fixture case for TEST.READ')
            c=cases[key];return MockToolResult(decode_value(c['result']),Completeness(c['completeness']))
        handlers[tool['tool_id']]=handler
    executor=MockToolExecutor(catalog,handlers)
    result=await RuntimeEngine(catalog).execute(skill,job.to_runtime_request(),executor,InMemoryAuditSink())
    raw=RuntimeResultEnvelope(result).to_bytes()
    assets={'skill.nsp':package.data,'contracts.json':canonical_json({'tools':[contract_data]}),'fixtures.json':canonical_json(fixture),'trust.json':canonical_json(trust)}
    emit(dict(name=f'{language}-{count}-{mode}-{signed}-{classification}-{complete}',language=language,mode=mode,profile=PROFILE,assets_hex={k:v.hex() for k,v in assets.items()},job_hex=job.to_bytes().hex(),expected_result_hex=raw.hex(),expected_result_sha256=sha256(raw).hexdigest(),mock_calls=executor.call_count,live_write_calls=0,package_hash=verified.package_hash,rust_error='Runtime' if mode=='invalid-input' else None,approved_difference='R6-S07-ADMISSION' if mode=='invalid-input' else None))
for language in ('0.1','0.2'):
    for count in (0,1,2):asyncio.run(case(language,count,'normal'))
    for mode in ('check-fail','invalid-input','no-execute-scope','no-read-scope','missing-handler','missing-case'):asyncio.run(case(language,1,mode))
    asyncio.run(case(language,1,'normal',True))
    for cls in ('PUBLIC','CONFIDENTIAL','RESTRICTED'):asyncio.run(case(language,1,'normal',False,cls))
    for complete in ('PARTIAL','UNKNOWN'):asyncio.run(case(language,1,'normal',False,'INTERNAL',complete))

# Frozen controlled artifact admission; this initial host lacks all WRITE
# services and Job 1.0 supplies no business identity. No prefix/provider executes.
from nsl.ir import NsoCodec
base=json.loads((Path(__file__).resolve().parents[3]/'nsl-runtime/tests/fixtures/controlled-runtime-base.json').read_text(encoding='utf-8'))
skill=NsoCodec.decode(bytes.fromhex(base['skill']))
package=NspBuilder().build([NsoCodec.encode(skill)])
verified=NspVerifier(policy=NspVerificationPolicy(RuntimeEnvironment.DEVELOPMENT,True)).verify(package.data)
job=SkillExecutionJob.from_data(dict(format='NEX-NSL-SKILL-EXECUTION-JOB',schema_version='1.0',execution_id='exec-a',skill_id=skill.skill_id,skill_version=skill.skill_version,expected_semantic_hash=skill.semantic_hash,inputs={},input_provenance={},runtime_context={},principal=PRINCIPAL,data_policy=dict(max_trace_classification='INTERNAL',snapshot_retention_days=30,audit_retention_days=90)))
assets={'skill.nsp':package.data,'contracts.json':canonical_json({'tools':[]}),'fixtures.json':canonical_json(dict(format='NEX-NSL-RUNNER-MOCK',schema_version='1.0',tools=[])),'trust.json':canonical_json(dict(format='NEX-NSL-RUNNER-TRUST',schema_version='1.0',environment='DEVELOPMENT',allow_unsigned_development=True,verification_keys=[]))}
emit(dict(name='controlled-write-missing-host-services',mode='write-blocked',profile=PROFILE,assets_hex={k:v.hex() for k,v in assets.items()},job_hex=job.to_bytes().hex(),expected_result_hex=None,mock_calls=0,live_write_calls=0,package_hash=verified.package_hash,rust_error='Unavailable',approved_difference=None,oracle_observation=dict(package_verified=True,business_operation_id=job.to_runtime_request().business_operation_id,runtime_executed=False)))
