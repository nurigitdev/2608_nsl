# Controlled WRITE Replay evidence — R11-S04

WRITE replay is a recorded-evidence session with no live provider field or
parameter. `ReplayWriteSession` exposes recorded approval, consumes recorded
request/outcome exchanges and returns recorded verification. It is not a live
`WriteExecutionPort`, does not renew approval, reserve idempotency, issue business
WRITEs, persist new WRITE requests/outcomes or re-run verification. The combined
R11 Audit/Replay exit gate remains R11-S05.

## Models, storage and hashes

Replay reuses Runtime `ApprovalEvidence` and Write's `WriteAttemptRecord`,
`WriteOutcomeRecord`, `VerificationResult` and admitted `WriteCallRequest`.
Their existing validations and canonical hashes are unchanged. Replay adds only
the direct Write dependency and already pinned/default-features-disabled sha2.
All 55 external package records remain unchanged; Audit/Runtime do not depend on
Replay. The new lock review chains to the R11-S03 lock. Historical crypto/security
reports are retained; live report input hashes are updated without changing any
of the 145 crypto case outcomes or the existing fuzz transcript.

`ProtectedWriteReplayStore` is an injected **trusted host protection port**.
Adapters must seal CONFIDENTIAL/RESTRICTED values, verify independent plaintext
integrity, enforce exact references/TTL and authorize current verified principal,
`nsl:replay:read` scope and tenant on every get. Classification labels do not prove
protection. No production encryption/durable adapter is introduced, and no default
implementation accepts the development plaintext store. A compile-fail test
prevents that accidental substitution. The tests use an explicitly synthetic
Vault, as in Oracle, without claiming actual encryption.

Native `WriteReplayValue` models are not a public wire codec. Snapshot hashes
model Python Audit's dataclass `asdict`: datetime fields use DateTime tags. Existing
journal/request/outcome canonical codecs retain their ISO strings. Exact golden
hashes check this distinction, including microseconds and retention expiry text.

Record hash material is sequence, kind, source identity and complete snapshot
reference, prefixed by `NSL-WRITE-REPLAY-RECORD-V1\0`. Manifest material is schema
`1.0`, source identity and ordered records (including record hashes), prefixed by
`NSL-WRITE-REPLAY-BUNDLE-V1\0`. Both use SHA-256 over sorted compact canonical JSON;
each hash excludes itself. Allowed record sequences contain 1, 3 or 4 entries.
Empty/over-limit, duplicate/wrong kinds, gaps, wrong identities, unsupported schema
and wrong record/manifest hashes reject. `ReplayLimits` bounds hash operations.
Private immutable model fields and detached JSON copies prevent unchecked edits.

## Approved binding policy

Oracle **28a949ec96581cbdc52c8133527b23bb5b72ee0a** is unchanged. It accepts
verification from a different invocation/tool/business reference while replaying
VERIFIED, and stores request/outcome invocation/tool mismatches before session
admission later rejects them. The user approved the following differences.

The complete lifecycle is validated **before any snapshot put**, on loading and
before exposing a ready session. Approval must match source identity. Rejection
permits only approval evidence; approval requires request/outcome/idempotency.
The outcome must bind the requested-record hash and all nine shared identities:
tenant, business operation, invocation, node, tool, idempotency key, payload hash,
approval-request ID and write-intent hash. The request-record hash additionally
binds execution, contract, precondition evidence and requested-at metadata.

COMMITTED requires a recorded verification result, including NOT_REQUESTED when
verification was disabled. Verification must have the exact commit identity and
business reference. A missing commit reference cannot bind verification. All four
verification statuses follow this rule. NOT_COMMITTED/UNKNOWN_COMMIT_STATE cannot
carry verification. Mismatches return codeless typed `ReplayError` with precise
paths such as `$.verification_outcome.identity.invocation_id` or
`$.verification_outcome.business_reference`, without backend error chains.
Invalid composition makes zero snapshot puts. Invalid loaded evidence cannot
create a session or execute a recorded WRITE.

The nine original acceptance/persistence observations remain labeled
`approved-binding`: request invocation/tool, commit invocation/tool, verification
invocation/tool/reference, different commit reference and missing commit reference.
Rust rejection paths are separate policy metadata, not patched Oracle outcomes.
The original reproduction used synthetic fixtures and made zero live WRITE calls.

The loader checks current replay-read authority before storage access, then checks
kind/value hash for every retrieved model and validates the whole graph. Session
construction validates again. Recorded approval/proof/expiry and verification are
historical observations; they confer no new WRITE permission. A dependency failure
or bad adapter reply after a put may leave a partial prefix, as in Python. No ready
bundle/session is returned. Storage atomicity/durability remain adapter obligations;
the zero-put guarantee concerns invalid input bindings/preparation, not a backend
that writes before reporting failure.

