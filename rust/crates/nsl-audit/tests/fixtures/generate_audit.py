"""R11-S01 immutable Oracle observations; synthetic credentials only; no pytest.
Run: Python3.12 -I -B generate_audit.py INDEPENDENT_ORACLE_ARCHIVE.
Raw numeric lexemes and ordered pairs are test input transport, not NSL types.
"""
import sys,json,copy,math
from dataclasses import asdict,is_dataclass
from pathlib import Path
from decimal import Decimal
from datetime import date,datetime
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.audit import AuditEvent,AuditRecorder,InMemoryAuditSink,value_hash,RUNTIME_VERSION
from nsl.core import DataClassification,Money,encode_value
from nsl.security import DataHandlingPolicy,ExecutionPrincipal,PrincipalVerification
from nsl.ir import canonical_json
from nsl.data_protection import redact_data
PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
assert Path(sys.modules['nsl.audit'].__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve())
BASE=dict(execution_id='exec-audit-1',sequence=1,event_type='TEST',skill_id='TEST.AUDIT',skill_version='1.0.0',semantic_hash='sha256:'+'a'*64,runtime_version=RUNTIME_VERSION,tenant_id='tenant-a',subject_id='user-a',auth_context_ref='auth-a',retention_days=90,classification='INTERNAL',payload={'value':1},previous_event_hash=None)
def inflate(x):
 if isinstance(x,dict):
  if set(x)=={'$raw_number'}:
   s=x['$raw_number'];return float(s) if any(c in s for c in '.eE') or s in ['NaN','Infinity','-Infinity'] else int(s)
  if set(x)=={'$pairs'}:return {k:inflate(v) for k,v in x['$pairs']}
  if '$nsl' in x:
   t=x['$nsl'];v=x['value']
   if t=='Decimal':return Decimal(v)
   if t=='Money':return Money(Decimal(v),x['currency'])
   if t=='Date':return date.fromisoformat(v)
   if t=='DateTime':return datetime.fromisoformat(v)
  return {k:inflate(v) for k,v in x.items()}
 if isinstance(x,list):return [inflate(v) for v in x]
 return x
COUNT=0
def observe(kind,data):
 if kind=='hash':
  value=inflate(data);material=asdict(value) if is_dataclass(value) else value
  return ['ok',value_hash(value),canonical_json(encode_value(material)).hex()]
 if kind=='redact':return ['ok',canonical_json(encode_value(redact_data(inflate(data)))).hex()]
 if kind=='create':
  args=copy.deepcopy(data);args['classification']=DataClassification(args['classification']);args['payload']=inflate(args['payload'])
  event=AuditEvent.create(**args);event.verify();return ['ok',canonical_json(event.to_data()).hex()]
 if kind=='decode':
  event=AuditEvent.from_data(inflate(data));return ['ok',canonical_json(event.to_data()).hex()]
 sink=InMemoryAuditSink();cfg=data.get('correlation',{}).copy();p=cfg.pop('principal',None)
 if p is not None:
  cfg['principal']=ExecutionPrincipal(tenant_id=p['tenant_id'],subject_id=p['subject_id'],actor_type='USER',roles=frozenset(),scopes=frozenset(),auth_context_ref=p['auth_context_ref'],verification=PrincipalVerification.UNVERIFIED)
 policy=data.get('policy',{}).copy()
 if 'max_trace_classification' in policy:policy['max_trace_classification']=DataClassification(policy['max_trace_classification'])
 recorder=AuditRecorder(sink,DataHandlingPolicy(**policy),**cfg)
 for item in data['events']:
  snapshot=item.get('snapshot')
  if snapshot is not None:
   from types import SimpleNamespace
   snapshot=SimpleNamespace(snapshot_id=snapshot['snapshot_id'],value_hash=snapshot['value_hash'],classification=DataClassification(snapshot['classification']))
  recorder.emit(item.get('event_type','TEST'),inflate(item.get('payload',{})),DataClassification(item.get('classification','INTERNAL')),secure_snapshot_ref=snapshot,redacted_metadata=None if 'metadata' not in item else inflate(item['metadata']))
 return ['ok',[canonical_json(e.to_data()).hex() for e in sink.events],recorder.sequence,recorder.previous_event_hash]
def emit(name,kind,data,difference=None,path=None):
 global COUNT
 try:out=observe(kind,data)
 except Exception as e:out=['error',type(e).__name__]
 row=dict(kind=kind,input=data,oracle=out,approved_difference=difference,rust_error_path=path)
 print(name,canonical_json(row).hex(),sep='\t');COUNT+=1
print('# Python Oracle '+PIN)
for name,value in [('empty',{}),('null',None),('bool',True),('integer',-17),('unicode',{'한글😀':'café\n\u0000'}),('nested',{'items':[None,False,1,{'a':'b'}]}),('decimal',{'$nsl':'Decimal','value':'-0.00'}),('money',{'$nsl':'Money','value':'1234.500','currency':'KRW'}),('date',{'$nsl':'Date','value':'2026-12-02'}),('datetime',{'$nsl':'DateTime','value':'2026-12-02T03:04:05.000006+09:00'}),('4300',{'$raw_number':'9'*4300}),('4301',{'$raw_number':'9'*4301})]:emit('hash-'+name,'hash',value)
for name,value in [('money-encoded',{'$type':'Money','amount':'1234.500','currency':'KRW'}),('money-list',[{'$nsl':'Money','value':'1234.500','currency':'KRW'}]),('money-nested',{'money':{'$nsl':'Money','value':'1234.500','currency':'KRW'}})]:emit('hash-'+name,'hash',value)
for field in ['execution_id','event_type','skill_id','skill_version','semantic_hash','runtime_version']:
 for value in ['', ' ', '한글😀']:
  x=copy.deepcopy(BASE);x[field]=value;emit('create-'+field+'-'+repr(value),'create',x)
