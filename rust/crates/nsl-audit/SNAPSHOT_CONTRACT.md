# R11-S02 Snapshot contract

`SnapshotRef`, `SnapshotValue`, `SnapshotStore`, `SnapshotClock` and the explicitly
named `DevelopmentInMemorySnapshotStore` live in Audit. Runtime implements the
small `SnapshotPrincipal` security seam on its existing `ExecutionPrincipal`.
The new dependency is **Runtime → Audit**; Audit has no Runtime dependency and
does not duplicate principal validation. No new external dependency, feature or
production Python change is introduced.

## Reference, values and retention

The inert reference retains the five Oracle fields: snapshot ID, tenant ID,
classification, value hash and optional expiry text. Public replacement of
reference metadata is permitted; every read/delete validates it against the
stored record. The reference is not a bearer capability. None/Null hash material
uses the value itself, while False remains a real alternate hash value. Stored reference hashes
may deliberately cover separately supplied hash material, while the independent
integrity hash always covers the stored value. A matching reference hash cannot
substitute for plaintext integrity.

`SnapshotValue::Nsl` retains typed Core values. `SnapshotValue::Encoded` retains
already encoded host models. Their hash preparation reuses R11-S01, including
the distinction between a top-level Money dataclass and an already encoded Money
tag. Values, supplied hash material and their encodings use explicit inclusive
Core `JsonLimits`. Cloning occurs after bounded hashing; returned values are
detached copies. Both reference and value Debug output omit their data.

Retention must be a positive Core integer. The stored record retains the
requested days and computed expiry; no extra field changes SnapshotRef's wire
identity. Generated IDs use `snapshot-000001` formatting, growing beyond six
digits without truncation. ID allocation is serialized with record insertion.
Concurrent successful preparations receive unique IDs; completion order is not
a business ordering guarantee.

## Principal and tenant validation

Read/delete invoke the current principal on every access before lookup or clock
use. The Runtime adapter calls the existing full `validate(true)`, then requires
exactly `nsl:replay:read` or `nsl:snapshot:delete`. Actor, role/scope shape,
verification, identity, on-behalf-of and credential validation retain the existing
rules. A saved reference or prior successful read cannot replace current scope
validation. Both the record's tenant and reference's tenant must equal the
validated principal tenant, including a forged reference rewritten to an
attacker's own tenant.

`SnapshotPrincipal` is a trusted host port, not an NSL value or a source-supplied
authorization flag. Third-party implementations must validate the complete
current principal and exact operation scope. The store additionally rejects an
empty returned tenant. The built-in Runtime implementation delegates to the
actual principal; metadata-only `AuditPrincipal` does not implement this seam.

`put` is the trusted creator operation, matching the Oracle's tenant argument;
it does not invent a new principal/scope authorization protocol. Purge remains a
host maintenance operation. Source/Compiler cannot acquire Audit dependencies;
Runtime business systems are still accessed only through their existing ports.

## Clock and expiry

All time comes through an injected `SnapshotClock`; the store reads no ambient
wall clock or timezone database. `SnapshotTime` validates timezone awareness at
microsecond precision and preserves UTC or a valid fixed offset, including
seconds/fractional-second offsets. Core's UTC-only security/evidence instant
contract remains unchanged. Civil range is years 1 through 9999. Fixed-offset
retention adds calendar days without rounding. The clock seam may explicitly
supply an expiry calculation for a host's named-zone policy; no named-zone/DST
policy is inferred by this implementation.

Fixed-offset instant comparisons use absolute microseconds, including representable
local civil values whose UTC conversion would cross a civil-range boundary.
The original offset remains in reference expiry text. Reference validation is
text-exact, as in Python: replacing `+09:00` with equivalent UTC or `Z` expiry
text fails metadata binding. The current clock may use a different offset to
represent the same instant; the expiry comparison still agrees.

A read one microsecond before expiry succeeds. At or after expiry it removes
the record and returns typed `Expired`; later lookup returns `NotFound`. Purge
removes only expired records. Authorized delete validates reference metadata and
removes a record even if its expiry has passed, without reading the clock, as in
the Oracle. Clock failure during read/purge preserves records. Read handles a
deletion interleaved during the clock call by returning `NotFound`, without
deadlocking or returning a stale cloned value.

## Approved differences and failure atomicity

Oracle stays **28a949ec96581cbdc52c8133527b23bb5b72ee0a**. The user approved the
two policies after the R11-S02 investigation:

* **`snapshot-clock-awareness`:** Python accepts a malformed tzinfo object whose
  `utcoffset()` is None. Rust requires a real offset. The clock reports codeless
  `SnapshotErrorKind::Clock` at `$.clock.now`; ordinary UTC/fixed-offset inputs
  retain their original behavior and representation.
* **`snapshot-put-atomicity`:** Python consumes an ID before hashing, clock
  validation or expiry arithmetic can fail. Rust validates, hashes, calculates
  expiry and prepares detached stored data before committing the counter and
  record together. Failed put preserves both, including existing records.
  Civil/retention arithmetic overflow returns codeless `ExpiryOverflow` at
  `$.retention_days`; hash/clock/storage failures remain typed and safe. A normal
  retry gets the next unconsumed ID. The original Python ID gaps remain in the
  corpus rather than being overwritten by Rust results.

