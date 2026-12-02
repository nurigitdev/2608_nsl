"""R10-S05 fixed Oracle preflight: synthetic keys; no pytest invocation."""
import sys,json,runpy
from pathlib import Path
from datetime import datetime,UTC,timedelta
from dataclasses import replace
from hashlib import sha256
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.adapters.ed25519 import Ed25519PackageSigner,Ed25519TrustStore
from nsl.nsp import NspBuilder
from nsl.nsp_verification import NspVerifier,NspVerificationPolicy
from nsl.preflight import ExecutionTrustProfile,RuntimePreflightValidator,MAX_TRUST_AGE_SECONDS
from nsl.trust import VerifiedSkillArtifact,TrustStatus
from nsl.security import RuntimeEnvironment
from nsl.ir import NsoCodec,canonical_json
PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
h=runpy.run_path(str(Path(sys.argv[1])/'tests/test_v0_2_production_write_trust.py'))
NOW=datetime(2026,10,20,4,tzinfo=UTC);AT=NOW-timedelta(seconds=30)
SKILLS={name:h['_'+name+'_skill']() for name in ['write','read']}
SIGNER=Ed25519PackageSigner('key.test',bytes([7])*32)
COUNT=0
def raw_profile(a):return dict(tenant_id='tenant-a',environment='PRODUCTION',trust_policy_id='policy.test',expected_package_id=a.trust.package_id if a.trust else 'nsp:sha256:'+'b'*64,expected_artifact_hash=a.artifact_hash,expected_semantic_hash=a.semantic_hash,trusted_publisher_ids=['publisher.test'],trusted_signing_key_ids=['key.test'],max_trust_age_seconds=60,allow_unsigned_development=False)
def emit(name,*,kind='write',signed=True,profile=None,mutate=None,now=NOW,verified_at=AT):
 global COUNT
 skill=SKILLS[kind];raw=NsoCodec.encode(skill)
 if signed:
  wire=NspBuilder().build([raw],signer=SIGNER)
  package=NspVerifier(policy=NspVerificationPolicy(RuntimeEnvironment.PRODUCTION),signature_verifier=Ed25519TrustStore({SIGNER.key_id:SIGNER.public_key_bytes})).verify(wire.data)
  a=package.trusted_artifacts(publisher_id='publisher.test',trust_policy_id='policy.test',verified_at=verified_at)[0]
 else:a=VerifiedSkillArtifact(skill,'sha256:'+sha256(raw).hexdigest(),None)
 p=raw_profile(a);p.update(profile or {});mutate=mutate or {}
 # Object-level tampering is test-only, corresponding to Oracle's own defensive
 # tests. Rust applies these only inside a private cfg(test) module.
 if mutate.get('artifact_hash'):object.__setattr__(a,'artifact_hash','sha256:'+'0'*64)
 if mutate.get('semantic_rehash'):
  object.__setattr__(a.skill,'semantic_hash','sha256:'+'0'*64)
  object.__setattr__(a,'artifact_hash','sha256:'+sha256(NsoCodec.encode(a.skill)).hexdigest())
 if mutate.get('invalid_artifact'):object.__setattr__(a.skill,'skill_id','')
 if mutate.get('status'):object.__setattr__(a.trust,'trust_status',TrustStatus(mutate['status']))
 if mutate.get('package_id'):object.__setattr__(a.trust,'package_id','nsp:sha256:'+'f'*64)
 stage='profile';difference=None
 try:
  args=dict(p);args['environment']=RuntimeEnvironment(args['environment'])
  for k in ['trusted_publisher_ids','trusted_signing_key_ids']:args[k]=frozenset(args[k])
  prof=ExecutionTrustProfile(**args);stage='validate'
  e=RuntimePreflightValidator().validate(a,prof,now=now)
  outcome=['ok',dict(tenant_id=e.tenant_id,environment=e.environment.value,status=e.status.value,checked_at=e.checked_at.isoformat(),artifact_hash=e.artifact_hash,skill_semantic_hash=e.skill_semantic_hash,package_id=e.package_id,trust_policy_id=e.trust_policy_id)]
 except Exception as e:
  if hasattr(e,'reason_code'):outcome=['blocked',e.reason_code,str(e)]
  else:
   outcome=['error',stage,type(e).__name__]
   if isinstance(e,OverflowError):difference='expiry-overflow'
 print(name,canonical_json(dict(skill=raw.hex(),signed=signed,verified_at=verified_at.isoformat(),profile=p,mutate=mutate,now=now.isoformat(),expected=outcome,approved_difference=difference)).hex(),sep='\t');COUNT+=1
