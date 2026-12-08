# R13-S02 static collector: explicit synthetic ZIP creator OS, original generator retained.
"""R10-S04 original Oracle trust/package observations, synthetic keys only."""
import sys,json,copy
from pathlib import Path
from datetime import datetime
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile
sys.path.insert(0,str(Path(__file__).resolve().parents[4]/'tools'))
from synthetic_zip import unix_zip_info as ZipInfo
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.adapters.ed25519 import Ed25519PackageSigner,Ed25519TrustStore
from nsl.nsp import NspBuilder
from nsl.nsp_verification import NspVerifier,NspVerificationPolicy
from nsl.nsp_signatures import encode_signature_metadata
from nsl.security import RuntimeEnvironment
from nsl.trust import PackageTrustEvidence,VerifiedSkillArtifact,TrustStatus,package_id_for
from nsl.ir import canonical_json,NsoCodec
from dataclasses import replace

PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
BASE=Path(__file__).resolve().parents[3]/'nsl-package/tests/fixtures/package-oracle.tsv'
rows={line.split('\t',1)[0]:json.loads(bytes.fromhex(line.split('\t',1)[1])) for line in BASE.read_text().splitlines() if not line.startswith('#')}
INPUTS={name:rows['build-'+name]['input'] for name in ['one','ir11','mixed','two']}
KEY='publisher.key-0055';NOW='2026-10-20T06:00:00+00:00';HASH='sha256:'+'a'*64
COUNT=0
def evidence(e):return dict(package_id=e.package_id,package_hash=e.package_hash,publisher_id=e.publisher_id,signing_key_id=e.signing_key_id,verified_at=e.verified_at.isoformat(),trust_status=e.trust_status.value,trust_policy_id=e.trust_policy_id)
def artifact(a):return dict(skill_id=a.skill.skill_id,skill_version=a.skill.skill_version,artifact_hash=a.artifact_hash,semantic_hash=a.semantic_hash,artifact=NsoCodec.encode(a.skill).hex(),trust=None if a.trust is None else evidence(a.trust))
def repack(wire,mode):
 out=BytesIO()
 with ZipFile(BytesIO(wire)) as source,ZipFile(out,'w') as target:
  for info in source.infolist():
   data=source.read(info)
   if mode=='artifact' and info.filename.endswith('.nso'):data=data[:-1]+b'!'
   if info.filename=='signature.json' and mode=='hash':
    m=json.loads(data);m['package_sha256']='sha256:'+'f'*64;data=canonical_json(m)
   i=ZipInfo(info.filename,date_time=(1980,1,1,0,0,0));target.writestr(i,data)
  if mode=='extra':target.writestr(ZipInfo('extra.txt'),b'x')
 return out.getvalue()
def emit(name,kind,data):
 global COUNT
 stage='model';wire=None
 try:
  if kind=='package':
   signer=Ed25519PackageSigner(data['key_id'],bytes(range(1,33))) if data['signed'] else None
   p=NspBuilder().build([bytes.fromhex(s) for s in data['artifacts']],signer=signer)
   stage='policy';policy=NspVerificationPolicy(RuntimeEnvironment(data['environment']),data['allow_unsigned'])
   verifier=None if data['verifier']=='none' else Ed25519TrustStore({data['key_id'] if data['verifier']=='matching' else KEY:Ed25519PackageSigner(KEY,bytes(32) if data['verifier']=='wrong' else bytes(range(1,33))).public_key_bytes})
   stage='verify';wire=repack(p.data,data['tamper']) if data['tamper'] else p.data
   p=NspVerifier(policy=policy,signature_verifier=verifier).verify(wire)
   out=dict(manifest=p.manifest.to_data(),signature=None if p.signature is None else p.signature.to_data(),members=[dict(manifest=s.manifest.to_data(),artifact=s.artifact.hex(),package_hash=p.package_hash) for s in p.skills],evidence=None,artifacts=[])
   if data['issue']:
    stage='issue';args=dict(publisher_id=data['publisher_id'],trust_policy_id=data['trust_policy_id'],verified_at=datetime.fromisoformat(data['verified_at']))
    out['evidence']=evidence(p.trust_evidence(**args));out['artifacts']=[artifact(a) for a in p.trusted_artifacts(**args)]
  elif kind=='evidence':
   args=dict(data);args['verified_at']=datetime.fromisoformat(args['verified_at']);args['trust_status']=TrustStatus(args['trust_status']);out=evidence(PackageTrustEvidence(**args))
  elif kind=='package_id':out=package_id_for(data)
  else:
   skill=NsoCodec.decode(bytes.fromhex(data['artifact']))
   if data['mutate_semantic']:skill=replace(skill,semantic_hash='sha256:'+'0'*64)
   out=artifact(VerifiedSkillArtifact(skill,data['artifact_hash'],None))
  result=['ok',out]
 except Exception as e:result=['error',stage,str(getattr(e,'code',type(e).__name__))]
 print(name,canonical_json(dict(kind=kind,input=data,wire=None if wire is None else wire.hex(),expected=result)).hex(),sep='\t');COUNT+=1

