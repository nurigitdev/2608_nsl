# R12-S05 — Python → Rust process acceptance

`tools/check_bridge.py` encodes Jobs using the frozen Python **28a949e**
constructor, starts the actual `nsl-rs-runner`, decodes/correlates canonical Result
JSON and compares the complete bytes to frozen Oracle envelopes. This is an
acceptance harness, not a new public Python Result deserializer or production
business adapter. `check_wire.py`, `check_runner.py`, `check_process.py` and
`check_worker.py` remain separate R12 prerequisites; the exit report requires
all four to pass against the same Oracle and current Cargo lock.

## Approved synthetic WRITE host

The user approved a default-off `bridge-smoke` Cargo feature after the
preflight in `tests/fixtures/bridge/preflight.json`: Job 1.0 cannot carry a
business-operation identity or approval proof, and the existing READ host must
refuse WRITE. Public Job/Result schema 1.0 and Oracle 28a949e remain unchanged.

The same executable can be built with `--features bridge-smoke`. Its separately
selected `CONTROLLED_WRITE_MOCK` profile references a signed `skill.nsp`, public
verification keys and explicit `controlled.json` evidence. It reuses the
contained relative POSIX asset loader and the existing 1 MiB profile / 8 MiB
asset bounds. The existing `DEVELOPMENT_MOCK` loader, including feature builds,
retains its READ-only behavior. Default builds reject the new profile.

This deliberately narrow host accepts **one allowlisted synthetic evidence set
and its exact Job binding**. A changed principal, scopes, provenance, inputs,
context, policy, Skill selector/hash or execution identity is rejected. Changed
proof/payload/intent/policy/precondition/idempotency evidence, missing assets,
credential material and invalid packages fail before a provider exists. This
is not an interface for arbitrary customer approval/durability fixtures.
Infallible data projections in `src/bridge_smoke/data.rs` only consume this
validated embedded fixture; they are not untrusted-data parsers.

A real NSP production verifier admits the signed artifact and creates the
existing `VerifiedSkillArtifact` and bound `ExecutionTrustProfile`. The host
copies the actual admitted Job request and adds the explicit fixture business
identity; it never derives it from execution ID or replaces Job security data.
It runs the existing native prefix, checkpoint/suspension, proof/claim/resume,
trust, guard, policy, precondition, reservation, WRITE request/outcome persistence,
verification and EMIT/result code. Only external services are synthetic in-memory
ports. Mock storage receipts bind actual native record hashes; they do not claim
real persistence across OS process loss. This feature is not a production WRITE
host or authentication service. No network/SQL/live business provider is linked.

The successful run must observe this order before returning its Result:

```
save → publish → claim → verify → consume → policy → reserve
→ requested → provider → outcome → verification
```

It requires one provider call, one WRITE_REQUESTED and one outcome record and no
automatic retry. The final Result is produced by native execution, not loaded
from an expected-result file. `controlled.json` contains mock provider responses
and evidence, never the expected final/prefix/suspension Results.

## Process boundary

`tools/bridge_harness.py` is a stdlib OS adapter used by this acceptance gate.
It uses binary pipes, closes stdin and permits one Job per direct child. One
monotonic deadline covers spawn, input drain, bounded stdout/stderr, EOF and
child exit. Timeout discards any early Result. Cleanup uses a separate budget,
kills/reaps the direct child and retains a cleanup-failure flag without exposing
OS/child exception text. It does not authenticate an executable or sandbox a
hostile descendant process tree; production isolation remains host-owned.
There are no execution/output/WRITE retries and no commit-state inference.

stdin and stdout have inclusive 8,388,608-byte limits; stderr is capped at 65,536
bytes. Canonical JSON rejects duplicate keys, floats/nonfinite numbers,
noncanonical whitespace, invalid UTF-8, excessive depth/nodes and trailing
frames. Decoded Results must have the expected envelope/version and Job
identities. The existing Core credential screen runs over the entire detached
wire. The gate then compares every Result byte with its frozen envelope.
Operational/protocol failures publish no result bytes or raw child stderr.
A Runtime failure Result still uses the ordinary successful transport path.

Boundary tests cover empty/one/exact/over-limit output, 8 MiB−1/8 MiB/8 MiB+1
input/output, stalled input, an early Result followed by late child exit, crash,
stderr, malformed frames, spawn failures and separately preserved cleanup errors.
The pre-existing R12-S03 typed supervisor/classifier and its approved
`TIMED_OUT` / `ISOLATED_RUNTIME_TIMEOUT` contract are unchanged.

## Differential and supply-chain evidence

Two independent frozen Git archives regenerate identical fixture bytes and
SHA-256. The smoke compares ordinary success, CHECK failure and tool failure in
both default/feature binaries, plus native Controlled WRITE success: **7 exact
Result-byte matches**. A CHECK failure retains Oracle `COMPLETED` with `FAIL` /
`HAS_FAIL`; transport success does not imply validation success. The WRITE
Result is 2,472 bytes. The default-feature refusal and changed-proof rejection
are separate negative process cases. Live WRITE calls and automatic WRITE
retries are both zero.

`bridge-dependency-review.json` records only the optional local `nsl-cli →
nsl-write` edge. All 55 external Cargo package records are unchanged. Additive
`crypto-cross-language-r12-s05.json` and `security-gate-r12-s05.json` bind the
current inputs. Tests pin both R12-S02 reports by their original SHA-256 and
require all 145 crypto observations and existing security/fuzz/approved-difference
inventories to remain equal. Previous reports, corpora and the Oracle lock are
not regenerated or overwritten.

Run after the four R12 prerequisite reports have been generated in `test/`:

```bash
.venv/bin/python -I -B rust/tools/check_bridge.py --output test/r12-s05-exit-report.json
```

CI runs the same gate on Linux and Windows. Measured local quality/coverage is
in `bridge-verification.json`. Coverage includes the optional feature with
`--all-features`; statement is the existing LLVM executable-line proxy over
`crates/**/src/**`, and branch is native LLVM branch counters. No new exclusions.
R13 work is outside this Slice.

## Traceability

| Requirement | R12-S05 status | Verification ID / evidence |
| --- | --- | --- |
| NSL-RUST-INT-001/002/003/008/009/012 | VERIFIED | R12-S05-BRIDGE: real child, 7 full-byte matches, unchanged public schemas |
| NSL-RUST-INT-004/013 | VERIFIED | R12-S05-BOUNDS: pipe caps, whole lifecycle deadline, cleanup failure, no retries |
| NSL-RUST-INT-005/006/007 | VERIFIED | R12-S05-BINDING: actual Job projection, signed artifact, exact evidence/Job binding, denial before provider |
| NSL-RUST-INT-010/011 | VERIFIED | R12-S05-SAFE: result-wide credential screen, static failure observations, no raw stderr |
| NSL-RUST-INT-014/015 | VERIFIED composition | R12-S05-EXIT: callable native seams plus unchanged Worker/safe-progress prerequisite gate |
