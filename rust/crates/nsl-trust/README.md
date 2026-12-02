# Package trust and verified artifacts — R10-S04

`nsl-trust` depends only on Core, IR and Package. Package never depends on Trust;
neither layer reaches Runtime, Compiler, Source or WRITE. Runtime preflight and
current tenant/environment/publisher/key/profile authorization remain R10-S05.

## Verification and construction boundaries

`nsl-package::NspVerifier` uses the existing bounded content decoder and injected
signature verifier to construct `VerifiedNspPackage` / `VerifiedNspSkill`. Policy
matches the Oracle: production cannot allow unsigned packages; development must
explicitly opt in. Unsigned development packages are content-verified, but cannot
issue signed trust evidence. Signed packages always require a verifier, including
in development. Content, canonical NSO, artifact/semantic/package hashes and
signature binding are admitted before the private verified values are constructed.

The decoder's internal policy hook preserves Oracle error ordering: signature
required is checked after manifest/signature metadata admission and before member
content; actual signature verification is after content. Invalid content never
calls the signature port. A false signature result returns `NSP_INVALID_SIGNATURE`
and mints no package. The injected verifier is a trusted host port, as in Python;
the Ed25519 adapter still uses strict verification without a legacy fallback.

Verified package/member fields have read-only accessors and no public constructors
or mutation APIs. `trusted_artifacts` consumes only a borrowed verified package,
copies its already admitted canonical members and shares one immutable evidence
allocation. There is no API to attach arbitrary evidence to another skill.
Two compile-fail doc tests enforce package signature/artifact trust privacy.
Cloning an artifact or a returned SkillObject cannot change the original binding.

`PackageTrustEvidence` is a validated value model, not a cryptographic capability.
Its public constructor preserves the Oracle's fields, VERIFIED/UNVERIFIED/REVOKED
states, exact `nsp:sha256:…` package ID, required untrimmed text and credential
screening. `UtcInstant` supplies timezone-aware UTC at microsecond precision.
An evidence value alone cannot create a signed `VerifiedSkillArtifact`.
`trust_evidence` / `trusted_artifacts` derive package hash and signing key from the
verified package. Publisher ID, policy ID and verification time remain explicit
trusted-host claims; their current authorization/age is checked in R10-S05.

`VerifiedSkillArtifact::untrusted` preserves standalone/legacy use with trust=None:
it checks caller-supplied canonical NSO byte/depth/node limits and the exact
artifact hash. It supplies no signed origin or Runtime permission. Signed
artifacts additionally inherit the package decoder's semantic integrity checks.
No trust fields or signatures are added to Runtime IR/NSO.

Errors retain only fixed paths and typed categories, with no credential input or
backend chain. Required text uses Python whitespace semantics, including U+001C–1F;
original surrounding whitespace and Unicode are preserved when accepted. Existing
Core credential screening is reused for all evidence identifiers. Debug output of
verified packages/artifacts omits their content and host claims.

## Oracle and regression evidence

`tests/fixtures/trust-oracle.tsv` contains **106 original observations** from
`28a949ec96581cbdc52c8133527b23bb5b72ee0a`. All agree with Rust: IR 1.0/1.1/mixed
packages, signed/unsigned policy matrices, verifier absence/wrong/unknown keys,
tamper/error precedence, unsigned issuance refusal, evidence fields/statuses,
credential/blank-text rejection, UTC year/microsecond boundaries, canonical
untrusted artifacts and altered hashes/semantic fields. The class API itself is
not a language-neutral wire contract: Rust's private factories enforce provenance
without copying Python dataclass replacement/construction APIs.

Two independent git archives produce identical corpus bytes and SHA-256. The
original observations are preserved; there is no new Oracle difference. The
previously approved strict weak-key difference remains in R10-S02/S03 tests.

R10-S03's original live report is preserved byte for byte as
`nsl-package/tests/fixtures/crypto-cross-language-r10-s03.json`. Its current report
changes **only the Cargo.lock input digest** for this Slice's three internal crate
edges. All 145 case records/outcome digests are identical; a test compares them.
The actual live bidirectional gate continues to run on both OSes in CI. Original
Python statuses, SRS fingerprints, Oracle lock and wheel identity are unchanged.

| Requirement | Status / Slice | Verification ID / evidence |
| --- | --- | --- |
| `NSL-RUST-PKG-005` | IMPLEMENTED / R10-S04 | `R10-S04-BINDING`: exact canonical bytes/artifact and semantic hashes survive verified extraction; multiple members share the correct package evidence. |
| `NSL-RUST-TRUST-001/002/003` | PARTIAL / R10-S04 | `R10-S04-CAPABILITY`: private factory and immutable package/artifact binding; Runtime enforcement remains R10-S05. |
| `NSL-RUST-TRUST-008` | IMPLEMENTED (models) / R10-S04 | `R10-S04-CREDENTIAL`: Core screening and safe errors; credential-free trust fields. |
| `NSL-RUST-CRYPTO-005` | PARTIAL / R10-S04 | `R10-S04-EVIDENCE`: package/key/artifact identity and exact evidence projection; current publisher/profile policy remains R10-S05. |
| `NSL-RUST-QUAL-008/012/013` | IMPLEMENTED (Slice) / R10-S04 | `R10-S04-ORACLE/INVENTORY`: 106 original cases, prior live corpus continuity, exact dependency and architecture evidence. |

Local checks pass on Rust **1.99.1 / Edition 2024**: locked metadata/check,
fmt, all-target/all-feature Clippy with warnings denied, **335 Rust tests**,
**2 compile-fail doc tests**, architecture guard plus **14 tool tests**, and the
frozen workspace build. The behavior-preserving codec extraction was checked
before/after against all **328 pre-existing Rust tests**.

The mandatory Python quality command ran **exactly once locally for R10-S04**:
**2,391 passed**, statement **99.28%**, branch **98.11%**. Existing certification,
traceability/readiness, architecture and performance checks pass; the prior v0.1
CONDITIONAL findings remain unchanged.

Pinned `nightly-2026-11-15` retains the existing workspace `crates/**/src/`
executable-line aggregation for the Rust statement figure: **98.92%**
(16,981/17,167), branch **98.02%** (2,376/2,424). No source/branch exclusions or
aggregation changes were introduced. Both new production modules are included.

| Artifact | SHA-256 |
| --- | --- |
| `trust-oracle.tsv` | `f94287a9856e95edc1bed4371bef6aeebda4c45bd24a46961589db173859325c` |
| `generate_trust.py` | `9738c0d72fc3f9edb5e98038b29019cbfd80ce593ee6deff84e44ffd97655b72` |
| Cargo.lock | `d7eb94143bbf23619872277b7a8d5907ada4afb72adc5c51802e7dbd80be44de` |
| Current 145-case crypto report | `1db27c73f449fcb9ff9d5d19fd168d4add183f3026db92fc1d6187316c607d9d` |

Regenerate original observations with Python 3.12 and an independent original
Oracle archive (no pytest invocation):

```bash
.venv/bin/python -I -B rust/crates/nsl-trust/tests/fixtures/generate_trust.py "$oracle_dir"
```

`dependency-review.json` binds this Slice's lock and preceding review. All 55
external package records/features remain unchanged; no new crypto implementation
or dependency version was introduced.
