# R12-S04 — Worker and safe progress boundary

`SkillExecutionWorker` is a framework-neutral native library boundary. It takes
the existing validated `SkillExecutionJob`, an injected verified-Skill resolver,
a Runtime composition port, an explicit progress sink, evidence policy and wire
limits. It never writes progress to runner stdout or changes Job/Result/Event
schema 1.0. The one-Job executable and process classification remain unchanged;
the OS bridge smoke remains R12-S05.

## Execution and identity

Successful ordinary execution publishes sequence 1 STARTED, 2 SKILL_RESOLVED,
3 RUNNING, then 4 COMPLETED or FAILED. Only Runtime status COMPLETED maps to
COMPLETED; every other original Runtime status maps to FAILED and keeps its
runtime_status. Failure uses the original Runtime error code, or RUNTIME_FAILED
when absent. Unknown resolution preserves STARTED → FAILED and
SKILL_RESOLUTION_FAILED. Progress delivery failure returns the existing
PROGRESS_DELIVERY_FAILED code without automatically retrying publication or
execution. Failure on the fourth publish can occur after execution: it must not
be interpreted as evidence that a WRITE never committed.

The user approved these stronger native checks while preserving Oracle
**28a949ec96581cbdc52c8133527b23bb5b72ee0a** and all original observations:

* Before SKILL_RESOLVED/RUNNING or Runtime entry, compare resolved Skill ID,
  version and semantic hash to the Job. Mismatch returns `WorkerError::Type`,
  `code() == None`, at `$.resolved.skill_id`, `$.resolved.skill_version` or
  `$.resolved.semantic_hash`. Runtime/tool calls are zero.
* Before either terminal publish or Result return, compare result execution ID,
  Skill ID/version and semantic hash to the Job. The corresponding safe paths
  are `$.result.execution_id`, `$.result.skill_id`, `$.result.skill_version` and
  `$.result.semantic_hash`. Admit the complete Result using the existing R12-S01
  credential/size/depth/node screen. Wire rejection has safe path `$.result`.
  Rejected results produce no terminal event or returned wire bytes.
* Before storing progress, compare event identity to its host context and the
  stream's first Skill ID/version. Identity drift is a codeless typed
  `ProgressSinkError` with a static `$.progress.*` path, preserving history,
  tail, sequence and byte accounting on rejection. Worker propagates that
  identity error as a codeless type error, rather than erasing its field path.

The original Worker checked only the resolved semantic hash. A faulty/custom
resolver could return a genuine verified ACTUAL/1.0.0 artifact for a Job selecting
WANTED/1.0.0 or ACTUAL/9.0.0 when the Job carried that artifact's hash. Both NSL
versions executed one mock READ and emitted COMPLETED under the requested wrong
identity. The built-in exact resolver's normal controls were valid; this is a
dependency-output guard, not a claim that its normal lookup was bypassed.
The old sink also accepted Skill ID/version drift at sequence 2. The original
probe and observations are fingerprinted in `tests/fixtures/worker/`.

Typed binding rejection intentionally leaves the last accepted prefix (one event
for Skill rejection, three for Result rejection), rather than inventing an NSL
diagnostic or a successful terminal state. Existing typed Runtime termination
likewise propagates with the RUNNING prefix. In particular, original hash mismatch
used a coded Worker error and second FAILED event; the approved three-field Skill
type guard now rejects it at `$.resolved.semantic_hash` with STARTED only. The
original coded observation stays in the corpus. R6-S07's existing input admission
difference remains explicit: Python returns a failed Result, while native Runtime
returns its codeless typed error before the body. No fixture is rewritten to a
native outcome.

## Resolver, Runtime and host evidence

`VerifiedPackageSkillResolver` builds an immutable exact ID/version registry only
from `VerifiedNspPackage`. `ResolvedSkill` has private fields and retains package
hash/signing-key metadata; duplicates and unsafe/unknown selectors are rejected.
Canonical package admission remains NspVerifier's responsibility. Resolver
metadata does not manufacture signed trust, business identities or WRITE grants.

`WorkerRuntimePort` owns the host's Runtime/tool/audit/snapshot composition. The
provided adapter calls the existing native `RuntimeEngine` with the Job's exact
request, principal, inputs, context and policy; that engine retains its configured
authorization, tool ports, trust, measurements and resource limits. It does not
add a second interpreter or fabricate Controlled WRITE services. Its basic
adapter does not claim snapshot evidence. A host requiring the original
SNAPSHOT_REQUIRED profile must explicitly provide a Runtime composition with
snapshot configuration; construction otherwise fails INVALID_WORKER_DEPENDENCY.
That declaration is a trusted host configuration check, as the Oracle's callable
store check was, and is not proof of durable or retained evidence. Actual audit,
snapshot persistence and production policy remain their existing R11/host ports;
this Slice makes no new storage certification or built-in audit recorder claim.

