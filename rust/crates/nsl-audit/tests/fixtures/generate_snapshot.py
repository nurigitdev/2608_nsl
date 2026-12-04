"""R11-S02 frozen snapshot observations. Synthetic data; Python3.12 -I -B ARCHIVE.
The transport carries fixed-offset ISO text, plus an explicit invalid tzinfo case.
Original Oracle outcomes are never rewritten to match the approved Rust changes.
"""
import sys,json,copy
from pathlib import Path
from datetime import datetime,timedelta,timezone,tzinfo,UTC
from decimal import Decimal
from dataclasses import replace,asdict
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.audit import InMemorySnapshotStore
from nsl.core import DataClassification,Money,encode_value
from nsl.security import ExecutionPrincipal,PrincipalVerification,AuthorizationError
from nsl.ir import canonical_json
PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
assert Path(sys.modules['nsl.audit'].__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve())
NOW='2026-12-02T03:04:05.000006+00:00';MAX='9999-12-31T23:59:59.999999-23:59:59.999999'
class NoOffset(tzinfo):
 def utcoffset(self,dt):return None
 def dst(self,dt):return None

def clock(spec):
 text=spec['iso'];at=max(text.find('+',11),text.find('-',11))
 if at<0:wall=datetime.fromisoformat(text);return wall.replace(tzinfo=NoOffset()) if spec.get('kind')=='no-offset' else wall
 wall=datetime.fromisoformat(text[:at]);zone=text[at:];parts=zone[1:].split(':');sec,_,fraction=(parts[2] if len(parts)>2 else '0').partition('.')
 us=((int(parts[0])*60+int(parts[1]))*60+int(sec))*1_000_000+int((fraction+'000000')[:6]);us=us if zone[0]=='+' else -us
 return wall.replace(tzinfo=timezone(timedelta(microseconds=us)))

def inflate(x):
 if isinstance(x,dict):
  if '$nsl' in x:
   t=x['$nsl'];v=x['value']
   if t=='Int':return int(Decimal(v))
   if t=='Decimal':return Decimal(v)
   if t=='Money':return Money(Decimal(v),x['currency'])
  return {k:inflate(v) for k,v in x.items()}
 if isinstance(x,list):return [inflate(v) for v in x]
 return x

def principal(x):
 d=dict(tenant_id='tenant-a',subject_id='subject-a',actor_type='USER',roles=['member'],scopes=['nsl:replay:read','nsl:snapshot:delete'],auth_context_ref='auth-a',verification='VERIFIED',on_behalf_of=None);d.update(x)
 d['roles']=frozenset(d['roles']);d['scopes']=frozenset(d['scopes']);d['verification']=PrincipalVerification(d['verification'])
 return ExecutionPrincipal(**d)

def error(e):
 text=str(e)
 if isinstance(e,AuthorizationError):kind='Principal'
 elif isinstance(e,PermissionError):kind='CrossTenant' if 'cross-tenant' in text else 'Scope'
 elif isinstance(e,KeyError):kind='Expired' if 'expired' in text else 'NotFound'
 elif isinstance(e,OverflowError):kind='ExpiryOverflow'
 elif 'tenant_id' in text:kind='Tenant'
 elif 'retention_days' in text:kind='Retention'
 elif 'clock' in text:kind='Clock'
 elif 'metadata mismatch' in text:kind='Reference'
 elif 'plaintext integrity' in text:kind='Integrity'
 else:kind='Hash'
 return ['error',kind,type(e).__name__]

def put(**kwargs):return dict(op='put',slot='a',tenant='tenant-a',value={'value':7},classification='INTERNAL',days=1,**kwargs) if not kwargs else dict(dict(op='put',slot='a',tenant='tenant-a',value={'value':7},classification='INTERNAL',days=1),**kwargs)
def get(**kwargs):return dict(dict(op='get',slot='a'),**kwargs)
def delete(**kwargs):return dict(dict(op='delete',slot='a'),**kwargs)