## Strict execution

`RecordedWriteExchange` validates request/outcome linkage and matches by rebuilding
the complete request record using its recorded requested_at. Replay does not rely
on a payload-only comparison. `RecordedWriteReplayExecutor` holds zero exchanges
for rejection or one for approved evidence. `MockWriteExecutor` uses the same
strict state machine with a maximum of 64 calls. Unique invocation keys retain
Oracle's execution/business/invocation/node tuple.

Mismatch and extra calls permanently fail closed without advancing successful
consumption. Unconsumed calls fail completion. A missing-call assertion alone does
not poison the executor, retaining Oracle semantics. This is intentionally distinct
from READ replay's cursor behavior. Decisions retain the recorded outcome and
RECORDED/MOCK source, automatic retry = false and side effect = false.
Reconciliation is required exactly for UNKNOWN_COMMIT_STATE; no rollback inference
is made. A compile-fail test prevents treating a replay session as a live port.

## Traceability and verification

| Requirement | Status / Slice | Verification ID / evidence |
|---|---|---|
| NSL-RUST-REPLAY-001 / NSL-RUST-SEC-010 | IMPLEMENTED / R11-S04 | `R11-S04-NO-LIVE`: absent live provider seam, tripwire 0, compile-fail live-port conversion |
| NSL-RUST-REPLAY-002 | IMPLEMENTED for WRITE / R11-S04 | `R11-S04-BIND`: compose/load/session validation; 36 ordinary and 9 approved negative cases |
| NSL-RUST-REPLAY-003 / NSL-RUST-HASH-006 | IMPLEMENTED for WRITE / R11-S04 | `R11-S04-HASH`: exact snapshot/reference/record/manifest hashes, 56 state/classification/TTL/microsecond cases |
| NSL-RUST-REPLAY-005 | IMPLEMENTED for WRITE / R11-S04 | `R11-S04-STRICT`: 0/1/63/64/65, duplicate, wrong order, missing/extra and retry-after-failure |
| NSL-RUST-REPLAY-006 | IMPLEMENTED for WRITE / R11-S04 | `R11-S04-EFFECT`: repeated replay, preserved outcomes, live calls 0 and retry/side-effect flags false |
| NSL-RUST-REPLAY-007 | IMPLEMENTED for Slice / R11-S04 | `R11-S04-ORACLE`: stable control/decision/manifest fields; combined reports remain R11-S05 |
| NSL-RUST-AUD-003 / 005 | PARTIAL; WRITE integration / R11-S04 | `R11-S04-PROTECTION`: explicit host port, current principal, integrity and dependency-fault cases |
| NSL-RUST-ERR-001 | IMPLEMENTED for Slice / R11-S04 | `R11-S04-ERROR`: codeless typed errors, screened paths, safe Debug/Display |

Two independent Oracle git exports produce **111 byte-identical observations**:
102 ordinary Oracle cases and 9 approved differences. The manifest fingerprints
the generator, JSONL and immutable Oracle lock; explicit LF rules preserve bytes
on Windows. Historical READ corpus and frozen Python baselines are unchanged.
Linux/Windows CI runs the explicit WRITE Replay gate and compile-fail checks.
See `write-verification.json` for final local quality and coverage measurements.


## Final local results (2026-12-06)

Rust 1.99.1 passed locked metadata, fmt, dependency guard, 17 tool tests, Clippy,
**389 workspace tests** and **6 compile-fail doc tests**. Python quality ran exactly
once: **2,391 passed**, statement **99.28%**, branch **98.11%**. The live crypto
gate retained **145** successful cross-language observations and the prior four
approved differences.

Rust coverage is **98.78% statement proxy** (19,708 / 19,951 executable lines)
and **98.04% branch** (2,700 / 2,754), using pinned nightly-2026-11-15 and the
unchanged `crates/**/src/**` scope, including inline unit tests as before. It is an
LLVM line-based statement proxy, not a native statement counter. The 99% statement
goal remains 0.22 percentage points away; no coverage exclusions were added.

Record/manifest material now uses an internal object-map type instead of generic
JSON extraction. All 389 workspace tests and original Oracle hash outcomes passed
both before and after this behavior-preserving simplification.

LLVM normal summary export succeeds. Its 105 mapping warnings identify only
three external zip/hashbrown functions with no profile record, repeated across
linked binaries; none is a workspace function in the metric scope. The diagnostic
`--dump` mode emitted those names then crashed, as in the preceding Slice. That
diagnostic output was not used to calculate coverage. Exact results and diagnostic
provenance are recorded in `write-verification.json`.
