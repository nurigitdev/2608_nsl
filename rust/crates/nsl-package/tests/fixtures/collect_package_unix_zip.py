# R13-S02 static collector: explicit synthetic ZIP creator OS, original generator retained.
"""R10-S01 fixed Oracle NSP wire/build/validation cases. Python3.12 -I -B ARCHIVE."""
import sys,runpy,json,copy,warnings,struct
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile,ZIP_STORED,ZIP_DEFLATED
sys.path.insert(0,str(Path(__file__).resolve().parents[4]/'tools'))
import synthetic_zip as _fixture_zip
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from nsl.nsp import NspBuilder
from nsl.nsp_verification import *
from nsl.ir import canonical_json,NsoCodec
h=runpy.run_path(str(Path(sys.argv[1])/'tests/test_package_verification_and_signature.py'))
b=runpy.run_path(str(Path(sys.argv[1])/'tests/test_nsp_format_and_builder.py'))
v=runpy.run_path(str(Path(sys.argv[1])/'tests/test_v0_2_controlled_runtime.py'))
PIN='28a949ec96581cbdc52c8133527b23bb5b72ee0a'
BASE=h['NSP'];NSO=h['NSO'];M=h['_manifest_payload']();COUNT=0
DEFAULT=dict(max_package_bytes=4_000_000,max_members=1024,max_member_bytes=2_000_000,max_total_uncompressed_bytes=4_000_000)
def decoded(p):return ['ok',p.manifest.to_data(),None if p.signature is None else p.signature.to_data(),[s.artifact.hex() for s in p.skills]]
def emit(name,kind,data,limits=None):
 global COUNT
 cfg=DEFAULT|dict(limits or {})
 try:
  l=NspVerificationLimits(**cfg)
  if kind=='build':
   x=NspBuilder().build([bytes.fromhex(s) for s in data]);out=['ok',x.data.hex(),x.manifest.to_data()]
  else:out=decoded(NspVerifier(policy=h['DEVELOPMENT_UNSIGNED'],limits=l,signature_verifier=h['RecordingSignatureVerifier']()).verify(bytes.fromhex(data)))
 except Exception as e:out=['error',str(getattr(e,'code',type(e).__name__))]
 print(name,canonical_json(dict(kind=kind,input=data,limits=cfg,expected=out)).hex(),sep='\t');COUNT+=1

def wire_package(manifest,artifact=NSO):return archive([('manifest.json',manifest)]+([] if artifact is None else [('skills/0001.nso',artifact)]))
def package(payload,artifact=NSO):return wire_package(canonical_json(payload),artifact)
def archive(members):
 stream=BytesIO()
 with ZipFile(stream,'w',compression=ZIP_STORED) as z:
  for name,data in members:z.writestr(_fixture_zip.unix_zip_info(name,date_time=(1980,1,1,0,0,0)),data)
 return stream.getvalue()
def changed(field,value):
 m=copy.deepcopy(M);m['skills'][0][field]=value;h['_recompute_package_hash'](m);return package(m)
print('# Python Oracle '+PIN)
inputs=[NSO,b['_renamed_nso']('FINANCE.ANNUAL_BUDGET_CHECK'),NsoCodec.encode(v['_compiled']()[2]),b['_renamed_nso']('FINANCE.Z_CHECK')]
for name,x in [('one',[inputs[0]]),('two',inputs[:2]),('reverse',inputs[:2][::-1]),('ir11',[inputs[2]]),('mixed',inputs),('pretty',[json.dumps(json.loads(NSO),indent=2).encode()]),('empty',[]),('duplicate',[NSO,NSO]),('bad',[b'bad']),('empty-artifact',[b''])]:emit('build-'+name,'build',[s.hex() for s in x])
for name,p in [('base',BASE),('two',NspBuilder().build(inputs[:2])),('mixed',NspBuilder().build(inputs)),('signed',NspBuilder().build([NSO],h['DeterministicSigner']()))]:emit('decode-'+name,'decode',p.data.hex())
for name,off,value,n in [('local-compression',8,8,2),('local-encryption',6,1,2),('local-crc',14,0,4),('local-size',18,0,4)]:
 x=bytearray(BASE.data);x[off:off+n]=value.to_bytes(n,'little');emit(name,'decode',x.hex())