The guarantee covers returned operation failures, not side effects inside an
injected host clock or process termination. Clock/preparation executes outside
the state lock. The in-memory commit needs no external persistence receipt.
Lock poisoning returns a safe typed state error and does not expose a backend
error chain or plaintext. Counter width failure also preserves state.

## Development-only storage and verification

This implementation stores plaintext in memory for development/tests. It provides
no encryption, durable retention service, secure erasure or production secure
store capability. Its type and docs state that explicitly. A production protected
backend must implement the port under the host's storage/security contract.
Snapshot/replay Runtime orchestration and READ replay remain **R11-S03**; this
Slice does not complete the R11 exit gate.

The fixture contains **156** original Oracle scenarios: **147 ordinary matches**
and **9 approved differences** (one clock-awareness, eight atomicity scenarios).
They cover classification/value matrices, optional alternate hash material,
principal/scope/tenant checks, reference tamper, UTC/fixed/fractional offsets,
equivalent-offset clocks, exact expiry, delete/purge, leap/civil bounds and failed
creation with/without an existing record. Two independent `git archive` exports
produce identical files and SHA-256. The comparison runs in Runtime's integration
tests against the real principal adapter, keeping Audit free of a reverse test
dependency.

Private unit tests inspect counter/record preservation, detached copies,
independent integrity, Unicode and byte/depth/node boundaries, clock and lock
failure, counter carry/width, concurrent preparations and reentrant deletion.
A compile-fail test prevents access to the store's private state. They expose no
production forgery or state-reset helpers.

| Requirement | Status / Slice | Verification ID / evidence |
| --- | --- | --- |
| `NSL-RUST-AUD-005` | IMPLEMENTED / R11-S02 | `R11-S02-PORT`: Audit-owned store/principal/clock traits, Runtime principal adapter and resolved dependency guard. |
| `NSL-RUST-AUD-006` | IMPLEMENTED / R11-S02 | `R11-S02-DEVELOPMENT`: explicit development type, plaintext/durability limitations and no production secure-store claim. |
| `NSL-RUST-AUD-003/004` | PARTIAL (Snapshot integration) / R11-S02 | `R11-S02-ACCESS`: verified principal, exact scopes, tenant/reference/integrity checks and safe errors; production protection remains a host adapter responsibility. |
| `NSL-RUST-QUAL-008/012/013/015` | IMPLEMENTED (Slice) / R11-S02 | `R11-S02-ORACLE/FAULT/BOUNDARY`: original corpus, two approved categories, deterministic clock/fault/concurrency tests and unchanged 55 external package records. |

The current lock adds only the Runtime → Audit internal edge. Its review chains
to R11-S01. R11-S01 crypto/security reports are preserved under
`*-r11-s01.json`; current case outcomes and the R10 fuzz transcript are unchanged.
Only current lock/report input hashes are refreshed. No frozen Python baseline,
fingerprint or v0.1 CONDITIONAL status changes.

From `rust/`, with the pinned Rust environment:

```bash
cargo test --locked -p nsl-audit --lib --test snapshot_time
cargo test --locked -p nsl-runtime --test snapshot_oracle -- --nocapture
cargo test --locked --doc -p nsl-audit -p nsl-package -p nsl-trust
```

## Local verification

Rust **1.99.1 / Edition 2024** passes locked metadata/check, formatting,
all-target/all-feature Clippy (`-D warnings`), **369 workspace tests**,
**4 compile-fail doc tests**, the architecture guard and **16 tool tests**, plus
the frozen workspace build. Python's mandatory quality command ran **exactly
once locally**: **2,391 passed**, statement **99.28%**, branch **98.11%**, with
existing certification/readiness/traceability/architecture/performance gates.

Pinned `nightly-2026-11-15` retains the existing `crates/**/src/`
executable-line aggregation for Rust statement-equivalent **98.85%**
(18,308/18,521), branch **98.07%** (2,593/2,644). No source/branch exclusion or
aggregation changes are used. The 99.00% project statement target retains a
**0.15 percentage-point gap** (`NSL-RUST-QUAL-004` PARTIAL); the branch target is
met. Production builds keep the pinned stable toolchain.

The live 145-case crypto gate ran twice with independent Oracle exports and
identical JSON/SHA-256. Its case outcomes and the R10 4,253-input fuzz transcript
remain unchanged. Both OS CI jobs explicitly run the snapshot comparison against
the real Runtime principal adapter, alongside the previous audit/fuzz/crypto
gates. The separate Python workflow also verifies the Windows wheel.

| Artifact | SHA-256 |
| --- | --- |
| `snapshot-oracle.tsv` | `cf28f4f42ccddc3274aecfda222aaa64d12c1cdf1ba817082c11139741b4d6c7` |
| `generate_snapshot.py` | `2e61e1cecabf93acce4f6e50cd7a1d10a3a18e9f1c525688d8d6537a3ac57adc` |
| `snapshot-manifest.json` | `049fcdc46363d482f18d1d5fe888d0f1ddb3577d8486816d4b0d5afb4052dc09` |
| Cargo.lock | `953719b02d9582292cee7f6b79655c5e9e5e41b969db96bd60e6ee120b0ddfb5` |
| Current crypto report | `b36e9508be149020b454c1a942a204f0586ee2b4d9878b443cd3362ab18a2d0b` |