Rust types reject invalid dependency/Job types at compile time. Runtime terminal
errors retain their typed evidence for explicit protected host handling, but
Worker Display/Debug and source chains never echo backend messages, inputs or
credentials. Progress contains only the existing identifier/status/code projection.

## Progress storage rules and resource bounds

`ProgressContext` is host-only routing context derived from the validated Job.
It partitions streams by `(tenant_id, execution_id)` without adding a tenant field
to the public Event wire format. The host authenticates that scope; supplying a
tenant string to this in-memory port is not an authentication service.

The sink preserves Oracle sequence semantics: the first sequence is 1, subsequent
sequences increase by exactly one, and neither COMPLETED nor FAILED may be
followed by any event. It deliberately preserves the Oracle's absence of a
separate state-transition FSM: for example, a first RUNNING event or contiguous
RUNNING → STARTED is accepted by the generic sink. Worker itself emits the fixed
four-state path above. NullProgressSink validates the host-context identity but
stores no tail and adds no sequence/delivery persistence claim.

`ProgressSinkLimits` explicitly bounds retained event count, stream count and
UTF-8 byte accounting (canonical event bytes plus tenant bytes per record).
Zero capacity rejects publication. Counts also bound per-record/index overhead;
the byte budget is not a promise about exact allocator overhead. All identity,
sequence, terminal and capacity checks precede mutation under one mutex, so a
concurrent duplicate sequence commits at most once. A poisoned state fails closed
without exposing a panic/backend message. Tenant histories and tails are separate.
The development store has no durability/retention claim and performs no eviction
that could silently reset terminal/sequence protections. Resource-release policy
for long-lived hosts remains explicit host lifecycle ownership.

## Differential and quality evidence

The 69-case frozen corpus covers 58 Worker cases across NSL 0.1/0.2 and 11 sink
sequences. **49 ordinary cases** match original outcomes; **18 binding rejections**
and **2 inherited R6-S07 input rejections** preserve original observations beside
the native expectations. Worker comparisons include Result bytes, progress bytes,
Runtime/mock READ/publish counts and accepted prefixes. Cases cover all original
Runtime statuses, unknown resolution, each identity field, credential rejection
and delivery failure at each of four publish points. No live WRITE is invoked.

Boundary tests add signed/unsigned resolver metadata, duplicate/unknown selectors,
evidence configuration, event and byte limits, tenant isolation, concurrent
sequence collision, terminal rejection and state preservation after failure.
An execution whose terminal publish failed is never automatically rerun; repeating
that stream through the retained sink is rejected before another Runtime call.

From the repository root with pinned Rust 1.99.1 in PATH:

```bash
.venv/bin/python -I -B rust/tools/check_worker.py --output test/r12-s04-worker-report.json
```

The gate exports the locked tree twice and requires identical corpus/probe bytes
and SHA-256 before native comparison. CI runs it on Linux and Windows.
`worker-verification.json` records local quality/coverage. Statement coverage uses
the existing LLVM executable-line proxy over `crates/**/src/**`, with native
branch counters and no new exclusions. Cargo.lock, external versions/features,
Oracle lock, Python source and previous crypto/security reports remain unchanged.

## R12-S04 traceability

| Requirement | Slice status | Verification ID / evidence |
| --- | --- | --- |
| NSL-RUST-INT-015 | IMPLEMENTED / VERIFIED Worker/progress semantics and ports | R12-S04-ORACLE, R12-S04-SEQUENCE, R12-S04-TERMINAL |
| NSL-RUST-INT-001/002/003/005/006/007 | VERIFIED existing admission composed with bound Skill/Result | R12-S04-BINDING, R12-S04-RUNTIME |
| NSL-RUST-INT-004/010/011 | VERIFIED bounded, safe progress projection and credential-safe Result | R12-S04-BOUNDS, R12-S04-SAFE |
| NSL-RUST-INT-014 | VERIFIED callable Worker/Runtime without forcing subprocess use | R12-S04-LAYER |
| R12 bridge smoke / host evidence storage | PLANNED R12-S05 / existing host obligations | No new OS bridge, progress transport or storage attestation claimed |