for path in ['../escape','/absolute','C:/drive','skills//x','skills/./x','skills/../x','skills/한글','skills\\x','skills/','skills/link']:
 with warnings.catch_warnings():warnings.simplefilter('ignore');x=_fixture_zip.append_member(BASE.data,path)
 emit('path-'+repr(path),'decode',x.hex())
for mode in [0,0o100644,0o120777,0o040755,0o020666,0o010644]:
 s=BytesIO()
 with ZipFile(s,'w') as z:
  for name,data in [('manifest.json',canonical_json(M)),('skills/0001.nso',NSO)]:
   i=_fixture_zip.unix_zip_info(name);i.create_system=3;i.external_attr=mode<<16;z.writestr(i,data)
 emit('mode-'+str(mode),'decode',s.getvalue().hex())
for name,x in [('duplicate',_fixture_zip.append_member(BASE.data,'manifest.json')),('extra',_fixture_zip.append_member(BASE.data,'other.json')),('compressed',_fixture_zip.append_member(BASE.data,'bad',compression=ZIP_DEFLATED)),('encrypted',h['_set_first_central_flag'](BASE.data,1)),('missing-manifest',archive([('other',b'{}')])),('missing-skill',package(M,None)),('not-zip',b'bad'),('empty-zip',archive([]))]:emit(name,'decode',x.hex())
for n in [0,1,21,22,len(BASE.data)-23,len(BASE.data)-1]:emit('truncated-'+str(n),'decode',BASE.data[:n].hex())
for suffix in [b'junk',b'PK\x05\x06junk']:emit('trailing-'+suffix.hex(),'decode',(BASE.data+suffix).hex())
for off in [30,BASE.data.find(b'PK\x01\x02')+16]:
 x=bytearray(BASE.data);x[off]^=1;emit('tamper-'+str(off),'decode',x.hex())
for size in [0,1,len(NSO)-1,len(NSO),len(NSO)+1,True,None,'1']:
 emit('size-'+str(size),'decode',changed('size_bytes',size).hex())
for field in ['path','skill_id','skill_version','semantic_sha256','artifact_sha256']:
 for value in ['',None,7,'different','../escape','sha256:'+'f'*64]:
  emit('field-'+field+'-'+str(value),'decode',changed(field,value).hex())
for field in M:
 m=copy.deepcopy(M);m.pop(field);emit('missing-'+field,'decode',package(m).hex())
for field,value in [('format','BAD'),('schema_version','2.0'),('skills',[]),('skills',{}),('package_sha256','sha256:'+'0'*64),('extra',1)]:
 m=copy.deepcopy(M);m[field]=value;emit('root-'+field,'decode',package(m).hex())
for field in M['skills'][0]:
 m=copy.deepcopy(M);m['skills'][0].pop(field);emit('skill-missing-'+field,'decode',package(m).hex())
for raw in [b'[]',b'{',b'{"format":NaN}',json.dumps(M,indent=2).encode(),canonical_json(M).replace(b'"format":"NSP"',b'"format":"NSP","format":"NSP"'),b'\xff']:
 emit('manifest-raw-'+str(COUNT),'decode',wire_package(raw).hex())
m=copy.deepcopy(M);m['skills'].append(dict(m['skills'][0],path='skills/0002.nso'));h['_recompute_package_hash'](m);emit('duplicate-id','decode',package(m).hex())
for artifact in [b'bad',json.dumps(json.loads(NSO),indent=2).encode()]:
 import hashlib
 m=copy.deepcopy(M);m['skills'][0].update(size_bytes=len(artifact),artifact_sha256='sha256:'+hashlib.sha256(artifact).hexdigest());h['_recompute_package_hash'](m);emit('bad-artifact-'+str(COUNT),'decode',package(m,artifact).hex())
with ZipFile(BytesIO(BASE.data)) as z:sizes=[i.file_size for i in z.infolist()]
thresholds=dict(max_package_bytes=len(BASE.data),max_members=2,max_member_bytes=max(sizes),max_total_uncompressed_bytes=sum(sizes))
for field,n in thresholds.items():
 for value in sorted(set([0,1,n-1,n,n+1])):emit('limit-'+field+'-'+str(value),'decode',BASE.data.hex(),{field:value})
