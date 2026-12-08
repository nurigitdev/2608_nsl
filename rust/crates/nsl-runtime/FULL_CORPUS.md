# R13-S02 — Runtime Full Corpus

`tools/check_runtime.py` composes the existing Runtime, WRITE, Trust,
Audit/Replay and Integration corpora into one fail-closed gate. The Oracle is
still **28a949ec96581cbdc52c8133527b23bb5b72ee0a**. The original corpora,
generators, Oracle lock, dependencies and Cargo.lock remain unchanged. One
explicitly approved Checkpoint decoder correction is isolated in bounded commit
`018c645c0f309a835818461665a1037e74130eee`, before this gate rerun. The compiler
prerequisite retains the separate R13-S01 parity gate.
The approved POSIX-label collector is separately committed as
`5cc962aeb789a124076c73d4c44f99b12c82bde1`; it adds no Runtime behavior.
The approved synthetic-ZIP collectors are separately committed as
`91d3f3e7620972f99892035cee9a6aeafdbd40e1`, with zero additional Runtime changes.
Bounded fixture completion `2a674ceeb3eca86ad2371f93013832e1326d95a5` also
preserves the original malformed member names against native sanitization.
Package fixture construction is module-qualified to prevent the original
wildcard import from overwriting the fixed constructor binding. Regression
guards check all five constructor and five append call sites. Fixture-local
Windows-constructor probes exercise 17 Trust and 213 Package factory calls and
still reproduce the entire original outputs with unchanged stdlib identity.

## Corpus and native execution

The gate regenerates **84 outputs** in each of **two independent Git archives**
of the commit/tree validated against `python-oracle-lock.json`. Existing
scripts run in fresh `python -I -B -X utf8` children. UTF-8 file I/O and UTF-8/LF
stdout are explicit on Linux and Windows. There is no post-generation byte
normalization or patched generator result. Python is pinned to the original
Oracle CI versions: CPython **3.12.16 on Linux / 3.12.10 on Windows**, Unicode
15.0. The gate checks the version and actual strict Base64 behavior before
generation and reports its environment identity. Other Python patch versions
fail closed rather than silently changing observations.

| Owner | Outputs | Existing evidence |
| --- | ---: | --- |
| Runtime | 37 | Models/context/guards, tools/timeouts, expressions, READ/CHECK/FOREACH/EMIT, full engine, approvals, checkpoint/suspension/resume, complete Controlled WRITE |
| WRITE | 29 | Intent/payload identity, metadata limits, idempotency/reservation/guard, durable request/outcome records, invocation/cancellation faults and verification |
| Trust | 2 | Verified package/Skill artifact and current execution preflight |
| Audit | 2 | Canonical Audit chains and protected Snapshot identity/atomicity |
| Replay | 3 | READ recording/replay, recorded WRITE, combined Runtime Audit/Replay gate |
| Integration | 6 | Controlled WRITE component gate, Job/Result/Progress wire and process classification |
| CLI | 3 | One-job runner, Worker/progress and default-off synthetic WRITE process scenario |
| Package | 2 | NSP admission and original Ed25519 observations used by trust |

One of the 84 outputs is the **existing deterministic R9 inventory manifest**,
which hashes original evidence rather than producing a new Oracle observation.
The other 83 outputs carry original models, observations or artifact bytes.
Original native tests remain the semantic comparators. Row totals overlap
component/end-to-end scenarios; 84 is a file count, not a unique-program count.

All targets of `nsl-runtime`, `nsl-write`, `nsl-trust`, `nsl-audit`, `nsl-replay`,
`nsl-integration`, `nsl-cli` and `nsl-package` run with locked dependencies and
`--all-features`, including the approved `bridge-smoke` host: **312 native test
functions**. This includes their existing robust boundaries and bounded fault/
fuzz tests. It adds no new live business provider or security campaign.

