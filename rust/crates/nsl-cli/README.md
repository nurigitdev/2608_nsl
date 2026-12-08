# R12-S02 — One-job native runner

[R12-S05 process bridge smoke and R12 exit](BRIDGE.md) adds an approved,
default-off synthetic WRITE acceptance host; default READ behavior is unchanged.

Current [R12-S04 Worker/progress boundary](WORKER.md) is a separate callable
host library API; the executable's protocol remains one Job / one Result.

`nsl-rs-runner` reads one canonical `SkillExecutionJob` 1.0 from stdin through
EOF, runs the existing native Runtime once, and writes exactly one canonical
`RuntimeResultEnvelope` 1.0 to stdout. Successful protocol output has no banner
or trailing newline. Input and output each have an inclusive **8,388,608-byte**
limit; JSON depth is 128 and node count is 100,000. `serve_one` exposes the same
boundary over injected `Read`, `Write` and `JobHost` interfaces.

Build and try the synthetic checked-in example from `rust/`:

```bash
cargo build --locked -p nsl-cli --bin nsl-rs-runner
target/debug/nsl-rs-runner --host-profile crates/nsl-cli/examples/runner/host.json < crates/nsl-cli/examples/runner/job.json > result.json
cmp result.json crates/nsl-cli/examples/runner/result.json
```

On Windows use the `.exe` binary and binary stdin/stdout pipes (for example
Python `subprocess.run(..., input=Path(...).read_bytes(), capture_output=True)`).
Text-mode shell pipelines can add a newline or change encoding and are not the
canonical protocol. The caller closes stdin after the Job. Invalid/multiple
documents, noncanonical whitespace and invalid UTF-8 fail before execution.

## Explicit host bootstrap

The user approved this initial bootstrap after inspection of frozen Python
Oracle **28a949ec96581cbdc52c8133527b23bb5b72ee0a**: the public Job supplies no
artifact/catalog/adapter/trust registry or WRITE business identity. Adding those
fields to Job 1.0 is rejected by the Oracle. The runner therefore requires a
separate local `--host-profile <path>`; it does not extend the public Job schema.
The initial profile supports only `DEVELOPMENT_MOCK`:

```json
{"format":"NEX-NSL-RUNNER-HOST","schema_version":"1.0","mode":"DEVELOPMENT_MOCK","packages":["skill.nsp"],"tool_contracts":"contracts.json","mock_fixture":"fixtures.json","trust":"trust.json"}
```

All keys are required and unknown keys are rejected. The profile is limited to
1 MiB, 1–32 packages, and 8 MiB per referenced asset. Asset paths are relative
POSIX logical paths: absolute paths, empty/dot/parent components, backslashes,
colons and control characters fail. The filesystem adapter rejects static
symlinks, escapes and nonregular files. Its host-owned directory must remain
stable while loading; it is not a concurrent adversarial filesystem sandbox.
`AssetSource` keeps filesystem access in this outer adapter, outside Core/Runtime.

NSP admission uses the existing verifier with explicit development trust policy:

```json
{"format":"NEX-NSL-RUNNER-TRUST","schema_version":"1.0","environment":"DEVELOPMENT","allow_unsigned_development":true,"verification_keys":[]}
```

Each optional public verification key entry has exactly `key_id` and
`public_key_hex` (32 bytes). There are no private keys. Signed packages require a
valid known key even when unsigned development packages are explicitly allowed.
Package bytes, each member and total uncompressed content are limited to 8 MiB,
with at most 128 members. Duplicate paths or Skill ID/version pairs fail. The
registry stores only verified artifacts, then resolves the exact Job Skill
ID/version and expected semantic hash before Runtime or mock execution.

The contract file uses the existing Python READ catalog shape `{"tools":[...]}`:
required fields are `tool_id`, `version`, `capability`, `inputs`, `output`,
`required_scope`, `output_classification`; optional fields are `timeout_ms`, `risk`
and `empty_is_valid`. Each input has `name` and `type`. Existing contract and
TypeRef validation/canonicalization apply. Initial catalogs accept only READ.

The private fixture format is versioned independently from public Job/Result:

```json
{"format":"NEX-NSL-RUNNER-MOCK","schema_version":"1.0","tools":[{"tool_id":"TEST.READ","version":"1.0.0","cases":[{"arguments":{"x":1},"result":7,"completeness":"COMPLETE"}]}]}
```

Arguments/results use the existing integration structured-value codec. A case
matches the type- and Decimal-scale-preserving canonical argument SHA-256 used
by the existing Runtime/replay identity function. This private adapter does not
use Python CLI fixture dictionary equality; its frozen reference handler uses
the same explicit hash rule. Duplicate tools/cases and unknown versions fail.
`completeness` defaults to COMPLETE. Expanded decoded values across the entire
fixture share an 8 MiB budget, including Decimal expansion, rather than a new
budget for every case. Missing handlers/cases follow native Runtime failure rules.

Job principal, scopes, inputs, provenance and data handling policy pass unchanged
through existing integration admission into Runtime. The profile cannot override
them or grant WRITE authority. This mock host exposes no live business provider.
Any WRITE Skill is rejected before its body because this profile has no explicit
business-operation identity, authenticated proof, or durable WRITE services.
It never fabricates these from execution ID or fixture data.

