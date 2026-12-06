# READ Replay — R11-S03

Current behavior and R11 exit evidence are in [R11-S05 Audit/Replay gate](R11_GATE.md).
In particular, its approved first-error policy supersedes the historical
R11-S03 cursor-only completion behavior described below.

The [R11-S04 Controlled WRITE Replay](WRITE_REPLAY.md) adds protected recorded
evidence and strict no-live-WRITE sessions. The material below preserves the
R11-S03 evidence and measurements.

`nsl-replay` implements `RecordedToolCall`, `ReplayBundle`, recording/replay
executors, Runtime orchestration and structured comparison reports. Replay
composes Core, IR, Contract, Runtime and Audit. Runtime/Audit cannot depend on
Replay; Replay cannot reach Source/Compiler. No business transport, filesystem,
network access, retry or background task is owned here.

## Approved recording rejection order

The immutable Oracle remains `28a949ec96581cbdc52c8133527b23bb5b72ee0a`.
Its recorder persists provider responses before Runtime validates them. A
synthetic CONFIDENTIAL-contract/PUBLIC-response reproduction retained a plaintext
result snapshot even after Runtime rejected OUTPUT_CONTRACT_VIOLATION. The user
explicitly approved the following Rust difference:

1. Resolve the actual registered READ contract and validate the request before
   delegate invocation. Unknown/version-mismatched/non-READ contracts, bad hashes
   and invalid arguments cannot invoke the provider.
2. Pass the explicit cancellation signal through and await delegate completion,
   retaining existing timeout and cleanup behavior.
3. Reuse `ToolContractValidator` to check response invocation/tool/version identity,
   metadata, exact contract classification, recursive value type and result hash.
4. Only then store the result and append a call. Invalid responses cause one
   provider call, **zero result-store puts and zero recorded calls**, with existing
   Runtime error mapping. Input/context/argument snapshots owned elsewhere are
   independent of this guarantee.

Eight original Oracle observations remain in `approved-record-rejection` cases:
invocation/tool/version mismatch, classification/type mismatch, invalid value,
bad result hash and malformed snapshot metadata. Expectations are not rewritten
to Rust behavior. Tests separately assert each Rust error and the zero-write
invariant, including an actual Runtime classification-downgrade execution.
A failed store call does not append a call. A store that writes then returns an
error must define its own durability contract; recording does not make it atomic.
Current Python and production encrypted storage are outside this Slice.

## Determinism and authority

Argument hashes contain values, independent of insertion order/provenance.
Result reference hashes use exactly tool ID/version, value, presence,
completeness and result hash. Invocation IDs do not enter that hash material.
Golden cases cover primitives, domain, enum, list, record, Decimal, Money and
temporal values across all classifications and completeness states.

Snapshot payloads are native host values, not a new public wire codec. Envelopes
use typed `SnapshotValue::Nsl` records, preserving Money/Decimal/temporal values
without interpreting user tag-shaped dictionaries. Host type metadata explicitly
retains empty record/enum lists; canonical type encoding and strict NSO decoding
are unchanged. Original semantic results use `SnapshotValue::Encoded`.
`ReplayLimits` requires explicit JSON byte/depth/node and decimal expansion limits.
Malformed or over-budget payloads fail before recursive replay decoding.

Bundle creation checks execution/semantic identity, the actual store instance and
policy equality. Only declared inputs and declared context paths are captured,
using the highest declared classification as in Python. Snapshot references are
metadata, not authority. Every read uses the current verified principal,
`nsl:replay:read` and actual tenant through the existing Snapshot principal adapter.
Runtime rechecks current execution/tool authorization, actual contracts, limits
and results. Returned values are detached from stored data.

Replay accepts no live provider. It checks call order, tool ID/version and argument
hash, restores the envelope and rebinds invocation ID/snapshot reference.
Extra/mismatched calls, inaccessible/expired/malformed snapshots and unconsumed
calls fail. The Oracle cursor advances before checking invocation/snapshot access;
failed/extra attempts are counted. R11-S03 originally retained exhaustion-only
`assert_consumed`; **R11-S05 supersedes that behavior**. The first protocol error
now blocks later calls and completion and propagates from Runtime orchestration
before semantic comparison. See [the approved policy](R11_GATE.md).

