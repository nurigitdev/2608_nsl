# Canonical audit evidence — R11-S01

The [R11-S02 Snapshot contract](SNAPSHOT_CONTRACT.md) adds the store/clock/reference
ports and a clearly named development memory implementation, with a Runtime
adapter for current principal validation. The R11-S01 evidence below records that
Slice's original state; R11-S02 retains the same audit outcomes and both approved
audit rejection policies.

`nsl-audit` provides `AuditEvent`, exact hash material, independent event
verification/decoding, `AuditSink` and `AuditRecorder`. It depends on Core and the
already pinned, default-features-disabled `sha2` 0.11.1. It does not depend on
Runtime. The resolved architecture guard checks Audit back edges and prevents
Source/Compiler from acquiring audit dependencies. Core's existing credential-key
normalization is now public so validation and redaction use the same predicate;
its behavior is unchanged.

## Identity and hash contract

Schema **1.1** and default runtime identity **0.1.0** retain the frozen Python
Oracle's externally visible strings; the Cargo package version is independently
0.2.1. No timestamp, host path, generated UUID or new field enters hash material.
The event contains execution ID, sequence, event type, skill ID/version, semantic
hash, runtime version, tenant/subject/auth-context references, retention days,
classification, encoded payload and previous event hash. `event_hash` is excluded
from its own hash material. Its value is `sha256:` followed by the SHA-256 of
sorted, compact UTF-8 canonical JSON, with no extra domain prefix.

`AuditCorrelation` and `AuditPrincipal` are metadata projections. They do not
authenticate a principal or grant permission. Operation/invocation/approval IDs
carried in payloads retain their existing field names and values; no extra event
schema is invented. `AuditPolicy` projects only trace classification and audit
retention, keeping the crate independent of Runtime's security context.

`value_hash` consumes already encoded `ValueData`. `nsl_value_hash` additionally
models Oracle preprocessing of Core `Value`s: a top-level Money is a dataclass,
so Python first turns it into an `amount`/`currency` mapping, whose amount is then
Decimal-tagged. A Money nested inside a list/record uses its ordinary Money tag.
An already encoded Money-tag object stays that object. Separate golden cases
retain these different canonical bytes and hashes. Decimal, date and datetime
encodings keep the existing Core representations.

As in the Oracle, typed event creation is a hash value-model operation. It
validates positive retention and requires an encoded object payload; it does not
redact that payload or confer a protected-data capability. Callers preparing raw
audit data use `AuditRecorder`. The wire decoder independently requires exactly
the 16 schema fields, supported version, nonempty required text, null/nonempty
optional references, positive integer sequence/retention, registered
classification, object payload and matching hash. Constructor-permitted blank
identities and zero/negative sequence are retained as observations, while
persisted event admission rejects them. Strings such as opaque semantic/previous
hash references are not silently strengthened into Core identity newtypes.

Events own their data and expose shared access only. A compile-fail test prevents
event-hash replacement. Returned data and sink snapshots are independent clones;
changing them cannot alter an earlier event. Hash integrity is not an assertion
that an event came from a trusted producer.

## Recording and data protection

The recorder owns sequence/previous-hash state and borrows an injected synchronous
`AuditSink`. It validates and prepares the entire next event, calls the sink once,
and advances state only after successful return. Sink errors are typed and safe;
no backend message or error chain is retained. Failure/retry and decimal-digit
carry tests retain the prior sequence and hash. A sink that writes before
returning failure must implement its own durability/deduplication contract; this
trait does not turn a return value into durable-write proof.

Principal references are redacted as in Python. Payload strings, arrays and keys
use the existing Oracle `redact_text` rules. Credential-key values are replaced
entirely, including null/empty values. `AuditInput::Object` retains unique input
keys in insertion order, so two different keys that redact to the same key keep
the Oracle's last value. Encoding sorts the resulting safe mapping afterward.
The two input orders are separate golden cases. No key-collision hardening rule
is introduced.

When classification permits a trace, the protected encoded payload is recorded.
Otherwise only protected caller metadata, `redacted: true` and the original
payload's value hash are retained. A supplied snapshot projection overwrites
snapshot-reference/hash/classification fields in Oracle order. This projection
does not create, fetch, authorize or validate snapshot storage: `SnapshotRef` and
the actual `SnapshotStore` remain **R11-S02**. `InMemoryAuditSink` is explicitly a
development/test sink with no persistence, retention-enforcement or production
secure-store claim.

### Approved Oracle differences

The Oracle commit remains **28a949ec96581cbdc52c8133527b23bb5b72ee0a**. The user
approved both rejection policies after the isolated synthetic probes; original
Python observations remain in the fixture beside explicit difference labels.

1. **`audit-metadata-credential`:** Oracle Recorder can emit unmasked credentials
   in execution/event/skill/version/hash/runtime metadata. Rust rejects
   credential-bearing identity/reference metadata before hashing, sink calls or
   recorder state changes. It returns codeless `AuditErrorKind::Credential` with
   a screened path. It does not silently rename correlation identities. Already
   masked principal projections remain admissible. The comparison accounts for
   Oracle masking being non-idempotent around `]`, without accepting partially
   masked credentials or an input equal to the comparison stand-in.
2. **`audit-number-policy`:** Oracle permits native floating values, including
   nonstandard JSON NaN/Infinity and negative zero. Rust raw numeric metadata must
   be a canonical integer. Decimal/Money values use explicit existing tags.
   Fraction/exponent/nonfinite lexemes are rejected recursively with codeless
   `IntegerRequired` and their path, before any hash/sink/state change. This also
   checks high-classification payloads, credential-key values and supplied
   redacted metadata before those values could be omitted or replaced.