## Output and failure boundary

The complete result is correlated to the Job's execution ID, Skill ID/version
and semantic hash, then admitted by the R12-S01 result-wide Core credential
screen before the first output write. Rejected Job/result/host/target data writes
zero stdout. A successfully encoded Runtime failure Result still uses exit 0;
the caller reads its Runtime status. Operational failures are nonzero with only a
static `nsl-rs-runner: Kind` line on stderr. Arguments, logical/OS paths,
credentials, backend messages and panic/backtrace payloads are not echoed.
No automatic execution/provider/output retry occurs. An OS write/flush failure
can leave a partial, already-screened result; caller-side structured
crash/timeout/protocol classification remains **R12-S03**. Worker/progress and
cross-process bridge smoke remain R12-S04/R12-S05. No all-Rust host is required
to use this executable: native Runtime and injected `serve_one` remain callable.

## Differential and boundary evidence

`tests/fixtures/runner-manifest.json` fingerprints the generator, all original
observations, Oracle lock and the runnable example. `tools/check_runner.py`
exports two independent frozen Git archives, regenerates byte-identical corpus
files/SHA-256, and runs the real binary for all **31** cases:

* **28 exact result-byte matches** for NSL 0.1/0.2: 0/1/2 READ calls, CHECK
  failure, scope denial, missing handler/case, signed/unsigned admission,
  classifications and completeness variants.
* **2 existing R6-S07 admission differences**: original Python invalid-input
  Runtime failure Results are preserved; native recursive input admission raises
  its approved codeless `InputType` error before the body. Runner emits no Result.
* **1 verified Controlled WRITE package** is denied before execution when the
  explicit host services above are unavailable. No Oracle Runtime success is
  claimed for this host-profile restriction. Live WRITE calls are **0**.

`runner_boundaries.rs` and `runner_oracle.rs` exercise real subprocess framing,
size/expansion limits, multiple documents, malformed schemas, credential
material, signature/identity drift, duplicates, containment and injected
read/write/flush/target failures. No Python production source or frozen Oracle
lock/corpus was changed. All 55 external Cargo package records remain identical;
only reviewed local dependency edges change (`dependency-review.json`). New
additive `crypto-cross-language-r12-s02.json` and `security-gate-r12-s02.json`
bind the current lock while tests require historical crypto/security outcomes
to remain identical. Historical reports stay byte-for-byte unchanged.

Run the runner gate from the repository root with the pinned toolchain in PATH:

```bash
.venv/bin/python -I -B rust/tools/check_runner.py --output test/r12-s02-runner-report.json
```

Measured quality evidence is recorded in `verification.json`. Rust statement
coverage uses the existing LLVM executable-line proxy over `crates/**/src/**`,
including inline unit tests; branches are LLVM branch counters. No new exclusions.

R12-S02 portability follow-up: the manifest comparison now projects relative
paths with `as_posix()` on both operating systems. Previously Windows backslashes
caused `incomplete fingerprints` before the differential gate could run. The
frozen manifest, corpus and example bytes remain unchanged. A pure Windows/POSIX
path regression checks all 11 inventory names, empty/single collections and
foreign roots; measured follow-up evidence is in `portability-verification.json`
(`R12-S02-PATHS`, NSL-RUST-INT-003/008, 27 tool tests).

## R12-S03 process deadline layer

`supervise_process` adds the separately documented
[R12-S03 process classification and whole lifecycle deadline](../nsl-integration/PROCESS.md).
Its injected process port owns OS handles; the supervisor preserves cleanup
errors and returns that owner even after timeout. It does not add a subprocess
launcher or change `nsl-rs-runner` framing. R12-S05 retains the real bridge smoke.

## R12-S02 traceability

| Requirement | Status in this Slice | Verification ID / evidence |
| --- | --- | --- |
| NSL-RUST-INT-001/002/003 | VERIFIED existing codecs composed with native Runtime | R12-S02-ORACLE: 28 byte matches, preserved admission differences |
| NSL-RUST-INT-004 | IMPLEMENTED / VERIFIED runner document caps | R12-S02-BOUNDS: input/output 8 MiB boundaries, read ceiling |
| NSL-RUST-INT-005/006/007 | VERIFIED existing admission preserved | R12-S02-AUTH: exact Job projection, scope/policy/provenance corpus |
| NSL-RUST-INT-008/009/012 | IMPLEMENTED / VERIFIED one-process one-Job frame | R12-S02-PROCESS: executable corpus, EOF, no banner/newline, multi-Job denial |
| NSL-RUST-INT-010/011 | IMPLEMENTED / VERIFIED safe operational/result boundary | R12-S02-SAFE: credential/identity rejection before stdout, static stderr |
| NSL-RUST-INT-014 | VERIFIED callable native seam remains | R12-S02-LAYER: JobHost/serve_one, architecture guard |
| NSL-RUST-INT-013/015 | Outside R12-S02 | R12-S03 implements classification/deadline policy; R12-S04 implements Worker/progress (WORKER.md) |
