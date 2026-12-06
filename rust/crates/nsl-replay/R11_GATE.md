# R11-S05 — Audit and Replay differential exit gate

R11's six planned exit criteria are certified at the Audit/Replay **port**
boundaries: Audit canonical bytes/hash chains, call argument identity, result
identity, mismatch detection, unconsumed-call rejection and no live WRITE.
Oracle remains `28a949ec96581cbdc52c8133527b23bb5b72ee0a`; its lock, original
observations and Python implementation are unchanged. R12 is outside this Slice.

## Approved first READ protocol error

In both NSL 0.1 and 0.2, an original provider exception on the first/second READ
leaves zero/one recorded calls for one/two replay attempts. Oracle raises an
extra-call error inside replay, but its cursor is exhausted and completion passes.
Runtime protects both failures as the same `FAILED / NSL-E8002 / RUNTIME` result;
semantic comparison therefore incorrectly returns `matches=true`. Four frozen
negative observations and normal/business-failure controls retain this behavior
verbatim, separately from the approved Rust rejection metadata.

Rust now latches the **first** READ protocol failure in session state. Direct
`replay` and `ToolExecutionPort` share this rule. Extra/mismatched calls, failed
Snapshot reads, malformed envelopes, result identity/value/hash failures and
actual registered READ contract validation all reject. The Runtime facade supplies
its catalog; standalone callers may supply it with `with_catalog`, and always
receive envelope identity/value/hash checks even without a catalog.

Later attempts return that same codeless typed `ReplayError`, without moving the
cursor or reading another Snapshot. Attempt telemetry still increments, including
blocked attempts. The original reservation order (advance before validation) is
retained; exhaustion no longer establishes validity. `assert_consumed` returns
the first error even when all recorded slots are reserved. A merely unconsumed
session independently rejects completion. The first error has a redacted,
precise path, e.g. `$.calls[0].arguments`, `$.calls[0].result.result_hash`, or
`$.calls[0].snapshot.reference.snapshot_id`, and no backend exception chain.

The Runtime facade checks this failure before projecting a generic Runtime error,
returning an execution or comparing semantics. Failed replay cannot produce a
report, including a false match between generic public errors. Valid deterministic
business failures still match; valid semantic differences still return structured
`matches=false` reports. Unrelated Runtime terminal errors preserve their existing
precedence over mere unconsumed completion.

A mutex protects state but is never held across an injected store callback.
If an already-in-flight Snapshot read completes after a concurrent failure,
its result cannot erase the first error or return success. New attempts after the
failure perform no Snapshot reads. No new failed-provider evidence schema,
provider retries, live transport or failure recovery path is introduced.

## Differential gate and scope

Run from the repository root with Python 3.12 and the pinned Rust environment:

```sh
.venv/bin/python -I -B rust/tools/check_audit_replay.py --output test/r11-s05-exit-report.json
```

The gate exports **two independent git archives** of the pinned commit, runs the
frozen Python generator separately, requires identical bytes/SHA-256 and equality
to the committed corpus, then runs all R11 component and combined native suites.
Explicit LF/UTF-8 output and Git attributes keep regeneration stable on Windows.

The combined corpus has **49 observations**: 42 real Runtime READ scenarios
(21 per NSL version), and seven recorded WRITE lifecycle scenarios. It contains
28 expected protocol/completion rejections, including the four false matches;
normal zero/one/two READ calls, business CHECK failures and valid changed results
serve as controls. Existing component corpora remain byte-identical:

| Component | Observations | Preserved approved differences |
|---|---:|---|
| R11-S01 Audit | 216 | Correlation credentials and non-integer numbers |
| R11-S02 Snapshot | 156 | Aware clock and atomic preparation |
| R11-S03 READ | 215 | Validate actual provider response before recording |
| R11-S04 WRITE | 111 | Complete lifecycle identity/business-reference bindings |

The new READ policy also deliberately changes completion of nine pre-existing
S03 failed replay cases. Their frozen observations stay intact; native assertions
explicitly require failed-session rejection instead of Oracle's exhaustion-only
acceptance. No other exceptions are added to the earlier gates.

Combined READ tests execute the actual Rust Runtime and recording/replay facade,
compare full original call requests and semantic results, exact bundle/Snapshot
hashes, returned result identities, comparison differences and rejection paths.
Captured Python Runtime Audit inputs run through the actual native AuditRecorder;
canonical bytes, event hashes, sequences, predecessor chains and independent
verification match. Critical input/context, call argument, invocation/node and
result/Snapshot identities are cross-linked to native execution observations.
Both original and legacy replay Audit streams are codec evidence; rejected
legacy streams are **not** claimed as successful native replay executions.