# ZIP64 local headers and data descriptors are accepted container variants.
s=BytesIO()
with ZipFile(s,'w') as z:
 for name,data in [('manifest.json',canonical_json(M)),('skills/0001.nso',NSO)]:
  with z.open(_fixture_zip.unix_zip_info(name),'w',force_zip64=True) as f:f.write(data)
emit('zip64-local','decode',s.getvalue().hex())
class Stream(BytesIO):
 def seekable(self):return False
 def seek(self,*a):raise OSError('not seekable')
s=Stream()
with ZipFile(s,'w') as z:
 z.writestr(_fixture_zip.unix_zip_info('manifest.json'),canonical_json(M));z.writestr(_fixture_zip.unix_zip_info('skills/0001.nso'),NSO)
emit('data-descriptor','decode',s.getvalue().hex())
# Signed wire metadata admission, with a recording test verifier only.
signed=NspBuilder().build([NSO],h['DeterministicSigner']())
with ZipFile(BytesIO(signed.data)) as z:meta=json.loads(z.read('signature.json'))
for field,values in [('key_id',['',None,'a'*128,'a'*129,'bad key','가']),('signature',['',None,'S'*85,'S'*86,'S'*87,'='*86]),('algorithm',['BAD',None]),('package_sha256',['sha256:'+'f'*64,'bad'])]:
 for value in values:
  m=copy.deepcopy(meta);m[field]=value;x=archive([('manifest.json',canonical_json(M)),('skills/0001.nso',NSO),('signature.json',canonical_json(m))]);emit('signature-'+field+'-'+str(value),'decode',x.hex())
# Structural failure precedence and metadata limits, including invalid raw names.
x=bytearray(BASE.data);x[0]^=1;emit('bad-local-magic','decode',x.hex())
x=_fixture_zip.append_member(BASE.data,'skills/evil.nso').replace(b'skills/evil.nso',b'skills/\xffvil.nso');emit('invalid-raw-name','decode',x.hex())
emit('wrong-member-set-same-count','decode',archive([('manifest.json',canonical_json(M)),('skills/0002.nso',NSO)]).hex())
m=copy.deepcopy(M);m['skills'].append(dict(m['skills'][0],path='skills/0002.nso',skill_id='FINANCE.SECOND'));h['_recompute_package_hash'](m);emit('manifest-count-limit','decode',package(m,None).hex(),{'max_members':2})
emit('negative-size','decode',changed('size_bytes',-1).hex())
def tiny(identity,value='1',ty='Int'):
 source=f'''language NSL "0.1"; skill {identity} {{ version "1.0.0"; risk READ_VALIDATE; limits {{ tool_calls 1; loop_iterations 1; emitted_rows 1; collection_size 1; }} input {{}} context {{}} output {{ value: {ty} classification INTERNAL; }} emit {{ value: {value}; }} }}'''
 return h['NslCompiler'](h['build_tool_catalog']()).compile(source).nso_bytes
small=[tiny('TEST.SMALL'+str(i)) for i in range(8)]
emit('build-small-batch','build',[s.hex() for s in small])
canonical=tiny('TEST.DECIMAL','1'+'0'*200+'.0','Decimal')
raw=json.loads(canonical)
def compact(x):
 if isinstance(x,dict):
  if x.get('$type')=='Decimal':x['value']='1E+200'
  for value in x.values():compact(value)
 elif isinstance(x,list):
  for value in x:compact(value)
compact(raw);compact_bytes=canonical_json(raw)
emit('build-expanded-decimal','build',[compact_bytes.hex()])
canonical_package=NspBuilder().build([canonical]);m=canonical_package.manifest.to_data();import hashlib
m['skills'][0].update(size_bytes=len(compact_bytes),artifact_sha256='sha256:'+hashlib.sha256(compact_bytes).hexdigest());h['_recompute_package_hash'](m)
emit('decode-expanded-decimal','decode',package(m,compact_bytes).hex())
