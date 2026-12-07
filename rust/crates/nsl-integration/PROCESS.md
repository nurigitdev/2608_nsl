# R12-S03 — Process failure classification

The transport-independent `IsolatedProcessResult` retains the frozen Oracle
`28a949ec96581cbdc52c8133527b23bb5b72ee0a` statuses and codes. It keeps failure
payloads absent, makes invalid public field mutation impossible and omits target
bytes from Debug. `IsolationLimits::new` requires an explicit execution timeout,
cleanup timeout (each 1–2,147,483,647 ms) and payload limit (1–8,388,608 bytes).
No defaults, process-spawning dependency or Cargo lock change was added.

| Observation | Status | Stable code |
| --- | --- | --- |
| Complete target frame and successful exit before deadline | COMPLETED | null |
| Target exception frame | TARGET_ERROR | ISOLATED_RUNTIME_TARGET_ERROR |
| Nonzero child exit, regardless of frame | CRASHED | ISOLATED_RUNTIME_CRASH |
| Whole lifecycle deadline reached | TIMED_OUT | ISOLATED_RUNTIME_TIMEOUT |
| Missing, partial, unknown or inconsistent frame | PROTOCOL_ERROR | ISOLATED_RUNTIME_PROTOCOL_ERROR |
| Input or collected payload exceeds configured cap | PROTOCOL_ERROR | ISOLATED_RUNTIME_PAYLOAD_TOO_LARGE |
| Host start or transport dependency fails | PROTOCOL_ERROR | ISOLATED_RUNTIME_START_ERROR / ISOLATED_RUNTIME_TRANSPORT_ERROR |

The last three operational codes distinguish caller failures without inventing
an NSL source diagnostic or exposing OS/backend messages. Input over-limit is
classified before the host exchange is called. In the old Python API this was
a `ValueError`; the caller projection is now explicit as required by R12-S03.
If the original Python child itself converts an oversized target return into
its generic protocol-error frame, the generic code is retained: no unavailable
reason is guessed. When the host observes actual byte overflow, the distinct
payload code applies. Nonzero child exit keeps the original crash precedence.

## Approved whole lifecycle deadline

Two independently exported Oracle archives reproduced a gap: a 1,500 ms timeout
returned COMPLETED after 3,223.75 and 3,221.67 ms. The target returned its bytes
while a synthetic non-daemon thread delayed child exit. The parent bounded only
`receiver.poll()`, then called `recv_bytes()` and `process.join()` without a
remaining deadline. The original source and actual observations are fingerprinted
under `tests/fixtures/process/`. The user explicitly approved keeping the Oracle
and applying the stronger deadline to Rust; current Python remains unchanged.

The native `nsl-cli::supervise_process` owns one cooperative host session and one
monotonic execution deadline covering start, input delivery, output collection
and confirmed direct-child exit. A result is accepted only while `now < deadline`;
the exact boundary expires. Checks before polling and after a Ready result prevent
late values from winning. A frame received in time is insufficient when exit is
late. Timeout discards any candidate result and retains TIMED_OUT, regardless of
later cleanup success, errors or termination exit code.

Cleanup receives its own explicit budget. Sticky termination/reap errors,
partial progress, reaping state and raw cleanup exit code are preserved separately
in `ProcessCleanup`, even if cleanup itself expires. `is_complete()` requires
confirmed reaping for a started child and no errors/timeout. The owned process
adapter is returned to its host after every outcome, including incomplete cleanup;
remaining handles are not silently represented as released. Already completed
execution keeps its result when subsequent cleanup has a separate failure.

There is one exchange and at most one cleanup attempt. No automatic execution or
WRITE retry occurs. No failure, signal, kill status or timeout is projected into
a business commit decision; existing Controlled WRITE evidence/reconciliation
contracts remain authoritative.

## Host adapter contract and scope