print('# Python Oracle '+PIN)
for kind in ['read','write']:
 for signed in [False,True]:
  for env in ['PRODUCTION','DEVELOPMENT']:
   for allow in [False,True]:emit(f'matrix-{kind}-{signed}-{env}-{allow}',kind=kind,signed=signed,profile=dict(environment=env,allow_unsigned_development=allow))
for key,value in [('expected_package_id','other'),('expected_artifact_hash','sha256:'+'f'*64),('expected_semantic_hash','sha256:'+'f'*64),('trust_policy_id','other'),('trusted_publisher_ids',['other']),('trusted_signing_key_ids',['other'])]:emit('binding-'+key,profile={key:value})
for age in [-1,0,1,MAX_TRUST_AGE_SECONDS-1,MAX_TRUST_AGE_SECONDS,MAX_TRUST_AGE_SECONDS+1,None]:emit('age-'+str(age),profile=dict(max_trust_age_seconds=age))
for offset in [-1,0,1,59_999_999,60_000_000,60_000_001]:emit('ttl-us-'+str(offset),now=AT+timedelta(microseconds=offset))
for key in ['tenant_id','trust_policy_id','expected_package_id']:
 for value in ['', ' ', '\u001c', 'x', 'api_key=synthetic']:
  emit('profile-'+key+'-'+repr(value),profile={key:value})
for key in ['expected_artifact_hash','expected_semantic_hash']:
 for value in [None,'bad','sha256:'+'0'*63,'sha256:'+'A'*64]:emit('profile-'+key+'-'+repr(value),profile={key:value})
for key in ['trusted_publisher_ids','trusted_signing_key_ids']:
 for value in [[],[''],[' '],['api_key=synthetic']]:emit('profile-'+key+'-'+repr(value),profile={key:value})
for mode in ['artifact_hash','semantic_rehash','invalid_artifact','package_id']:
 emit('tamper-'+mode,mutate={mode:True})
for status in ['UNVERIFIED','REVOKED']:emit('status-'+status,mutate=dict(status=status))
emit('precedence-status-package',mutate=dict(status='REVOKED',package_id=True),profile=dict(expected_package_id='other'))
emit('precedence-package-publisher',profile=dict(expected_package_id='other',trusted_publisher_ids=['other']))
emit('precedence-artifact-semantic',profile=dict(expected_artifact_hash='sha256:'+'f'*64,expected_semantic_hash='sha256:'+'f'*64))
emit('dev-unbound',profile=dict(environment='DEVELOPMENT',trust_policy_id=None,expected_package_id=None,expected_artifact_hash=None,expected_semantic_hash=None,trusted_publisher_ids=[],trusted_signing_key_ids=[],max_trust_age_seconds=None))
emit('dev-unsigned-read-bindings-ignored',kind='read',signed=False,profile=dict(environment='DEVELOPMENT',expected_package_id='other'))
for now in [NOW.replace(tzinfo=None),NOW.astimezone(__import__('datetime').timezone(timedelta(hours=9)))]:emit('invalid-now-'+now.isoformat(),now=now)
maximum=datetime.max.replace(tzinfo=UTC)
emit('max-expiry-minus-1us',verified_at=maximum-timedelta(seconds=1),now=maximum-timedelta(microseconds=1),profile=dict(max_trust_age_seconds=1))
emit('max-expiry-exact',verified_at=maximum-timedelta(seconds=1),now=maximum,profile=dict(max_trust_age_seconds=1))
emit('approved-expiry-overflow',verified_at=maximum,now=maximum,profile=dict(max_trust_age_seconds=1))
emit('future-before-overflow',verified_at=maximum,now=maximum-timedelta(microseconds=1),profile=dict(max_trust_age_seconds=1))
print('cases='+str(COUNT),file=sys.stderr)