def observe(cfg):
 current=[clock(cfg.get('clock',dict(iso=NOW)))];store=InMemorySnapshotStore(lambda:current[0]);refs={};results=[]
 for op in cfg['ops']:
  if op['op']=='clock':current[0]=clock(op);continue
  try:
   if op['op']=='put':
    ref=store.put(op['tenant'],inflate(op['value']),DataClassification(op['classification']),op['days'],None if 'hash_material' not in op else inflate(op['hash_material']));refs[op['slot']]=ref;out=['ok',asdict(ref)]
   elif op['op']=='purge':out=['ok',store.purge_expired()]
   else:
    ref=refs[op['slot']];changes=copy.deepcopy(op.get('reference',{}))
    if 'classification' in changes:changes['classification']=DataClassification(changes['classification'])
    ref=replace(ref,**changes);p=principal(op.get('principal',{}))
    if op['op']=='get':out=['ok',encode_value(store.get(ref,p))]
    else:store.delete(ref,p);out=['ok']
  except Exception as e:out=error(e)
  results.append(out)
 # Private state is evidence only. Rust unit tests inspect its own private state;
 # public ID probes below independently expose failure counter gaps.
 return results
COUNT=0

def emit(name,ops,initial=None,difference=None):
 global COUNT
 cfg=dict(ops=ops)
 if initial is not None:cfg['clock']=initial
 results=observe(cfg)
 print(name,canonical_json(dict(input=cfg,oracle=results,approved_difference=difference)).hex(),sep='\t');COUNT+=1

print('# Python Oracle '+PIN)
for c in DataClassification:
 for name,v in [('empty',{}),('scalar',True),('list',[None,False,1,'한글😀']),('decimal',{'$nsl':'Decimal','value':'-0.00'}),('money',{'$nsl':'Money','value':'12.500','currency':'KRW'}),('money-encoded',{'$type':'Money','amount':'12.500','currency':'KRW'}),('nested',{'rows':[{'money':{'$nsl':'Money','value':'12.500','currency':'KRW'}}]})]:
  emit('roundtrip-'+c.value+'-'+name,[put(value=v,classification=c.value),get(),delete(),get()])
for tenant in ['', ' ', '\u001c', 'tenant-a', '한글😀']:
 emit('tenant-'+repr(tenant),[put(tenant=tenant)])
for days in [-1,0,1,29,30,31]:emit('days-'+str(days),[put(days=days),get()] if days>0 else [put(days=days)])
for key,values in [('tenant_id',['', 'tenant-b','token=SYNTHETIC_TENANT']),('subject_id',['','password=SYNTHETIC_SUBJECT']),('actor_type',['INVALID','SERVICE']),('auth_context_ref',['','Bearer SYNTHETIC_AUTH']),('roles',[[''],['admin']]),('scopes',[[],[''],['nsl:replay:read'],['nsl:snapshot:delete'],['nsl:replay:read:other'],['NSL:REPLAY:READ']]),('verification',['UNVERIFIED']),('on_behalf_of',['','token=SYNTHETIC_ACTOR'])]:
 for value in values:
  for method in ['get','delete']:
   emit('principal-'+key+'-'+repr(value)+'-'+method,[put(),dict(op=method,slot='a',principal={key:value}),get()])
for field,values in [('snapshot_id',['missing']),('tenant_id',['tenant-b']),('classification',['PUBLIC','RESTRICTED']),('value_hash',['wrong','sha256:'+'0'*64]),('expires_at',[None,'2026-12-03T03:04:05.000006Z','2026-12-03T12:04:05.000006+09:00','2030-01-01T00:00:00+00:00'])]:
 for value in values:
  for method in ['get','delete']:emit('reference-'+field+'-'+str(value)+'-'+method,[put(),dict(op=method,slot='a',reference={field:value}),get()])