The seven WRITE states cover rejected approval, NOT_COMMITTED,
UNKNOWN_COMMIT_STATE and all four COMMITTED verification statuses. Native
protected evidence composition/loading, strict replay and completion run twice.
Native records, Snapshot references and session decisions supply the Audit
payloads; exact Python host-composed Audit bytes/hashes must match. Retry and
side-effect flags are false; live WRITE calls are **zero**. Replay sessions accept
no live WRITE provider; compile-fail tests preserve that structural boundary.

This certifies port composition, not automatic emission of every Python Audit
event by a Rust Runtime host adapter. Native Runtime currently has no AuditSink
parameter. No production encrypted/durable Snapshot adapter is certified; the
injected synthetic test Vault and development stores retain their documented
scope. These are existing architecture boundaries, not new production adapters.

## Traceability

| Requirement | Status / Slice | Verification ID and evidence |
|---|---|---|
| NSL-RUST-AUD-001 / 002 | IMPLEMENTED at Audit port; R11-S05 | `R11-S05-AUDIT-HASH`: captured Runtime identity cross-links, native bytes/hash/chain and independent decode/verify |
| NSL-RUST-AUD-003 / 004 / 007 | VERIFIED; R11-S05 | `R11-S05-AUDIT-SAFETY`: existing S01 redaction/number/credential/tamper boundaries plus combined streams |
| NSL-RUST-AUD-005 / 006 | VERIFIED port scope; R11-S05 | `R11-S05-SNAPSHOT`: S02 tenant/permission/hash/TTL/atomic boundaries; protected WRITE adapter compile-fail test |
| NSL-RUST-REPLAY-001 / 006 / SEC-010 | IMPLEMENTED for recorded sessions; R11-S05 | `R11-S05-NO-LIVE-WRITE`: seven states repeated twice, S04 strict/binding/compile-fail suites; zero provider calls |
| NSL-RUST-REPLAY-002 / 003 | VERIFIED; R11-S05 | `R11-S05-IDENTITY`: argument/result identities, NSL 0.1/0.2 bundles and hashes; S03/S04 corpora |
| NSL-RUST-REPLAY-004 / 007 | VERIFIED; R11-S05 | `R11-S05-COMPARE`: valid matches, CHECK failures, changed results and exact structured differences |
| NSL-RUST-REPLAY-005 / ERR-001 | IMPLEMENTED with approved difference; R11-S05 | `R11-S05-FIRST-ERROR`: 28 rejections, first-error direct/port/concurrency tests; four false matches blocked |
| NSL-RUST-DIFF-009 / HASH-006 | VERIFIED; R11-S05 | `R11-S05-EXIT`: six criteria, two independent archives, corpus/lock fingerprints, aggregate report and CI step |

Evidence: [manifest](tests/fixtures/r11-gate-manifest.json),
[combined tests](tests/r11_gate.rs), [state boundaries](tests/failure_state.rs),
[quality and coverage](gate-verification.json), and
[exit gate](../../tools/check_audit_replay.py). Historical Slice measurements stay
in their original verification files. CI results are tied to the final commit.

## Local quality evidence

Rust 1.99.1 gates pass: 396 native tests, six compile-fail documentation tests,
20 tooling tests, locked metadata, architecture guard, fmt and Clippy. The one
required local Python regression/coverage invocation passes all 2,391 tests.
The unchanged 145-case live crypto gate also passes.

| Scope | Statement | Branch |
|---|---:|---:|
| Python quality gate | 99.28% | 98.11% |
| Rust workspace | 98.79% (19,804 / 20,046) | 98.09% (2,723 / 2,776) |

Rust statement uses the existing LLVM executable-line proxy, not a native
statement counter. Coverage uses `nightly-2026-11-15`, only `crates/**/src/**`,
including existing inline unit tests, with no new exclusions. It remains 0.21
percentage points below the Python 99.00% statement threshold; Rust CI does not
currently impose that threshold.

Ordinary LLVM summary export succeeds. Its existing external mapping warning
appears 111 times across linked test binaries (previously 105 before adding two
binaries): only three zip/hashbrown functions, zero workspace-named mismatches.
The optional diagnostic dump reports LLVM allocator corruption and then stalls;
it was terminated with SIGTERM and supplies no metric data. Ordinary summary
metrics are unaffected. Exact diagnostics and counter numerators/denominators
are recorded in the ledger.