No Python implementation, frozen lock, baseline fingerprint or previously
approved exception is changed. The original 216-case corpus has **195 ordinary
matches** and **21 approved strict rejections** (6 metadata + 15 number-policy).
It was generated from two independent `git archive` exports; complete files and
SHA-256 match. `audit-manifest.json` pins the generator, observations, Oracle lock
and the two approved categories. CI reruns the Rust comparison on both OSes;
it does not regenerate or bless fixture changes automatically.

## Bounds and verification scope

Callers explicitly supply inclusive `JsonLimits`: UTF-8 canonical bytes, root-zero
depth and value-node count (keys excluded), reused from Core. Inputs are checked
before recursive conversion/redaction; output is checked again because masking
or event metadata can grow it. Typed value conversion enforces cumulative budgets
while building, including Decimal expansion. Integer rendering retains the
Oracle's 4,300-digit bound. Boundary tests cover zero/one/exact-minus-one/exact/
exact-plus-one budgets, 4,299/4,300/4,301 digits, byte escaping, Unicode, malformed
schema/hash/JSON, nested rejected numbers, poisoned storage and a bounded
512-input deterministic decoder mutation campaign. Tests have no ambient I/O.

R11-S01 provides the event/recorder contract. Full Runtime event emission,
protected snapshot storage and replay integration remain later R11 work. It does
not complete the R11 exit gate or authorize live WRITE during replay.

| Requirement | Status / Slice | Verification ID / evidence |
| --- | --- | --- |
| `NSL-RUST-AUD-001` | PARTIAL / R11-S01 | `R11-S01-IDENTITY`: model/recorder correlation parity; complete Runtime emission integration remains later R11 work. |
| `NSL-RUST-AUD-002/007` | IMPLEMENTED (event contract) / R11-S01 | `R11-S01-HASH`: canonical bytes/hash corpus, independent strict decoder, tamper checks and immutable event fields. |
| `NSL-RUST-AUD-003/004` | IMPLEMENTED (recorder boundary) / R11-S01 | `R11-S01-PROTECTION`: 4×4 classification matrix, recursive redaction, collision ordering and approved rejection-before-effects tests. |
| `NSL-RUST-AUD-005/006` | PLANNED / R11-S02 | Snapshot metadata projection here grants no storage capability. |
| `NSL-RUST-QUAL-008/012/013/015` | IMPLEMENTED (Slice) / R11-S01 | `R11-S01-BOUNDARY/INVENTORY`: boundary/fault/decoder cases; original Oracle/source hashes and unchanged 55 external dependency records. |

`dependency-review.json` records only Audit → Core and existing SHA-256 internal
lock edges. The R10-S06 crypto/security inventories are preserved under
`*-r10-s06.json`. Current crypto report outcomes, fuzz transcript and security
cases are identical; only current Cargo.lock/report-input hashes change. Tests
verify the review chain and retained prior observations.

From `rust/`, using the pinned environment:

```bash
cargo test --locked -p nsl-audit --all-targets
cargo test --locked --doc -p nsl-audit -p nsl-package -p nsl-trust
```

Regenerate observations only for explicit evidence review, using isolated Python
3.12 and an independently extracted immutable Oracle tree; no pytest invocation:

```bash
.venv/bin/python -I -B rust/crates/nsl-audit/tests/fixtures/generate_audit.py ORACLE_ARCHIVE
```

## Local verification

Rust **1.99.1 / Edition 2024** passes locked metadata/check, formatting,
all-target/all-feature Clippy with warnings denied, **358 workspace tests**,
**3 compile-fail doc tests**, the architecture guard, **16 tool tests**, and the
frozen workspace build. The pre-change 347-test regression passed before exposing
the unchanged Core credential-key predicate. Python's mandatory quality command
ran **exactly once locally**: **2,391 passed**, statement **99.28%**, branch
**98.11%**, with existing certification/readiness/traceability/architecture and
performance gates. The v0.1 CONDITIONAL findings are unchanged.

The existing `nightly-2026-11-15` instrumentation and `crates/**/src/`
executable-line aggregation give Rust statement-equivalent **98.86%**
(17,969/18,176) and branch **98.08%** (2,554/2,604). The new audit crate itself
covers 593/600 executable lines. No source/branch exclusions or aggregation
changes are used. The project statement target of 99.00% retains a **0.14
percentage-point gap** (`NSL-RUST-QUAL-004` PARTIAL); the branch target is met.
Production builds keep pinned stable Rust; nightly is used only for coverage.

The live 145-case crypto gate was rerun twice against separate Oracle exports;
both current report files and SHA-256 match, with the original R10 outcomes
unchanged. Linux/Windows CI explicitly runs the 216-case audit comparison, all
three compile-fail contracts, the retained 4,253-input package fuzz gate and the
live crypto suite. The separate Python workflow also checks the Windows wheel.

| Artifact | SHA-256 |
| --- | --- |
| `audit-oracle.tsv` | `4fbea180093ed41b48588b56fc0b8de8ea55676cafa17d5a365bb8bab94ce068` |
| `generate_audit.py` | `ca82d4817de68f9a0e818cc51195431f9681b4bd761178c0ff9d519fc7b83abf` |
| `audit-manifest.json` | `0e47c04004ab0f9098b56a5427d1ef366ae08db9993ceb2fba1e549d12be669a` |
| Cargo.lock | `900ef5a1fb9287df1ae9c61ca4be73e72bb7a10d692de396efd608e460d6f6c3` |
| Current crypto report | `37e675c7df1a4de7e1a93e488f2fbfb6edefe7bf3c85fc91b7bddb263c82ddcd` |
