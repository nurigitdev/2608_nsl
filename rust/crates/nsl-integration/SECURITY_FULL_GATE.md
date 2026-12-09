# R13-S03 — Security / Worst-Case / Fault full gate

`tools/check_security.py` combines the twelve required security/fault families
without changing production APIs, Rust source, dependencies, Oracle `28a949e`,
original observations, generators or previous approved differences. The reviewed
`security-full-cases.json` identifies exact assertions, their security invariant,
and the existing Oracle outputs used for comparison.

| Required family | Required evidence |
| --- | --- |
| Tamper | NSO/hash/package/checkpoint/Audit/lifecycle mutation rejection; invalid content cannot reach authentication or mint trust |
| Wrong trust | Wrong/unknown keys, unsigned production artifacts, current preflight; static tool names and denied provider expressions |
| Cross tenant | Current principal/scope, claimed identities, Snapshot access, WRITE evidence and partitioned progress |
| Credential leakage | Core/source/NSO/state, public diagnostics, signer Debug, Audit/Replay, Job/Result/progress and real host decode |
| Oversize | Inclusive bytes/depth/nodes/member/header/Decimal/output budgets; rejection before copying/publication/effects |
| Resource exhaustion | Deep/flat/wide/include/collection cases, small-stack execution, exact counters and existing bounded source/package campaigns |
| Timeout | Explicit cancellation and cleanup; preserved outcomes/measurements; one process lifecycle deadline without WRITE inference |
| Crash | Exit/frame/I/O/poisoned-state errors and actual OS child failures; no partial result or backend-detail exposure |
| Duplicate resume | Atomic claim ownership/version, concurrency, release/consume, drop behavior and retry bindings |
| Idempotency conflict | Stable keys, retention and atomic conflict/reuse/pending disposition; no second handoff/provider call |
| Unknown commit | Preserved explicit outcomes and durable records; genuinely uncertain state reconciles with zero automatic WRITE retries |
| Replay side effects | Recorded evidence only, full identity/argument/result checks, sticky first error, remainder rejection and live WRITE zero |

## Exact execution, not report-only admission

The registry currently binds **111 distinct native test functions across 58 test
targets**, with 114 family references (some tests serve more than one family).
Each function may exercise many corpus records and boundaries; these numbers do
not claim a distinct adversarial-input count. Cargo builds locked workspace test
artifacts with all targets/features, including the default-off `bridge-smoke`
tests. Only owned, unique executables inside Cargo's target directory are used.

The gate lists every function in each target and checks the full reviewed
listing. It invokes the selected functions by exact name, in the package's normal
test working directory. Completion names, pass count, zero failures/ignored tests
and exact filtered count must match. Missing targets/functions, unexpected feature
sets, an empty filter, ignored assertions, duplicate completion or native failure
cannot become PASS. No test source or assertion is replaced by this orchestrator.

All **10 existing real-OS bridge harness tests** run again inside this gate. They
cover actual child pipes, 8 MiB edges, input/exit-inclusive timeouts, stderr/crash/
spawn errors, early nonzero exit, malformed Result frames and credential checks.
They are trusted test programs, not an added NSL shell/script capability. Host
test IDs must match the registry, and no skip or expected failure is accepted.

## Oracle and previous decisions

**47 existing security-relevant output files** are regenerated in **two separate
Git archives** of the locked Oracle commit/tree, using isolated UTF-8/LF Python
children. Each generated file must equal the original committed bytes. The
existing R13-S02 POSIX-label and synthetic-ZIP collectors are reused unchanged;
there is no new output normalization, golden update or compatibility waiver.
The live **145-case crypto gate** also executes against its own fresh frozen
archive. Its entire report must match the historical current evidence, retaining
exactly four previously approved strict weak-key observations.

