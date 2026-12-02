# R10-S02 Ed25519 security review

Reviewed on 2026-12-02 against Contract Closure CC-07 and the fixed Python
Oracle `28a949ec96581cbdc52c8133527b23bb5b72ee0a`.

## Ownership and public contracts

The private `ed25519` module owns the backend. Its public signer/verifier traits
use borrowed bytes and fixed signature arrays; no Dalek type enters Core, IR,
Runtime, WRITE or a wire format. The existing package dependency direction is
unchanged. No existing implementation required a behavior-preserving refactor.
Signing keys and immutable raw-public-key maps are owned by separate adapters.
There is no shared mutable registry, filesystem, network, extraction or RNG call.

`Ed25519PackageSigner` imports exactly a 32-byte raw seed and derives the public
key internally. It never accepts an independently supplied public key for signing
or converts PEM/DER/keypairs. Owned signing state is zeroized on drop upstream;
caller-provided borrowed seed buffers still belong to the caller. Secret state
has no Clone/serialization/private-byte accessor, and Debug omits all fields.
Errors contain only an enum and fixed safe path; neither private input nor backend
error chains are retained. Synthetic deterministic test seeds are not credentials.

## Verification and approved Oracle difference

Every accepted verification uses `VerifyingKey::verify_strict`. Wrong algorithm,
unknown key, wrong signature length, invalid curve encoding, noncanonical scalar,
weak public key/R, wrong key or altered message fails closed. No fallback to
ordinary, legacy, hazmat, batch or prehashed verification exists. The architecture
guard checks the actual resolved all-target/all-feature graph, including feature
unification from other dependency paths, for forbidden legacy/hazmat features.

The adapter constructor intentionally matches Oracle admission: nonempty string
key IDs and exactly 32 raw bytes, even when those bytes do not encode a curve
point. Point validation occurs during verification and returns false on failure.
The metadata boundary separately enforces the Oracle's safe ASCII key-ID rule
and 128-character limit. This preserves the constructor/wire distinction.

The frozen Oracle, with cryptography 46.0.7, accepts the identity public key
`01 || 00*31` and signature `R=identity, S=0`. The same signature verifies after
changing the signed message. This requires that weak key to have been configured
in the trusted registry; it does not bypass a correctly generated trusted key.
Rust strict verification rejects it. The user explicitly approved preserving the
Oracle and documenting this difference on 2026-12-02. Three original observations
(empty, NSP-domain, changed message) are retained without rewriting their Python
results. The Rust test permits only their explicit `strict-weak-key` label and
requires rejection. There is no global exemption from ordinary Oracle equality.

## Signed bytes and package boundary

`signature_message` uses the original `NSP-SIGNATURE-V1\0` domain and canonical
JSON of algorithm, key_id and package_sha256. No Ed25519ph prehash, extra context,
key/signature conversion or new publisher field is introduced. The same seed and
message produce the Oracle's exact public-key/signature bytes. Envelope creation
snapshots algorithm/key ID before invoking the signer and screens signer errors.
JSON byte/depth/node limits remain explicit. Limits on the protected JSON exclude
the fixed 17-byte domain, which is added to the signed bytes.

The small fixed-size base64url codec handles wire encoding only, not cryptographic
arithmetic. All 16 unused-pad-bit variants are compared to Python: decoding ignores
those bits and preserves the original envelope bytes instead of normalizing them.
Signature validity is checked on the decoded 64 bytes as in Python.

Envelope verification returns a boolean and does not mint package trust. The
existing `NspCodec` still checks package/content binding independently. A valid
signature on attacker-chosen metadata alone cannot produce a Verified package,
Verified Skill Artifact, publisher policy or Runtime permission. Those capabilities
and production preflight remain R10-S04/S05; the complete bidirectional crypto
package gate remains R10-S03. R10-S01 content limits and admission policy are intact.

## Supply chain and evidence

The backend is exact `ed25519-dalek 3.0.0`, default features disabled, only zeroize.
Its arithmetic dependency is additionally pinned to `curve25519-dalek 5.1.0`,
patched for [RUSTSEC-2026-0620](https://rustsec.org/advisories/RUSTSEC-2026-0620.html).
Upstream [strict API/source](https://docs.rs/ed25519-dalek/3.0.0/ed25519_dalek/struct.VerifyingKey.html)
and downloaded exact package sources were inspected. The dependency inventory
records licenses/provenance/checksums/features and OSV querybatch results for all
nine new exact versions. Existing 46 external package records remain unchanged.
External arithmetic SIMD/proc-macro/build helpers contain reviewed unsafe code;
workspace-owned source continues to forbid unsafe.

Evidence is in `tests/ed25519_oracle.rs`, `tests/fixtures/ed25519-manifest.json`,
`ed25519-dependency-review.json` and the README's Slice validation record. Coverage
includes byte-length and JSON-budget boundaries, malformed keys/signatures,
identity/key/hash substitution, screened failures and all 512 single-bit signature
mutations. This review covers wrapper integration and upstream API selection;
it is not an independent cryptographic audit of Dalek arithmetic.