for seq in [-1,0,1,2,2**64,10**200]:
 x=copy.deepcopy(BASE);x['sequence']=seq;emit('create-sequence-'+str(seq),'create',x)
for retention in [-1,0,1,89,90,91,2**64]:
 x=copy.deepcopy(BASE);x['retention_days']=retention;emit('create-retention-'+str(retention),'create',x)
emit('create-base','create',BASE)
x=copy.deepcopy(BASE);x['classification']=DataClassification(x['classification']);valid=AuditEvent.create(**x).to_data()
emit('decode-base','decode',valid)
for k in valid:
 x=copy.deepcopy(valid);x.pop(k);emit('decode-missing-'+k,'decode',x)
for field in ['execution_id','event_type','skill_id','skill_version','semantic_hash','runtime_version','event_hash']:
 for value in ['',None,True,7,[],{}]:
  x=copy.deepcopy(valid);x[field]=value;emit('decode-field-'+field+'-'+repr(value),'decode',x)
for field in ['tenant_id','subject_id','auth_context_ref','previous_event_hash']:
 for value in ['',True,7,[],{}]:
  x=copy.deepcopy(valid);x[field]=value;emit('decode-optional-'+field+'-'+repr(value),'decode',x)
for field,values in [('schema_version',['2.0',None]),('sequence',[0,-1,False,'1']),('retention_days',[0,-1,False,'90']),('classification',['SECRET',None,1]),('payload',[[],None,1])]:
 for value in values:
  x=copy.deepcopy(valid);x[field]=value;emit('decode-'+field+'-'+repr(value),'decode',x)
x=copy.deepcopy(valid);x['extra']=1;emit('decode-extra','decode',x)
for field,value in [('payload',{'value':2}),('event_hash','sha256:'+'b'*64),('previous_event_hash','opaque-previous')]:
 x=copy.deepcopy(valid);x[field]=value;emit('decode-tamper-'+field,'decode',x)
for actual in DataClassification:
 for maximum in DataClassification:
  emit('record-class-'+actual.value+'-'+maximum.value,'record',dict(policy=dict(max_trace_classification=maximum.value),events=[dict(payload={'customer':'SYNTHETIC_CUSTOMER', 'amount':{'$nsl':'Money','value':'12.50','currency':'USD'}},classification=actual.value,metadata={'node_id':'n1','field_names':['customer','amount']})]))
emit('record-chain','record',dict(correlation=dict(execution_id='exec-chain',skill_id='TEST.CHAIN',skill_version='2.0',semantic_hash='sha256:'+'b'*64,principal=dict(tenant_id='tenant-a',subject_id='user-a',auth_context_ref='auth-a')),events=[dict(event_type=n,payload={'step':i}) for i,n in enumerate(['EXECUTION_STARTED','TOOL_STARTED','TOOL_COMPLETED','EXECUTION_COMPLETED'])]))
emit('record-principal-redaction','record',dict(correlation=dict(principal=dict(tenant_id='token=TENANT_SENTINEL',subject_id='password=SUBJECT_SENTINEL',auth_context_ref='Bearer AUTH_SENTINEL')),events=[dict(payload={})]))
for classification in ['PUBLIC','CONFIDENTIAL']:
 emit('record-snapshot-'+classification,'record',dict(events=[dict(payload={'snapshot_ref':'old','snapshot_hash':'old','redacted':False,'value_hash':'old'},classification=classification,metadata={'safe':'yes','value_hash':'old'},snapshot=dict(snapshot_id='snapshot-7',value_hash='sha256:'+'c'*64,classification='RESTRICTED'))]))
for key in ['password','API-Key','access_token','private.key','Key','İdToken','token','credentials','normal']:
 for value in [None,'',{'nested':'Bearer SYNTHETIC_TOKEN'}]:emit('redact-key-'+key+'-'+repr(value),'redact',{key:value})
for name,pairs in [('ascending',[['token=FIRST_SENTINEL',1],['token=SECOND_SENTINEL',2]]),('descending',[['token=SECOND_SENTINEL',2],['token=FIRST_SENTINEL',1]])]:
 emit('record-collision-'+name,'record',dict(events=[dict(payload={'$pairs':pairs})]))
for field in ['execution_id','skill_id','skill_version','semantic_hash','runtime_version','event_type']:
 marker='token=SYNTHETIC_AUDIT_SENTINEL';cfg={} if field=='event_type' else {field:marker}
 emit('approved-credential-'+field,'record',dict(correlation=cfg,events=[dict(event_type=marker if field=='event_type' else 'TEST',payload={})]),'audit-metadata-credential','$.event_type' if field=='event_type' else '$.'+field)
for name,token in [('fraction','1.25'),('negative-zero','-0.0'),('nan','NaN'),('positive-infinity','Infinity'),('negative-infinity','-Infinity')]:
 for maximum,location in [('RESTRICTED','payload'),('PUBLIC','payload'),('PUBLIC','metadata')]:
  args=dict(payload={'nested':[{'value':{'$raw_number':token}}]},classification='CONFIDENTIAL')
  if location=='metadata':args['metadata']=args['payload'];args['payload']={}
  emit('approved-number-'+name+'-'+maximum+'-'+location,'record',dict(policy=dict(max_trace_classification=maximum),events=[args]),'audit-number-policy','$.redacted_metadata.nested[0].value' if location=='metadata' else '$.payload.nested[0].value')
print('cases='+str(COUNT),file=sys.stderr)