Compiler and Runtime full-corpus reports are prerequisites. Their complete
29/84-file inventories, aggregate hashes, current manifests/Cargo lock, original
Oracle, comparison policies and effect invariants are checked. Runtime's seven
linked component reports are revalidated, including actual Python/Rust bridge
success, synthetic WRITE provider exactly once and live WRITE/retry zero. Local
prerequisites may be reused only when these exact current identities still match;
CI produces all prerequisites afresh on the final commit. The S03 gate independently
reruns its Oracle selection, crypto, native and OS assertions.

The existing native exception assertions remain the comparators: compiler bounds,
recursive admission, authorization/binding, checkpoint/resume, weak keys, protected
metadata, first replay error, process deadlines and prior collection contracts.
All their original observations and source are fingerprinted together. New
approved semantic differences: **0**. Unapproved differences: **0**.

## Snapshot, effects and limits

`security-full-baseline.json` pins **727 files**, including all prior 720 Runtime
identities, preceding manifests, both gate implementations, the registry, tests
and CI workflow. The S02 gate excludes only its own orchestration and the two new
S03 orchestration files from its input discovery; its exact 720 existing input
hashes, baseline and comparison/exception rules remain unchanged. S03 owns and
fingerprints the additive gate code. It has no baseline-write/waiver option.

Zero live Replay WRITE and zero automatic WRITE retry are verified by the pinned
native port/tripwire assertions and real-integration prerequisite checks. This is
not a new process-wide interception layer. Positive synthetic WRITE controls may
call their mock provider once. Architecture dependency checks execute as well.

The source/package campaigns remain their original deterministic finite budgets,
seeds and outcome digests, including the existing 4,253-input package transcript.
Their source and evidence cannot be rewritten by this gate. This Slice does not
claim exhaustive fuzzing or the later R13-S04 expanded release campaign. Native
tests and crypto have bounded subprocess timeouts; CI retains its overall job
budget. A timeout, panic or failed invariant stops the gate.

Run after the existing compiler/runtime prerequisite pipeline, with Rust 1.99.1,
the frozen fixture dependencies and CPython 3.12.10 or 3.12.16:

```bash
python3.12 -I -B rust/tools/check_security.py --output test/r13-s03-security-report.json
```

`--prior-reports` and `--oracle-repository` select the report directory and Git
repository containing the immutable Oracle. The original `.venv` Python 3.12.3
still runs the project's one authoritative local Python quality invocation; the
Oracle gate uses the separately prepared original-CI interpreter. Linux/Windows
CI use their pinned original Oracle versions and run the same security command.

`security-full-verification.json` records fresh quality, coverage and local gate
evidence. Rust statement coverage remains the LLVM executable-line proxy over
resolved `crates/**/src/**`, with native branch counters, inline units and the
optional smoke feature included. No exclusions or coverage thresholds are added.
The 99%/98% release target, expanded fuzz campaign and release unsafe/dependency
review remain in R13-S04; bundle building/freezing remain R13-S05/S06.

## Traceability

| Requirements | Status in R13-S03 | Verification evidence |
| --- | --- | --- |
| NSL-RUST-SEC-004–010 | VERIFIED existing security scope | R13-S03-SECURITY: exact native port/state/public-boundary assertions and Oracle/crypto comparisons |
| NSL-RUST-SEC-011–012 | VERIFIED bounded existing scope | R13-S03-WORST: inclusive limits, small-stack/wide inputs and unchanged finite source/package campaigns |
| NSL-RUST-GATE-002–009 | VERIFIED existing authorization/resume scope | R13-S03-FAULT: identity/TTL/claim/concurrency/retry and no duplicate provider/evidence effects |
| NSL-RUST-DIFF-005–010 / NSL-RUST-CORPUS-003–007 | VERIFIED security/fault scope | R13-S03-ORACLE: 47 files twice, complete previous gate identities, live crypto and exact registry/source snapshot |
| NSL-RUST-QUAL-008 / NSL-RUST-QUAL-015 | VERIFIED suite scope | R13-S03-INVENTORY: all twelve mandatory families, exact executed assertions and failure/skip/reduction guards |