| Required family | Integrated comparison |
| --- | --- |
| NSL 0.1 compatibility / NSL 0.2 READ-CHECK-EMIT | Original values/status/semantic views, strict Bool/Partial/Unknown behavior, immutable scopes, resources, provider arguments/results and protected failures |
| Approval / checkpoint-resume | Integer-only summaries, payload/intent/TTL, wire integrity and state, retry ordering, current principal, claim identity/version and release/consume |
| Idempotency / Controlled WRITE | Stable keys, retention, policy/preconditions, reservation disposition, WRITE_REQUESTED before provider, record/receipt/hash bindings and outcome persistence |
| Commit uncertainty / verification | Explicit cancellation and cleanup, preserved returned outcomes, no commit inference or automatic WRITE retry, original contract and observation freshness |
| Trust / Audit / Replay | Signed artifact binding/preflight, canonical evidence identity, protected Snapshot and correlation, protocol/remainder rejection, first-error preservation, live WRITE zero |
| Integration | Exact wire/progress/Job bindings, one-job process boundary, inclusive limits, full-lifecycle deadlines and real Python-to-Rust smoke |

The existing **83-case Controlled WRITE gate** retains all 13 comparison axes
and its previous 77 exact / 6 approved exception scenarios. The new gate also
checks unique scenarios and the exact category inventory: direct 23 / timeout
30 / cancel 30; created 80 / reused 1 / pending 1 / conflict 1; verified 79 /
failed 2 / unknown 2. Every original `automatic_retry_allowed` field is the
boolean **false**. The native comparator checks actual port events, returned
outcomes, journal/record hashes, resource and final result evidence. A transport
failure is never used to infer a WRITE commit or retry.

## Frozen inputs and previous differences

The historical `full-corpus-baseline.json` fingerprints **707 existing files**: native source,
comparators/helpers, old generators/corpora, trust/evidence/dependency manifests,
compatibility/example inputs, toolchain/lock and the existing verification tools.
It remains unchanged, as do the later 710-file
`full-corpus-cpython312-ci-baseline.json` and 714-file
`full-corpus-portable-baseline.json`. The current additive
`full-corpus-zip-portable-baseline.json` fingerprints **720 files**, including
all three previous manifests, environment evidence and approved collectors/tests.
Only two historical input hashes may
change: the decoder and its native comparison/boundary test, both in the bounded
fix commit. Its exact 12 families, 84 steps, output identities, Controlled WRITE inventory
and prior-rule registry must match. Missing, extra, duplicated or changed inputs
cannot become PASS. The current complete output inventory SHA-256 is
`d9b4052ecf7578eace88455bd5bff00fafd7b87ce1b5f50742250cbe43ac5425`,
also recorded in `full-corpus-zip-portable-verification.json`. The historical
inventories and verification files remain unchanged.

The original R6–R12 observations are unchanged. Existing native differences stay
in their original component ledgers, exception files and assertion code, all
fingerprinted together. The registry identifies their prior Slice, including
recursive admission and summary errors, stronger principal/contract/binding
checks, integer-only protected metadata, reservation disposition, verification
freshness/terminal state, replay recording/first-error rules, strict weak-key and
expiry-overflow handling, and the approved process/Worker/host boundaries.
No exception field in the new manifest can broaden those rules. The original
native tests remain responsible for exact divergence paths and effect counts.
**New approved historical differences: 1. Unapproved differences: 0.**
There are also two separately registered collection rules for fixture file labels
and synthetic ZIP metadata; they add zero Runtime semantic differences.

### Approved Checkpoint environment correction

The historical CPython 3.12.3 observation accepts `TWFu==`. The original Oracle
CI's CPython 3.12.10/3.12.16 rejects padding after a complete quartet. The user
approved matching those original CI environments. Rust now rejects that case
with its existing codeless `Invalid` error at `$.state_payload`; canonical
encodings, hashes, resource limits and `Zh==` pad-bit alias behavior are retained.

