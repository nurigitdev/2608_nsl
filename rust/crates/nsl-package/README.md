# NSP package content codec — R10-S01

`nsl-package` implements NSP 1.0 content admission, canonical manifest/hash,
deterministic building and container re-encoding. It uses Core's strict bounded
JSON/canonical writer and IR's existing IR 1.0/1.1 codec. It has no dependency on
Compiler, Source, Runtime or WRITE; the architecture guard checks that direction.
All APIs consume/produce bytes and injected limits; none extracts files.

* `NspSkillManifest` retains canonical numbered path, Skill ID/version,
  semantic/artifact SHA-256 and exact integer size. Manifest wire decoding checks
  exact fields, types, constants, nonempty entries, duplicate identities, lowercase
  hashes and canonical JSON. `NspManifest::create` remains a hash value-model
  constructor, not wire admission (matching the Oracle's constructor distinction).
* Package SHA-256 is `NSP-CONTENT-V1\0` plus canonical manifest content excluding
  `package_sha256`. Per-artifact hash covers canonical NSO bytes. ZIP metadata and
  signature metadata do not enter the content hash, as in the fixed Oracle.
* `NspBuilder` admits/canonicalizes NSO, sorts `(skill_id, skill_version)`, rejects
  duplicates/empty input and writes `manifest.json`, numbered skills, then optional
  existing signature metadata. ZIP_STORED, 1980-01-01 timestamp, Unix create-system,
  regular mode 0100644 and ZIP32 headers match Python's deterministic bytes.
  Output field-width overflow returns a package-limit error rather than truncating.
* `NspCodec::decode` admits central entries without deduplicating or filesystem
  normalization, then validates all paths/metadata before reading contents. Paths
  must be relative ASCII POSIX names without empty/dot/dot-dot components, colon,
  backslash or NUL. Directories, nonregular Unix entries, encryption, compression,
  duplicates, CRC errors, malformed/overlapping local data and mismatching local
  names are rejected. ZIP64 local headers and data descriptors are supported.
* Member sets, manifest/content hashes, actual sizes, canonical NSO and Skill
  identities must match. The content-admitted `DecodedNspPackage` is privately
  constructed and has read-only accessors. `NspCodec::encode` preserves manifest
  order and rechecks caller output budgets while writing the deterministic archive.

## Oracle header policy

The baseline remains `28a949ec96581cbdc52c8133527b23bb5b72ee0a`. Central-directory
metadata is authoritative, just as in CPython `zipfile`. A local header may differ
in compression method, encryption flag, CRC or sizes without changing admission
when the central metadata and actual stored content pass the Oracle's checks.
The four originally probed discrepancies are accepted and retained in the normal
corpus. There is **no new compatibility exception or header-hardening policy**.
Local filename agreement and physical-data boundaries are still checked. The
last-EOCD handling also matches Python's rejection of a truncated trailing EOCD
candidate, rather than the ZIP backend's recovery to an earlier candidate.

## Bounds and trust boundary

Callers supply positive inclusive `NspLimits` for package bytes, member count,
per-member bytes and total uncompressed bytes. `NspCodecLimits` also requires
explicit manifest/signature `JsonLimits` and `NsoLimits`; root depth/node units
are those of the existing Core/IR codecs. Archive failures retain Oracle
`NSP_*` categories. Additional caller JSON/NSO budget exhaustion is a codeless
typed resource error. Error paths are screened; payloads/backend error chains
are not exposed by `NspError`.

`zip =9.9.0` with default features disabled supplies the ZIP64-aware iterable
central parser behind a private module. The exact pin is required by its
`unstable::read::ZipIterable` API. It preserves duplicate entries and avoids an
unbounded archive-wide index before count admission. Entry allocation is bounded
by the physical archive and caller member count. CRC32 is pinned separately.
The wrapper uses central metadata and checked slices over the input buffer,
not library extraction/decryption/decompression. Output archive size is checked
before buffer allocation; canonical NSO and manifest growth are bounded too.

`NspSignatureMetadata` validates and carries canonical Ed25519 *wire metadata*,
including key-id/base64url shape and package-hash binding. Carrying it never signs,
authenticates or mints `VerifiedNspPackage`, `VerifiedSkillArtifact` or Runtime
permission. R10-S02 adds explicit Ed25519 signing/verification below, R10-S03
certifies the cross-language crypto gate, and R10-S04 adds a separate verifier and
the [`nsl-trust`](../nsl-trust/README.md) artifact factory. Content decoding alone
continues to grant no signed trust.
The R10-S01 corpus's recording verifier is a synthetic test adapter.

## Verification / Rust traceability

| Requirement / verification | Evidence |
| --- | --- |
| `NSL-RUST-PKG-001/004`, `R10-S01-ORACLE` | 160 original fixed-archive cases: 31 accepted, 129 rejected. Exact deterministic builder bytes, manifests, package hashes, admitted artifacts and failure categories. IR 1.0/1.1, mixed/reversed input, noncanonical NSO normalization, signed metadata, paths/types/CRC/tamper/limits and permissive local-header cases are covered. |
| `NSL-RUST-PKG-002`, `R10-S01-BYTES` | Native unsigned and metadata-carrying builder/re-encoder bytes equal the original Python artifacts; those same original bytes pass the Python development content verifier. This does not certify cryptographic verification, which remains later slices. |
| `NSL-RUST-PKG-003`, `R10-S01-BOUNDS` | Four archive budgets at zero/one/threshold−1/threshold/threshold+1; explicit JSON/NSO byte/node/depth boundaries; malformed manifests/signatures, missing/unexpected members, identities, content, CRC and path/member-type rejection. |
| `NSL-RUST-PKG-006`, `R10-S01-ROBUSTNESS` | 512 seeded bit-mutation/truncation inputs, bounded parser limits, no panic or extraction. This is a bounded robustness campaign, not exhaustive fuzz certification. |
| `NSL-RUST-DIFF-010`, `R10-S01-INVENTORY` | Original observations remain intact. Two independent fixed-commit archives produce identical TSV bytes and SHA-256. Inventory binds corpus, generator and immutable Oracle-lock bytes; explicit LF checkout attributes protect Windows equality. |
| `NSL-RUST-QUAL-013`, `R10-S01-SUPPLY-CHAIN` | Exact lock/checksums, provenance/license/features/OSV snapshot in `dependency-review.json`; lock and disabled ZIP features are tested. |

Frozen Python statuses/fingerprints and Oracle/wheel identity are unchanged.
Run the Slice checks from `rust/`:

```bash
cargo test --locked -p nsl-package
```

With Python 3.12 and an independent `git archive` of the pin, regenerate the
original observations (this invokes no pytest command):

```bash
.venv/bin/python -I -B rust/crates/nsl-package/tests/fixtures/generate_package.py "$oracle_dir"
```

## Local quality evidence

Pinned **Rust 1.99.1 / Edition 2024** passes locked metadata/check, fmt,
all-target/all-feature Clippy with warnings denied, **319 Rust tests**, the
architecture guard and **9 guard tests**, and frozen workspace build. The Python
quality command ran **exactly once locally for R10-S01**: **2,391 passed**,
statement **99.28%**, branch **98.11%**, with existing traceability/readiness,
architecture, performance and certification checks. Existing v0.1 CONDITIONAL
findings are unchanged.

Pinned `nightly-2026-11-15` LLVM instrumentation retains the existing workspace
`crates/**/src/` executable-line aggregation for the Rust statement figure:
**98.90%** (16,484/16,668), branch **98.06%** (2,320/2,366). No source/branch
exclusions or embedded-source-test aggregation changes were made. The values
include all newly implemented package code and are independent of Python coverage.

Fixture timestamps are fixed, including malformed-container inputs. Independent
Oracle exports were generated across different ZIP/DOS clock ticks; exact TSV
bytes and SHA-256 match. LF attributes bind the corpus and generator across OSes.

| Artifact | SHA-256 |
| --- | --- |
| `package-oracle.tsv` | `eac18420d1a4a3227b6e7feb0af717a8d8c3176e544bb6312d60069ab27b19e4` |
| `generate_package.py` | `db25b36c723e447b3a91dd2dbf2311029de533402792335190dfa8383d117fb5` |
| Cargo.lock | `82f765bdeaa6d22ee6f15c6c3d27dc1c91bb819f9b4a9112bd6c8626d7574186` |


## R10-S02 — strict Ed25519 backend

The private backend adapter exports `Ed25519PackageSigner`, `Ed25519TrustStore`,
`NspSigner` and `NspSignatureVerifier` using raw byte contracts. Constructors match
Oracle nonempty key IDs and exact 32-byte seed/public-key lengths. Public-key
curve admission is deferred to verification so malformed 32-byte keys retain
Oracle constructor behavior. Every actual check calls `verify_strict`, with no
ordinary/legacy/hazmat fallback. Backend types and secret bytes never enter public
wire data, Debug output, errors or Runtime. Owned signing state is zeroized on drop.

`signature_message` produces the exact original `NSP-SIGNATURE-V1\0` domain and
canonical algorithm/key_id/package_sha256 JSON. Callers provide `JsonLimits` for
the JSON portion; the fixed 17-byte domain is additional. Metadata `create`,
`signature_bytes`, `algorithm`, `key_id` and explicit `verify` connect signing and
verification to the existing wire envelope. Decoding does not normalize the
Oracle's accepted unused base64url pad bits or assert trust. The boolean verifier
result does not create a Verified package/Skill Artifact or execution authority.
Use R10-S01's builder/content codec to establish content binding separately.

### Approved Oracle difference

The fixed Oracle accepts an identity public key with `R=identity, S=0`, including
a changed message, if that weak key has been registered as trusted. On
**2026-12-02**, the user approved retaining the Oracle and documenting strict Rust
rejection. Three original true observations stay intact in `ed25519-oracle.tsv`;
only their explicit `strict-weak-key` label expects false in Rust. All other
**122 cases** require ordinary Oracle equality. Metadata admission, constructor
rules and signed bytes are otherwise unchanged. The [security review](ED25519_SECURITY_REVIEW.md)
records the boundary, threat model, permitted difference and supply-chain review.

### R10-S02 traceability

Statuses below describe this Slice's scope; frozen Python SRS rows/fingerprints
and Oracle lock/wheel identity are unchanged.

| Requirement | Status / Slice | Verification ID and evidence |
| --- | --- | --- |
| `NSL-RUST-CRYPTO-001` | PARTIAL / R10-S02 | `R10-S02-ORACLE`: strict backend, 125 original cases, three approved weak-key differences. Complete cross-language package gate remains R10-S03. |
| `NSL-RUST-CRYPTO-002/003` | PARTIAL / R10-S02 | `R10-S02-BYTES`: original public keys, deterministic signatures and protected messages match byte for byte. Dedicated bidirectional package gate remains R10-S03. |
| `NSL-RUST-CRYPTO-004` | IMPLEMENTED (backend) / R10-S02 | `R10-S02-NEGATIVE`: wrong/unknown keys, algorithm mismatch, tamper, scalar/point/length errors, weak keys/R and 512 single-bit signature mutations rejected. |
| `NSL-RUST-CRYPTO-005` | PARTIAL / R10-S02 | `R10-S02-BINDING`: algorithm/key ID/package hash message binding and substitution tests; full publisher/artifact trust remains R10-S04/S05. |
| `NSL-RUST-QUAL-008/013` | IMPLEMENTED (Slice) / R10-S02 | `R10-S02-SECURITY`: security review, exact dependency/OSV inventory, actual unified-feature guard and no secret diagnostics. |
| `NSL-RUST-QUAL-011` | PLANNED / R10-S03 | Dedicated cross-language crypto exit gate; not claimed complete by this backend Slice. |

### R10-S02 local verification

Rust **1.99.1 / Edition 2024** passes locked workspace metadata/check,
all-target/all-feature Clippy (`-D warnings`), fmt, **327 tests**, architecture
checks plus **10 guard tests**, and the frozen build. All **19 package tests**
pass, including the original R10-S01 archive corpus. The Python quality command
ran **exactly once locally for R10-S02**: **2,391 passed**, statement **99.28%**,
branch **98.11%**, with existing traceability/readiness, architecture, performance
and certification checks. Existing v0.1 CONDITIONAL findings are unchanged.

Pinned `nightly-2026-11-15` coverage retains the existing `crates/**/src/`
executable-line aggregation for the Rust statement figure: **98.90%**
(16,663/16,849), branch **98.00%** (2,354/2,402). The raw-key adapter itself is
67/67 executable lines and 10/10 branches. No source/branch exclusions or
embedded-test aggregation changes were introduced.

Two independent fixed-commit archives regenerate identical corpus bytes and
SHA-256. LF attributes preserve the corpus, generator and lockfile on Windows.

| Artifact | SHA-256 |
| --- | --- |
| `ed25519-oracle.tsv` | `bc9f0a51a5d395d342e08704a2d6bee86b8caab6e5dc001ba3633af8d90699ba` |
| `generate_ed25519.py` | `1b55fb28803ff4ad19dfd627f32f6f4e5569725540fe8c77e263a4937e2ce2da` |
| Cargo.lock | `b02eb4944347b31abd49bf3c8d68fd16932186c2c5e5ae5bb9eaab7fee02b462` |

Regeneration requires Python 3.12 and a separate original Oracle archive:

```bash
.venv/bin/python -I -B rust/crates/nsl-package/tests/fixtures/generate_ed25519.py "$oracle_dir"
```

At the close of R10-S02, the complete cross-language crypto gate and trust/preflight
capabilities remained subsequent slices. No Python production code or trust policy
was changed in R10-S02.


## R10-S03 — live cross-language crypto gate

`rust/tools/check_crypto.py` builds the test-only `crypto_interop` example, exports
an independent `git archive` of the immutable Oracle commit/tree, and imports NSL
only from that temporary archive under isolated Python 3.12. It asserts the
Oracle lock's cryptography **46.0.7**, cffi **2.1.1** and pycparser **3.12** versions.
The process calls the real frozen `Ed25519TrustStore` / production-policy
`NspVerifier` and the real Rust backend/content codec; neither direction is a
recording verifier or a comparison of precomputed expected values alone.

* Thirty synthetic seed/message combinations exercise empty, single-byte,
  binary, 1 KiB and 4 KiB messages. Rust signs and Python verifies the actual
  returned signature; Python signs and Rust verifies its actual signature.
* Nine actual signed NSPs cover IR 1.0, IR 1.1 and mixed packages across three
  seed/key-ID profiles, including the 128-character key-ID boundary. Public keys,
  signatures, protected messages, metadata, manifest and entire deterministic
  package bytes match. Python's production-policy verifier accepts the actual
  Rust packages, and Rust independently decodes and authenticates Python packages.
* Twenty-four negatives start from actual Rust outputs: wrong/unknown key,
  algorithm substitution, message/signature/artifact tamper, key-ID/hash
  substitution, missing metadata and raw/envelope signature lengths 0/1/63/65.
  Both implementations reject; package failure categories also match.
* Four cases preserve the already approved `strict-weak-key` difference: the
  three original raw observations plus the same identity-key forgery carried
  inside an IR 1.1 package. Python accepts, Rust rejects. No new difference is
  authorized. The exact four names and acceptance/rejection shapes are enforced;
  three gate-tool tests reject unknown exception names, changed outcomes and
  wire-type confusion.

The **145 records** comprise **39 byte identities**, **39 Rust→Python positive
checks**, **39 Python→Rust positive checks**, **24 matching negatives** and
**4 approved strict rejections**. The golden JSON retains separate result digests
for both sides and binds the gate/driver sources, original R10-S01/S02 corpus,
Oracle lock and Cargo.lock. Ordinary Cargo tests validate this inventory; the
standalone live command actually reruns both implementations and requires an
identical report. Two separate Oracle exports/runs produced identical bytes and
SHA-256, with no wall-clock, host path or binary identity embedded in the report.

Both Linux and Windows Rust CI now check out the exact Oracle separately, install
its three pinned crypto dependencies and run the live gate after workspace tests.
A failure fails the job. `--write-report` is an explicit local evidence-generation
option; CI always compares against committed evidence and cannot silently bless
new observations. The checked-out Oracle is archived again before import, so
Windows working-tree newline conversion cannot change baseline source bytes.

No product source, public API, Rust dependency, feature, Cargo.lock, Python
implementation, Oracle identity or Runtime trust capability changes in R10-S03.
The native executable is a test-only example, not a supported production CLI.
Verified package/artifact capabilities and preflight remain R10-S04/S05.

### R10-S03 traceability

| Requirement | Status / Slice | Verification ID and evidence |
| --- | --- | --- |
| `NSL-RUST-CRYPTO-001/002/003` | IMPLEMENTED / R10-S03 | `R10-S03-LIVE`: real bidirectional signatures and IR 1.0/1.1/mixed packages; approved strict difference retained. |
| `NSL-RUST-CRYPTO-004` | IMPLEMENTED / R10-S03 | `R10-S03-NEGATIVE`: 24 matching raw/package rejections and exact package error categories. |
| `NSL-RUST-CRYPTO-005` | PARTIAL / R10-S03 | `R10-S03-BYTES`: exact signed bytes, key IDs and package/artifact identities; publisher policy/evidence remains R10-S04/S05. |
| `NSL-RUST-PKG-002`, `NSL-RUST-QUAL-011` | IMPLEMENTED / R10-S03 | `R10-S03-PACKAGE`: actual Rust NSPs accepted by frozen Python production verifier, executed by both OS CI jobs. |
| `NSL-RUST-QUAL-008/012` | IMPLEMENTED (Slice) / R10-S03 | `R10-S03-INVENTORY`: source/hash inventory, strict exception guard and unchanged baseline/dependency identity. |

Frozen Python SRS statuses/fingerprints and its v0.1 CONDITIONAL findings remain
unchanged. The R10-S02 traceability above describes that earlier Slice's evidence;
this table records the newly completed crypto gate.

### R10-S03 local verification

Rust **1.99.1 / Edition 2024** passes locked metadata/check, fmt,
all-target/all-feature Clippy (`-D warnings`), **328 tests**, the architecture
check, **13 tool tests** (10 architecture/feature + 3 crypto-gate), and the frozen
workspace build. The mandatory Python quality command ran **exactly once locally**:
**2,391 passed**, statement **99.28%**, branch **98.11%**, with all existing
traceability/readiness, architecture, performance and certification gates.

Pinned `nightly-2026-11-15` retains the existing workspace `crates/**/src/`
executable-line aggregation for the Rust statement figure: **98.90%**
(16,663/16,849), branch **98.00%** (2,354/2,402). No source/branch exclusions or
aggregation changes were introduced; test-only examples/tools follow the existing
production-source scope. Native production code and these totals are unchanged.

`crypto-cross-language.json` SHA-256:

```text
8a1fe1f240e7d835f641dc1241278e9b81d623b5e4701829f97003830845f8a4
```

Run the live gate from the repository root with the pinned Rust environment and
Python 3.12 development dependencies installed:

```bash
.venv/bin/python -I -B rust/tools/check_crypto.py --output test/r10-s03-crypto-report.json
```

A separate Oracle git checkout can be supplied with `--oracle-repository PATH`;
its fixed commit/tree must still match the lock. LF attributes preserve all
fingerprinted current sources and fixtures across Linux and Windows.

## R10-S06 — Package security / bounded fuzz / R10 exit

The [package security gate](PACKAGE_SECURITY_GATE.md) documents the dedicated
test-only targets, resource bounds, authority checks and replay commands.
Production source, public APIs and all 55 external dependency records/features
are unchanged. `tests/fixtures/security-gate.json` binds exact target bytes,
Oracle/Cargo locks, the four original corpora and current live crypto report.

* **36** selected Oracle security cases retain their error categories and reach
  no crypto callback. Real signature/unknown-key/wrong-key/unsigned-production
  checks use actual Ed25519, including repaired-CRC artifact tamper.
* **4,253** deterministic inputs exercise archive, manifest, signature metadata
  and production authentication targets. Fixed caps and four seeds cover random
  blobs, truncation, hostile metadata, boundary budgets and CRC-repaired payload
  mutations. Two runs reproduce identical counts and transcript SHA-256, without
  panic or a new behavioral difference. An explicit CI step checks the same
  digest on Linux and Windows.
* Two independent immutable Oracle exports reproduce all **474** original
  package/crypto/Trust/Preflight records byte for byte. The live **145**-record
  bidirectional crypto suite also runs twice with identical JSON/SHA-256.
  Only the previously approved weak-key and expiry-overflow mappings remain.
  No local-header consistency policy or base64url pad-bit normalization is added.

| Requirement | Status / Slice | Verification ID / evidence |
| --- | --- | --- |
| `NSL-RUST-PKG-003/006` | IMPLEMENTED / R10-S06 | `R10-S06-SECURITY/FUZZ`: path/member/size/manifest/artifact/signature negatives and bounded replayable package targets. |
| `NSL-RUST-PKG-001/002/004/005` | IMPLEMENTED (gate) / R10-S06 | `R10-S06-EXIT`: original content/hash corpora, immutable verified-member tests and actual cross-language package admission. |
| `NSL-RUST-CRYPTO-001/002/003/004/005/006/007` | IMPLEMENTED (gate) / R10-S06 | `R10-S06-CRYPTO`: original 125 cases, live 145 records, opaque raw-key boundary and strict-verification architecture guard. |
| `NSL-RUST-QUAL-008/009/010/011/012/015` | IMPLEMENTED (package/R10 scope) / R10-S06 | `R10-S06-INVENTORY/CI`: source/hash inventory, bounded panic/invariant tests, two independent Oracle replays and live crypto in both OS jobs. |
| `NSL-RUST-QUAL-004` | PARTIAL / R10-S06 | Existing statement-equivalent total **98.86%** remains below the project **99.00%** target; exclusions and production invariants are unchanged. |
| `NSL-RUST-QUAL-005/006` | IMPLEMENTED (Slice) / R10-S06 | Branch **98.19%**, pinned instrumentation only; production stable stays Rust 1.99.1. |
| `NSL-RUST-QUAL-016` | PARTIAL / R10-S06 | Bounded panic/invariant checks run here; no sanitizer or exhaustive memory certification is claimed. |

Local Rust **1.99.1 / Edition 2024** passes locked metadata/check, fmt,
all-target/all-feature Clippy (`-D warnings`), **347 tests**, **2 compile-fail doc
tests**, the architecture guard, **14 tool tests** and the frozen workspace
build. Python's mandatory regression command ran **exactly once locally**:
**2,391 passed**, statement **99.28%**, branch **98.11%**, and all existing
certification/readiness/traceability/architecture/performance gates pass.

Pinned `nightly-2026-11-15` retains the existing workspace `crates/**/src/`
executable-line aggregation for the Rust statement figure: **98.86%**
(17,376/17,576); branch **98.19%** (2,447/2,492), up from 98.07% in R10-S05.
No source/branch exclusion or aggregation change is used. The remaining 0.14
percentage-point statement target gap is reported separately from the passing
R10 Trust/Crypto exit gate. The frozen Python baseline and v0.1 CONDITIONAL
findings are unchanged. This completes only R10-S06; R11 is outside this change.