print('# Python Oracle '+PIN)
default=dict(artifacts=INPUTS['one'],key_id=KEY,signed=True,environment='PRODUCTION',allow_unsigned=False,verifier='good',tamper=None,issue=True,publisher_id='publisher.finance',trust_policy_id='trust-policy-0055',verified_at=NOW)
for label,inputs in INPUTS.items():emit('package-'+label,'package',default|dict(artifacts=inputs))
for signed in [False,True]:
 for env in ['PRODUCTION','DEVELOPMENT']:
  for allow in [False,True]:
   for verifier in ['none','good','wrong']:
    emit(f'policy-{signed}-{env}-{allow}-{verifier}','package',default|dict(signed=signed,environment=env,allow_unsigned=allow,verifier=verifier,issue=False))
for signed in [False,True]:
 for mode in ['artifact','extra','hash']:
  emit(f'tamper-{signed}-{mode}','package',default|dict(signed=signed,tamper=mode,issue=False))
emit('unsigned-development-issuance','package',default|dict(signed=False,environment='DEVELOPMENT',allow_unsigned=True))
emit('unknown-signing-key','package',default|dict(key_id='publisher.other'))
emit('credential-signing-key','package',default|dict(key_id='api_key:synthetic',verifier='matching'))
for field in ['publisher_id','trust_policy_id']:
 for value in ['', ' ', '\u001c', 'api_key=synthetic', 'Bearer synthetic']:
  emit('issue-'+field+'-'+repr(value),'package',default|{field:value})
for when in [NOW,'2026-10-20T06:00:00.000001+00:00','0001-01-01T00:00:00+00:00','9999-12-31T23:59:59.999999+00:00']:
 emit('issue-time-'+when,'package',default|dict(verified_at=when))
base=dict(package_id='nsp:'+HASH,package_hash=HASH,publisher_id='publisher.finance',signing_key_id=KEY,verified_at=NOW,trust_status='VERIFIED',trust_policy_id='trust-policy-0055')
for status in ['VERIFIED','UNVERIFIED','REVOKED']:emit('evidence-status-'+status,'evidence',base|dict(trust_status=status))
for field in ['publisher_id','signing_key_id','trust_policy_id']:
 for value in ['', ' ', '\u001c', ' x ', '한글', 'api_key=synthetic', 'Bearer synthetic']:
  emit('evidence-'+field+'-'+repr(value),'evidence',base|{field:value})
for value in ['', 'bad','sha256:'+'a'*63,'sha256:'+'a'*65,'sha256:'+'A'*64,'sha256:'+'g'*64]:
 emit('hash-'+repr(value),'evidence',base|dict(package_hash=value))
 emit('id-for-'+repr(value),'package_id',value)
emit('id-for-valid','package_id',HASH)
for value in ['', 'nsp:sha256:'+'f'*64]:emit('id-mismatch-'+repr(value),'evidence',base|dict(package_id=value))
for when in ['2026-10-20T06:00:00','2026-10-20T15:00:00+09:00',NOW,'2026-10-20T06:00:00.999999+00:00']:
 emit('evidence-time-'+when,'evidence',base|dict(verified_at=when))
for label,inputs in INPUTS.items():
 raw=bytes.fromhex(inputs[0]);h='sha256:'+sha256(raw).hexdigest()
 emit('untrusted-'+label,'artifact',dict(artifact=raw.hex(),artifact_hash=h,mutate_semantic=False))
 emit('untrusted-bad-hash-'+label,'artifact',dict(artifact=raw.hex(),artifact_hash='sha256:'+'0'*64,mutate_semantic=False))
 emit('untrusted-mutated-'+label,'artifact',dict(artifact=raw.hex(),artifact_hash=h,mutate_semantic=True))
print('cases='+str(COUNT),file=sys.stderr)