`IsolatedProcessPort` is the injected outer host seam, not a second Runtime or a
business provider. Its exchange future covers the entire child lifecycle and
returns an observation only after output EOF and confirmed child exit. It must
bound input/output before allocating unbounded buffers, drain/discard stderr with
a bounded buffer, perform cooperative asynchronous I/O, and retain child handles
in the adapter when its future is dropped. Cleanup must terminate/reap without
blocking poll or Drop, retaining sticky partial errors. On cancellation of the
outer supervisor, host-owned drop guards must arrange nonblocking stop/reaping.
A blocking host implementation cannot be made preemptible by a Rust future.

This Slice implements the classification and deadline supervisor over that port,
with deterministic fault adapters and an actual Tokio monotonic timer. It does
not provide a new OS subprocess launcher, process-tree sandbox or Python bridge.
The transitional OS adapter and its end-to-end smoke remain the host/R12-S05
boundary. Returning adapter ownership after incomplete cleanup lets that host
continue resource supervision without re-executing the Job. Final all-Rust
callers may still use Runtime directly.

The Oracle's `0x00/0x01/0x02` tags are **internal isolation adapter frames**.
They are never prepended to `nsl-rs-runner` stdout, which retains R12-S02's single
canonical JSON Result contract. Isolated payloads are opaque trusted target
bytes; this component does not hydrate or authenticate arbitrary Runtime Results.
Job/Result canonical admission and credential checks remain in the existing wire
and runner boundary. A Runtime failure encoded as a valid Result is a completed
process transport; its Runtime status is preserved inside that payload.

## Evidence and reproduction

`tests/fixtures/process/manifest.json` fingerprints the generator, 56 original
observations, original deadline probe/reports and the unchanged Oracle lock.
The corpus includes 40 frame/exit combinations, six actual spawned-process cases
(success, exception, crash, timeout, invalid target type and oversized return),
and ten configuration boundaries. Signal/termination codes on timeout vary by
OS; the original stable status/code are compared, with post-termination raw codes
kept as host cleanup metadata. Other frame exit metadata matches exactly.

`process_classification.rs` checks immutable failure invariants, detached payloads
and the real 8 MiB ceiling. `process_oracle.rs` compares all frozen projections
and retains transport completion for a Runtime failure Result. Native
`process_deadline.rs` tests input/output/exit deadlines at MAX−1/MAX/MAX+1,
cumulative time, Ready-after-expiry, pending timer, partial/missing/oversized
frames, unknown exit, start/I/O errors, cleanup boundaries/errors and zero retry.

From the repository root, with pinned Rust 1.99.1 in PATH:

```bash
.venv/bin/python -I -B rust/tools/check_process.py --output test/r12-s03-process-report.json
```

The gate exports the locked Git tree twice and requires byte-for-byte corpus and
SHA-256 equality before running the native classifier/deadline tests. The workflow
runs it on Linux and Windows. `process-verification.json` records local quality
and coverage evidence; Rust statement coverage retains the existing executable
line proxy over `crates/**/src/**`, with native branch counters and no exclusions.

## R12-S03 traceability

| Requirement | Slice status | Verification ID / evidence |
| --- | --- | --- |
| NSL-RUST-INT-013 | IMPLEMENTED / VERIFIED classification and deadline policy over host process port | R12-S03-ORACLE, R12-S03-DEADLINE, R12-S03-CLEANUP |
| NSL-RUST-INT-004/010/011 | VERIFIED payload cap and safe error/debug projection | R12-S03-BOUNDS, R12-S03-SAFE; wire credential screening remains R12-S01/S02 |
| NSL-RUST-INT-012/014 | VERIFIED one exchange, native callable seam preserved | R12-S03-PORT; process lifecycle transport remains a host obligation |
| NSL-RUST-ASYNC-003, NSL-RUST-PERF-007/008 | VERIFIED no automatic retry or commit inference | R12-S03-CLEANUP, R12-S03-NO-RETRY; business reconciliation remains existing WRITE authority |
| NSL-RUST-INT-015 | Outside R12-S03; IMPLEMENTED / VERIFIED R12-S04 | See ../nsl-cli/WORKER.md for Worker/progress evidence |
| R12 end-to-end bridge smoke | PLANNED R12-S05 | No OS launcher or full bridge acceptance claimed here |