`checkpoint-base64-environments.json` records both environments, original CI
identity, source/provenance and exact hashes. The new
`tests/fixtures/checkpoints-wire-cpython312-ci.tsv` is actual unmodified-generator
output from the frozen Oracle on an independently built official CPython 3.12.10.
Its SHA-256 `11bc8f5390d70de25b7993f85cb46c57dca04cebe5c9c5806230f1eb517f8631`
matches both CI observations. The original 24-row table remains unchanged at
`f6edbe1853d756598792e57d0874c12e10290f4aa16885491865bc120a93d5d3`.
The gate proves the two full tables differ only in the `TWFu==` result column;
every other byte/field is compared without a waiver. Native tests check both
tables plus empty/partial/full/repeated quartets and extra-padding boundaries.

### Approved portable WRITE fixture labels

The original `generate_write_intents.py` uses native `str(Path)` for column-zero
file labels in its six `goldens` rows. Replacing only those labels in memory
with Windows separators reproduces the actual Windows CI SHA-256
`d0f34aa82d492c29cadbc1c2aabfae69512303a53370b462a2fed603a67bb005`.
The approved separate `collect_write_goldens_posix.py` emits POSIX labels at
source and reuses the original frozen-Oracle helpers for every model, canonical
input/result byte and payload/write-intent hash. Captured stdout is never
rewritten; backslashes inside values are unchanged.

The original generator/corpus remain unchanged. Both platforms must produce the
original full bytes at SHA-256
`91d490ad7fb907ccacbfe1e9905a64da08fcff487f7309298d4964504277cb1a`.
`nsl-write/golden-path-environments.json` records the environments, exact six
labels and proof; `approved_collection_rules` cannot accept extra exceptions.
The gate validates the old generator/corpus hashes, collector identity and
path-label-only evidence before generation. Unit tests cover both path flavours,
Unicode, invalid roots, candidate ordering and unchanged nested values.

### Approved synthetic ZIP fixture metadata

The original Trust tamper fixture uses default `ZipInfo.create_system`: Unix 3
on Linux, FAT 0 on Windows. Changing only the creator OS bytes of 17 central
directory entries in six wire values reproduces the exact Windows CI SHA-256
`89937a99f0efa0acc66a481d16016131be6b7686cc64ecf417c961ddf6d144fe`.
Original Trust observations remain unchanged at
`f94287a9856e95edc1bed4371bef6aeebda4c45bd24a46961589db173859325c`.
Package fixture construction has the same native default, including its append
helper and implicit ZIP64 member creation.

The user approved separate static Trust/Package collectors which explicitly set
creator OS 3 only in fixture construction, reproducing the historical corpus.
The Oracle production builder already sets 3 and remains untouched. The standard
library class is never globally patched. The source guard verifies that each
collector's vectors, model calls and expected-result logic are identical to the
original generator except the exact approved fixture-construction substitutions.
No generated stdout or archive bytes are normalized after execution.

`nsl-package/synthetic-zip-environments.json` preserves provenance, hashes and
the exact metadata-only Windows proof. The full Trust 106-row and Package
160-row generated outputs must match their old complete bytes/SHA-256. Tests
simulate native constructor defaults 0/3 through a fixture-local dependency,
check identical bytes and unchanged stdlib class identity, and preserve Unicode,
binary data, timestamps, modes, compression, append-prefix behavior and errors.
The fixture factory preserves original Linux raw member names (including the
intentionally invalid backslash case) and existing NUL truncation; native Windows
sanitization must not change the actual verifier input. The Oracle's path checks
remain unchanged. Full fixture-local probes with simulated Windows constructor
defaults/sanitization reproduce both complete original corpora without changing
the standard-library class or Oracle globals.
The gate verifies both source guards, original corpus/generator hashes and the
six-row/17-byte proof before generating either output.

A future intentional fix needs its separate bounded commit and reviewed gate
evidence. This tool has no baseline-write or automatic waiver option. The new
unit tests exercise missing/extra/duplicate inventories, hash boundaries, changed
mode/retry, two independent archives, exact bytes, native failure propagation,
malformed/unsafe prerequisite evidence, original environment identity and the
single approved result-column delta and the two approved collection rules.

## Required real-integration evidence

The new gate requires seven fresh pipeline reports, all PASS for the same
Oracle and Cargo lock, with exact corpus identity/counts:

* R13-S01 Compiler Full Corpus (29 outputs; no unapproved difference).
* R11-S05 Audit/Replay exit (49 observations and all six comparison criteria).
* R12-S01 wire (368), R12-S02 runner (31), R12-S03 process (56), R12-S04 Worker (69).
* R12-S05 actual Python/Rust bridge and R12 exit (7 exact Result byte matches,
  synthetic provider exactly once, live WRITE and automatic WRITE retry zero).

A missing report, wrong version/lock/corpus, reduced case count, missing comparison,
boolean substituted for a numeric effect counter, live WRITE or retry blocks
completion. Native ExecutionResult/semantic and evidence comparisons remain
separate from process framing; a Runtime CHECK failure may still be a correctly
received Result. The gate does not relabel a transport error as a Runtime result.

Generate the existing prerequisite reports first, then run from the repository
root with pinned Rust 1.99.1 and CPython 3.12.10 or 3.12.16 (with the frozen
fixture dependencies installed):

```bash
python3.12 -I -B rust/tools/check_runtime.py --output test/r13-s02-runtime-report.json
```

`--prior-reports` selects an alternate report directory; `--oracle-repository`
selects the repository containing the locked commit. CI executes this same gate
on Linux and Windows after its existing component/process/bridge steps. Relevant
checkout inputs have explicit LF attributes; binary artifact bytes keep their
original attributes. No existing corpus is rewritten for host defaults.

Current local evidence is in `full-corpus-zip-portable-verification.json`.
The existing project `.venv` remains CPython 3.12.3; the full-corpus rerun used
the separately built 3.12.10 interpreter, without replacing that environment or
changing the Oracle. The Slice's one local Python quality invocation is retained;
no Python production code changed in these corrections. The collector continuation
changes no Rust source/build inputs (316 identities checked); its recorded native
coverage measurement remains valid with the same scope. The full Runtime native
suite is rerun locally, and final CI reruns the entire workspace on both hosts.
Statement coverage remains the LLVM executable-line proxy over resolved
`crates/**/src/**`, and branches use native LLVM counters; inline units and the
optional smoke feature are included, with no new exclusions. This closes the
Runtime parity Slice, not the later R13 security/fault, release-coverage or
Runtime bundle-freeze gates.

## Traceability

| Requirement | R13-S02 status | Verification ID / evidence |
| --- | --- | --- |
| NSL-RUST-RUN-001–018 | VERIFIED existing corpus scope | R13-S02-RUNTIME: unchanged execution comparators, full engine, protected errors, resource/type/scoping boundaries and architecture guard |
| NSL-RUST-DIFF-005–010 | VERIFIED Runtime/evidence scope | R13-S02-PARITY: original semantic results, CHECK/resources, WRITE identities/outcomes, Audit/Replay and all prior differences |
| NSL-RUST-CORPUS-003–007 | VERIFIED Runtime scope | R13-S02-INVENTORY: original 707/710/714-file snapshots retained; additive 720-file snapshot, 84 outputs twice, exact approved rule registry |
| NSL-RUST-RUN-001–018 / NSL-RUST-DIFF-005–010 | VERIFIED bounded correction | R13-S02-CHECKPOINT-BASE64-ENV: original CI environment, exact one-row historical delta, native rejection and boundary tests |
| NSL-RUST-CORPUS-003–007 / NSL-RUST-DIFF-005–010 | VERIFIED collection contract | R13-S02-WRITE-GOLDEN-POSIX: original generator/corpus retained; separate collector and exact old bytes on both hosts |
| NSL-RUST-CORPUS-003–007 / NSL-RUST-DIFF-005–010 | VERIFIED collection contract | R13-S02-SYNTHETIC-ZIP-UNIX: explicit fixture-only creator OS, exact original Trust/Package bytes, source guards and unchanged Oracle/stdlib |
| Existing Approval/Checkpoint/Idempotency/WRITE/Trust/Audit/Replay/Integration requirements | Prior implementation evidence retained and reverified | R13-S02-COMPONENTS: unchanged component ledgers/comparators plus seven prerequisite reports |
