# R12-S01 — NeX integration wire contracts

This Slice implements three language-neutral schema 1.0 formats:
`NEX-NSL-SKILL-EXECUTION-JOB`, `NEX-NSL-RUNTIME-RESULT` and
`NEX-NSL-EXECUTION-PROGRESS`. Oracle remains
`28a949ec96581cbdc52c8133527b23bb5b72ee0a`. No runner, process dispatch, worker,
progress sink/sequence orchestration or live business transport is introduced.
Those remain later R12 Slices.

## Ownership and public API

Integration composes existing Core exact values, credential detection, strict
JSON, canonical encoding and business temporal normalization with Runtime's
principal, policy, execution request and result models. Core and Runtime remain
independent of Integration. Only Core and Runtime become production dependencies;
all external package records and the exact Cargo.lock bytes are unchanged.
An architecture guard forbids Integration from reaching Source, Compiler or Replay.
The earlier R8 gate remains a development test; its README evidence is historical.

`SkillExecutionJob::from_bytes` strictly decodes and validates the exact schema,
then requires input bytes to equal its canonical re-encoding. Constructors and
`from_data` provide checked model boundaries; `to_data`/`to_bytes` return detached
copies of already admitted data. Job selectors/execution IDs are nonblank ASCII
up to 256 bytes; semantic hashes are lowercase SHA-256. Missing/extra fields,
unsupported formats/versions, duplicate JSON keys, invalid UTF-8, floating/nonfinite
numbers, noncanonical whitespace/escaping and changed role/scope order reject.
Array order is preserved; principal roles/scopes normalize to sorted sets and
reject duplicates. No missing field silently creates a default.

`VerifiedPrincipalContext` requires the existing verified, credential-safe Runtime
principal projection. It does not authenticate a claimed identity or manufacture
authority from a wire string. The host owns authenticated projection and current
authorization; existing Runtime execution/tool checks still apply.
`ExplicitDataHandlingPolicy` requires all three fields and existing classification
and positive integer retention rules. Job conversion preserves the exact principal
and policy in `ExecutionRequest`; the worker will supply that policy to its sinks.

`StructuredInputs` and `StructuredRuntimeContext` are distinct, detached contracts.
They retain native exact Int/Decimal/Money, null, Bool, String, Date/DateTime,
list and record values. Typed tags require exact fields; finite Decimal/Money and
valid currency/calendar/time normalization reuse Core. Business DateTime retains
naive/offset semantics; it is not an evidence UTC instant. Tag-shaped unknown
values reject, while `$type: null` remains an ordinary mapping as in Oracle.
`InputProvenance` admits only USER/CONTEXT/DEFAULT and must exactly cover the input
names, including the empty/empty case. Inputs, context, provenance and principal
use the existing Core credential rules.

`ProgressEvent` implements individual event wire validation: five states, sequence
1 through 1,000,000, terminal-only runtime status and FAILED-only error code.
Unknown runtime-status text is preserved when the Oracle permits it. Multi-event
sequence and post-terminal admission belong to R12-S04, not this codec.

`RuntimeResultEnvelope::new` accepts the existing typed Runtime result and encodes
its schema 1.0/1.1 body without reinterpreting business execution semantics.
The outer result schema stays 1.0. This is the Oracle's encoder contract; a new
public RuntimeResult decoder is not added. Public raw Runtime models retain their
existing construction rules; this boundary adds the approved output admission.

## Approved result-wide credential rejection

The frozen Result envelope checks the ExecutionResult instance and document size,
but does not screen outgoing data. Two independent Oracle archives reproduced
credential-form text in execution identity, error message and emitted values.
Actual NSL 0.1 and 0.2 READ→EMIT executions with a synthetic provider completed,
and their canonical envelopes contained the synthetic Bearer-form marker.
Normal input and progress boundaries rejected that same marker. No real secret
or live business provider was used.

The user approved preserving those observations while rejecting such Rust output.
The complete outgoing result is screened with the existing Core detector before
any public wire data or canonical byte buffer is returned. This includes
identities, diagnostic/check metadata, provenance, nested business values and
emitted field names in their semantic key/value projection. The encoded result
projection is also screened. No independent credential regex or new redaction
policy is introduced; Core's null/empty-string credential-key exception remains.

Failures are codeless typed `IntegrationError { kind: Credential, path }`, e.g.
`$.runtime_result.error.message` or
`$.runtime_result.outputs[0].fields[0].value.nested[0].password`.
Paths redact credential-bearing key text. Errors omit the rejected value and
backend exception chains. No substitute result value is serialized. Private,
detached admitted frames and no mutable getters prevent post-validation aliasing.
No production code writes stdout/stderr; the future runner must publish only a
successfully admitted envelope and map errors without echoing rejected data.

The corpus preserves 21 Oracle acceptance observations separately from Rust
rejection paths: four result identities, five error fields, five CHECK fields,
output scalar/nested values, emitted credential-key name, output provenance,
a credential-bearing nested key and both actual Python Runtime executions.
The two accepted null/empty credential-key controls preserve existing Core rules.
Current Python is unchanged; no separate Python security patch is included.

## Resource and canonical boundaries

The protocol's maximum document size is **8 MiB inclusive**, regardless of a
larger caller budget. `IntegrationLimits` additionally requires explicit JSON
byte/depth/node and decimal expansion work budgets. Host budgets may reject an
otherwise valid protocol document; they cannot raise the fixed protocol ceilings.
Structured values separately retain Oracle limits: root depth 0 through 32,
10,000 decoded nodes including the root, and 1 MiB UTF-8 per String value.
Typed wire depth is checked before tag decoding, then native value counts after
it, preserving the different cost of tagged scalars. Mapping keys are not nodes.