Comparison preserves sorted keys, list order, escaped JSON-pointer paths and
`{"$missing":true}` for missing values. Absence always produces a difference,
even when the present value equals the sentinel. Python bool/int equality is
retained (`true` equals `1`); no machine float is introduced. Runtime's semantic
view excludes execution IDs and provenance while retaining resources and failures.
Reports include execution/call count, match/differences and both runtime versions
with a change flag; version changes alone do not reject replay.

## Traceability

| Requirement | R11-S03 status | Verification ID / evidence |
|---|---|---|
| NSL-RUST-REPLAY-002 | IMPLEMENTED for READ | `R11-S03-ORACLE-PORT`: 168 recording / 12 replay Oracle cases; malformed snapshot, identity and argument boundaries |
| NSL-RUST-REPLAY-003 | IMPLEMENTED for READ | `R11-S03-BUNDLE`: 12 NSL 0.1/0.2 pipelines; exact bundles/reference hashes; projection/store/policy/identity checks |
| NSL-RUST-REPLAY-004 | IMPLEMENTED | `R11-S03-COMPARE`: 15 Oracle comparisons; changed-result reports; byte/depth/node boundaries |
| NSL-RUST-REPLAY-005 | IMPLEMENTED for READ | `R11-S03-REJECT`: Extra/mismatched/unconsumed cases and current-principal denials; documented Oracle cursor behavior |
| NSL-RUST-REPLAY-007 | IMPLEMENTED for READ | `R11-S03-REPORT`: Exact semantic results, call counts, differences and version-change flags |
| NSL-RUST-REPLAY-001 / 006 | PARTIAL; READ evidence | `R11-S03-NO-LIVE-READ`: No live provider seam; provider counts unchanged by replay. Controlled WRITE remains R11-S04 |
| NSL-RUST-AUD-003 / 005 | PARTIAL; READ integration | `R11-S03-RECORD-BOUNDARY`: Contract classification validated before injected SnapshotStore access |

The manifest binds **215 observations** from two independent `git archive`
exports: **207 ordinary cases and 8 approved rejection-order differences**.
Generated bytes and SHA-256 match. Tests fingerprint the generator, corpus and
immutable Oracle lock. Explicit LF rules preserve these bytes on Windows.
`dependency-review.json` links old/new Cargo locks. All 55 external package records
remain unchanged; historical R11-S02 crypto/security reports are retained while
live reports are rebound to the current lock without changing case/fuzz evidence.

Verification uses pinned Rust 1.99.1, locked metadata/build/tests, fmt,
architecture guard, Clippy, Python quality and dedicated nightly branch coverage.
Linux/Windows Actions explicitly run the READ Replay gate. No coverage exclusions
are added. The combined Audit/Replay exit gate remains R11-S05.


## Local verification result (2026-12-06)

Pinned Rust 1.99.1 passed locked metadata, fmt, architecture guard (17 tool tests),
Clippy and **381 workspace tests**, plus the existing **4 compile-fail doc tests**.
The Python quality gate ran exactly once: **2,391 passed**, statement **99.28%**,
branch **98.11%**. Live cross-language crypto remained **145 cases**, retaining
all previous case outcomes and four approved differences.

Rust coverage on pinned nightly-2026-11-15 is **98.77% statement proxy**
(18,990 / 19,227 executable source lines) and **98.04% branches** (2,651 / 2,704).
The statement proxy uses the existing `crates/**/src/**` LLVM executable-line
scope, including inline unit-test code as in prior Slices. It is not a native
statement counter. The 99% statement goal remains 0.23 percentage points away;
no source exclusions were added to reach these numbers.

Final metrics use an isolated target/profile directory.
LLVM's 99 mapping warnings identify only three external `zip`/`hashbrown`
functions with no profile record (repeated across linked objects); these are
outside the workspace-source metric scope. No `nsl-*` function appears in those
mismatch records. Normal summary export succeeded; the diagnostic `--dump`
mode emitted those names and then crashed, so its output was not used to compute
coverage. Counts come from the successful ordinary exports, not that diagnostic.
See [verification.json](verification.json) for exact local evidence.

Replay execution IDs follow Python `str.strip`, including U+001C–U+001F.
Blank-ID admission is checked before snapshot access, even if the store would
otherwise fail. Eight empty/Unicode-whitespace boundary cases assert this order.
