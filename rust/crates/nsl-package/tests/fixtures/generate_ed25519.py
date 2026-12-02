"""R10-S02: original fixed Oracle observations; synthetic test seeds only.

Run with Python 3.12 -I -B this_file.py INDEPENDENT_ORACLE_ARCHIVE.
No Rust expectations replace original observations. Approved differences carry
an explicit label beside the original Python result.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from nsl.adapters.ed25519 import Ed25519PackageSigner, Ed25519TrustStore
from nsl.nsp_signatures import (NspSignatureMetadata, signature_message,
    encode_signature_metadata, decode_signature_metadata)
from nsl.ir import canonical_json

PIN = '28a949ec96581cbdc52c8133527b23bb5b72ee0a'
KEY = 'publisher.production-1'
HASH = 'sha256:' + '0' * 64
SEED = bytes(range(1, 33))
SIGNER = Ed25519PackageSigner(KEY, SEED)
PUBLIC = SIGNER.public_key_bytes
MESSAGE = signature_message(HASH, 'Ed25519', KEY)
SIGNATURE = SIGNER.sign(MESSAGE)
COUNT = 0

def emit(name, kind, data, observe, difference=None):
    global COUNT
    try:
        value = ['ok', observe()]
    except Exception as error:
        value = ['error', type(error).__name__]
    row = dict(kind=kind, input=data, oracle=value, approved_difference=difference)
    print(name, canonical_json(row).hex(), sep='\t')
    COUNT += 1

def verification(name, keys, algorithm='Ed25519', key_id=KEY, message=MESSAGE,
                 signature=SIGNATURE, difference=None):
    data = dict(keys={k:v.hex() for k,v in keys.items()}, algorithm=algorithm,
                key_id=key_id, message=message.hex(), signature=signature.hex())
    emit(name, 'verify', data, lambda: Ed25519TrustStore(keys).verify(
        algorithm=algorithm, key_id=key_id, message=message, signature=signature), difference)

print('# Python Oracle ' + PIN)
for i, seed in enumerate([bytes(32), SEED, bytes(range(33,65)), bytes([255])*32, bytes(range(32))]):
    for j, message in enumerate([b'', b'x', b'hello', bytes(range(256)), b'x'*1024, b'x'*4096]):
        def observe(seed=seed, message=message):
            s = Ed25519PackageSigner(KEY, seed)
            return dict(public_key=s.public_key_bytes.hex(), signature=s.sign(message).hex(),
                        algorithm=s.algorithm, key_id=s.key_id)
        emit(f'sign-{i}-{j}', 'sign', dict(seed=seed.hex(), key_id=KEY, message=message.hex()), observe)

for key_id in ['', 'x', 'x'*127, 'x'*128, 'x'*129, '한글', 'has space', 'safe._:/-']:
    emit('signer-id-'+repr(key_id), 'signer_new', dict(key_id=key_id, seed=SEED.hex()),
         lambda key_id=key_id: bool(Ed25519PackageSigner(key_id, SEED)))
for n in [0,1,31,32,33,64]:
    emit(f'signer-length-{n}', 'signer_new', dict(key_id=KEY, seed=(b'x'*n).hex()),
         lambda n=n: bool(Ed25519PackageSigner(KEY, b'x'*n)))
for i, keys in enumerate([{}, {'':PUBLIC}, {'한글':PUBLIC}, {'has space':PUBLIC},
                         {KEY:bytes([255])*32}, {KEY:bytes([1])+bytes(31)}] +
                         [{KEY:b'x'*n} for n in [0,1,31,32,33,64]]):
    emit(f'trust-new-{i}', 'trust_new', {k:v.hex() for k,v in keys.items()},
         lambda keys=keys: bool(Ed25519TrustStore(keys)))

for i, (digest, algorithm, key_id) in enumerate([
    (HASH, 'Ed25519', KEY), ('sha256:'+'f'*64, 'Ed25519', 'safe._:/-'),
    *[(HASH, 'Ed25519', k) for k in ['', 'x', 'x'*127, 'x'*128, 'x'*129, '한글', 'has space']],
    *[(h, 'Ed25519', KEY) for h in ['', 'sha256:', 'sha256:'+'0'*63, 'sha256:'+'0'*65,
                                 'SHA256:'+'0'*64, 'sha256:'+'A'*64, 'sha256:'+'g'*64]],
    (HASH, '', KEY), (HASH, 'RSA', KEY),
]):
    emit(f'message-{i}', 'message', dict(hash=digest, algorithm=algorithm, key_id=key_id),
         lambda digest=digest, algorithm=algorithm, key_id=key_id: signature_message(digest, algorithm, key_id).hex())

for i, (seed, key_id, digest) in enumerate([
    (SEED, KEY, HASH), (bytes(32), 'x', 'sha256:'+'f'*64),
    (bytes([255])*32, 'safe._:/-', HASH), (SEED, 'x'*128, HASH),
    (SEED, 'x'*129, HASH), (SEED, 'has space', HASH), (SEED, KEY, 'bad'),
]):
    def metadata(seed=seed, key_id=key_id, digest=digest):
        m = NspSignatureMetadata.create(digest, Ed25519PackageSigner(key_id, seed))
        return dict(bytes=encode_signature_metadata(m).hex(), signature=m.signature_bytes().hex())
    emit(f'metadata-create-{i}', 'metadata', dict(seed=seed.hex(), key_id=key_id, hash=digest), metadata)

verification('verify-valid', {KEY:PUBLIC})
verification('verify-alias-valid', {KEY:PUBLIC, 'alias':PUBLIC})
verification('verify-empty-store', {})
verification('verify-unknown-key', {'other':PUBLIC})
verification('verify-wrong-key', {KEY:Ed25519PackageSigner(KEY, bytes(32)).public_key_bytes})
verification('verify-wrong-algorithm', {KEY:PUBLIC}, algorithm='RSA')
verification('verify-empty-algorithm', {KEY:PUBLIC}, algorithm='')
verification('verify-key-substitution', {'alias':PUBLIC}, key_id='alias',
             message=signature_message(HASH, 'Ed25519', 'alias'))
verification('verify-message-tamper', {KEY:PUBLIC}, message=MESSAGE+b'changed')
verification('verify-empty-message', {KEY:PUBLIC}, message=b'', signature=SIGNER.sign(b''))
verification('verify-nonpoint-public', {KEY:bytes([255])*32})
for n in [0,1,63,64,65,127]:
    verification(f'verify-signature-length-{n}', {KEY:PUBLIC}, signature=b'x'*n)
for pos in [0,31,32,63]:
    bad=bytearray(SIGNATURE);bad[pos]^=1
    verification(f'verify-bit-{pos}', {KEY:PUBLIC}, signature=bytes(bad))
order = 2**252 + 27742317777372353535851937790883648493
verification('verify-noncanonical-S', {KEY:PUBLIC}, signature=SIGNATURE[:32]+order.to_bytes(32,'little'))
verification('verify-S-plus-order', {KEY:PUBLIC}, signature=SIGNATURE[:32]+(int.from_bytes(SIGNATURE[32:],'little')+order).to_bytes(32,'little'))
verification('verify-nonpoint-R', {KEY:PUBLIC}, signature=bytes([255])*32+SIGNATURE[32:])
identity=bytes([1])+bytes(31)
for i, message in enumerate([b'', MESSAGE, MESSAGE+b'changed']):
    verification(f'approved-weak-identity-{i}', {KEY:identity}, message=message,
                 signature=identity+bytes(32), difference='strict-weak-key')
verification('verify-weak-R-regular-key', {KEY:PUBLIC}, signature=identity+bytes(32))

# Preserve Python's permissive unused base64 pad bits without re-encoding them.
m=NspSignatureMetadata.create(HASH,SIGNER).to_data()
alphabet='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
base=alphabet.index(m['signature'][-1]) & 48
for low_bits in range(16):
    candidate=dict(m,signature=m['signature'][:-1]+alphabet[base+low_bits])
    wire=canonical_json(candidate)
    def decoded(wire=wire):
        result=decode_signature_metadata(wire)
        return dict(bytes=encode_signature_metadata(result).hex(), signature=result.signature_bytes().hex())
    emit(f'metadata-padbits-{low_bits}', 'metadata_decode', wire.hex(), decoded)
print('cases='+str(COUNT),file=sys.stderr)