Raw JSON parsing is iterative and rejects over-budget input before schema
construction. Borrowed native output/value/type trees are checked before recursive
serializers; oversized names/text are checked before copies/path rendering.
Decimal expansion is capped and cumulative decoded/output value work is bounded.
Final exact canonical byte counting includes escaped text, keys and punctuation
before allocating the returned document buffer. This is a codec/work-budget
contract, not a process memory/CPU isolation guarantee for arbitrary host-owned
objects; process isolation and failure projection remain later R12 work.

## Differential and verification evidence

Run from the repository root with the pinned Rust environment and Python 3.12:

```sh
.venv/bin/python -I -B rust/tools/check_wire.py --output test/r12-s01-wire-report.json
```

The gate regenerates **368 observations** from two independent git archives,
requires identical bytes/SHA-256 and the committed fixture, then runs the native
Integration and documentation tests. The manifest binds corpus/generator and
immutable Oracle lock fingerprints. Explicit UTF-8/LF output and Git attributes
preserve exact evidence across Windows and Linux.

The corpus covers Job, Result, Progress, structured inputs/context, principal,
policy and provenance; valid canonical bytes/digests and negative admission;
8 MiB−1/exact/+1 documents; structured depth/node/string boundaries; Unicode,
exact typed values, all result statuses, body schemas 1.0/1.1, classifications,
completeness, approval/WRITE/verification/suspension fields; and the approved
result credential rejection. Result models are reconstructed with native typed
Runtime constructors before encoding. The four actual Runtime rows are **Python
Runtime observations projected into native result models**, not a claim that this
Slice adds a native worker/runner or exercises a live native READ transport.
Earlier R6/R9 runtime gates continue to test native execution separately.

Native boundaries additionally test explicit 0/1/exact host budgets, aggregate
Decimal/output work, malformed native temporal values, over-wide integers,
256 KiB stack/deep value and type rejection, immutable snapshots and safe errors.
The compile-fail test prevents direct mutation of the admitted Result frame.
There are no live WRITE calls or provider execution APIs in this Slice.

## Traceability

| Requirement | Status / Slice | Verification ID and evidence |
|---|---|---|
| NSL-RUST-INT-001 / 003 | IMPLEMENTED; R12-S01 | `R12-S01-JOB`: strict exact schema, canonical bytes, frozen observations, normalized sets and negative wire controls |
| NSL-RUST-INT-002 / RUN-016 | IMPLEMENTED at Result wire; R12-S01 | `R12-S01-RESULT`: existing native Result schema 1.0/1.1 models, full canonical hashes, extension/status/value corpus |
| NSL-RUST-INT-004 | IMPLEMENTED; R12-S01 | `R12-S01-LIMITS`: document MAX−1/MAX/MAX+1, structured and explicit host budgets, native preflight |
| NSL-RUST-INT-005 | IMPLEMENTED projection; R12-S01 | `R12-S01-PRINCIPAL`: verified state, actor/tenant/roles/scopes/auth reference checks, exact Runtime request projection; host authentication remains external |
| NSL-RUST-INT-006 | IMPLEMENTED policy wire; R12-S01 | `R12-S01-POLICY`: explicit fields/classification/positive integer retention, exact Runtime request policy; worker/sink wiring remains R12-S04 |
| NSL-RUST-INT-007 | IMPLEMENTED; R12-S01 | `R12-S01-PROVENANCE`: all sources, exact cover and empty/missing/extra/credential boundaries |
| NSL-RUST-INT-011 / RUN-018 / ERR-001 | IMPLEMENTED at Result wire with approved difference; R12-S01 | `R12-S01-RESULT-SAFETY`: 21 original acceptances, typed safe-path rejection before bytes, semantic field projection and immutable frame; runner stdout/stderr enforcement remains R12-S02 |
| NSL-RUST-INT-015 | PARTIAL; event codec R12-S01 | `R12-S01-PROGRESS`: exact event bytes and per-event terminal rules; stream sequencing/sinks remain R12-S04 |
| NSL-RUST-BUILD-007 / 008 / 011 | VERIFIED layering; R12-S01 | `R12-S01-ARCH`: only existing Core/Runtime production dependencies; indirect forbidden-edge regression tests |

See [wire manifest](tests/fixtures/wire-manifest.json),
[Oracle tests](tests/wire_oracle.rs), [boundary tests](tests/wire_boundaries.rs),
[dependency review](wire-dependency-review.json) and
[quality/coverage evidence](wire-verification.json).

## Local quality measurements

Rust 1.99.1 passes 405 native tests, seven compile-fail documentation tests,
24 tooling tests, locked metadata, architecture guard, fmt and Clippy. The one
required local Python quality invocation passes 2,391 tests. The existing R11
exit gate and 145-case live cross-language crypto gate also pass unchanged.

| Scope | Statement | Branch |
|---|---:|---:|
| Rust workspace | 98.81% (20,686 / 20,935) | 98.08% (2,860 / 2,916) |
| Python local quality gate | 99.28% | 98.11% |

Rust statement remains the existing LLVM executable-line proxy, not a native
statement counter. The scope includes `crates/**/src/**` and existing inline unit
tests, using pinned `nightly-2026-11-15`; no new exclusions are added. Statement
remains 0.19 percentage points below the Python 99.00% threshold. Rust CI does not
currently impose that threshold.

Ordinary LLVM summary export succeeds. Its pre-existing mapping warning repeats
117 times across linked binaries (111 before the two new Integration test
binaries): three external zip/hashbrown functions, zero workspace-named records.
The optional diagnostic dump exits -11; it supplies no metric data. Exact counters
and diagnostic scope are recorded in the verification ledger. Final CI results
are tied to the final source commit, not copied from the previous Slice.