for p in [dict(verification='UNVERIFIED'),dict(scopes=[])]:emit('principal-before-lookup-'+str(p),[put(),get(reference={'snapshot_id':'missing'},principal=p)])
for name,dt in [('utc',clock(dict(iso=NOW))),('plus-nine',datetime(2026,12,2,12,4,5,6,tzinfo=timezone(timedelta(hours=9)))),('minus-five',datetime(2026,12,1,22,4,5,6,tzinfo=timezone(timedelta(hours=-5)))),('fractional-offset',datetime(2026,12,2,3,4,5,6,tzinfo=timezone(timedelta(seconds=30,microseconds=123456)))),('subsecond-offset',datetime(2026,12,2,3,4,5,6,tzinfo=timezone(timedelta(microseconds=-500000))))]:
 deadline=dt+timedelta(days=1)
 for delta in [-1,0,1]:
  emit('expiry-'+name+'-'+str(delta),[put(),dict(op='clock',iso=(deadline+timedelta(microseconds=delta)).isoformat()),get(),get()],dict(iso=dt.isoformat()))
  emit('expiry-utc-equivalent-'+name+'-'+str(delta),[put(),dict(op='clock',iso=(deadline+timedelta(microseconds=delta)).astimezone(UTC).isoformat()),get(),get()],dict(iso=dt.isoformat()))
 emit('delete-expired-'+name,[put(),dict(op='clock',iso=deadline.isoformat()),delete(),get()],dict(iso=dt.isoformat()))
for text in ['0001-01-01T00:00:00+00:00','0001-01-01T00:00:00+23:59:59.999999','1900-02-28T23:59:59.999999+00:00','2000-02-28T00:00:00+00:00','2024-02-28T01:02:03.000001+09:00','9999-12-30T23:59:59.999999-23:59:59.999999']:
 emit('civil-'+text,[put(),get()],dict(iso=text))
emit('purge-lifecycle',[dict(op='purge'),put(slot='a'),put(slot='b',days=2),dict(op='clock',iso='2026-12-03T03:04:05.000006+00:00'),dict(op='purge'),get(slot='a'),get(slot='b'),dict(op='clock',iso='2026-12-04T03:04:05.000006+00:00'),dict(op='purge'),dict(op='purge')])
emit('alternate-hash-material',[put(value={'wrapper':'RAW_RESULT','value':7},hash_material={'value':7}),get()])
emit('explicit-none-hash-material',[put(hash_material=None),get()])
emit('money-none-hash-material',[put(value={'$nsl':'Money','value':'12.500','currency':'KRW'},hash_material=None),get()])
emit('false-hash-material',[put(hash_material=False),get()])
for name,initial,bad in [('naive',dict(iso='2026-12-02T03:04:05'),put()),('offsetless-tzinfo',dict(iso='2026-12-02T03:04:05',kind='no-offset'),put()),('expiry-overflow',dict(iso='9999-12-31T23:59:59.999999+00:00'),put()),('days-overflow',dict(iso=NOW),put(days=2**64)),('hash-integer-4301',dict(iso=NOW),put(value={'$nsl':'Int','value':'9'*4301})),('hash-material-integer-4301',dict(iso=NOW),put(hash_material={'$nsl':'Int','value':'9'*4301}))]:
 emit('approved-'+name,[bad,dict(op='clock',iso=NOW),put(slot='retry')],initial,'snapshot-clock-awareness' if name=='offsetless-tzinfo' else 'snapshot-put-atomicity')
 # Retain an existing record across failure; observing the next ID is independent
 # of private counter inspection and is intentionally different in Rust.
 if name not in ['offsetless-tzinfo','naive','expiry-overflow']:
  emit('approved-existing-'+name,[put(slot='existing'),bad,put(slot='retry'),get(slot='existing')],dict(iso=NOW),'snapshot-put-atomicity')
print('cases='+str(COUNT),file=sys.stderr)
