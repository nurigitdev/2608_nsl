# R13-S06 semantic parity candidate freeze

The [parity lock](../baseline/rust-parity-lock.json) freezes the native NSL
v0.2.1 semantic parity candidate against Python Oracle
`28a949ec96581cbdc52c8133527b23bb5b72ee0a` and runtime bundle source
`8352c9eefd89d28ca242198fc2d14316a342b5fd` (tree
`dd7653766cf3f7ade750cc3369aa8d91ca55e679`). The Oracle lock, wheel,
Cargo.lock, compatibility corpus, qualified snapshots, manifests, binaries,
transport TARs and GitHub artifact ZIPs retain their original SHA-256 identities.

The source's original Linux/Windows qualification and bundle evidence is stored
in [the R13-S05 records](../bundles/8352c9eefd89d28ca242198fc2d14316a342b5fd/ci-evidence.json).
Those records were added in the separate evidence commit
`8738b34be00913bc8b607e1ad7113e283d02c5b5`. Fresh R13-S06 validation uses
that commit: its difference from the bundle source contains only the 13 bundle
record files. The checker admits only freeze/bundle metadata changes thereafter,
and the existing release validator checks all 768 frozen qualification inputs.
This avoids rebuilding or relabelling either original bundle.

[Revalidation observations](revalidation.json) preserve the exact run, attempt,
job, step, raw job-log digest and extracted differential/security/release reports.
The fresh qualified coverage report is bound by its report and artifact digests.
The checker pins the observations' raw SHA-256, recomputes the lock, and can
compare them directly with GitHub. A successful summary alone cannot replace
the exact source, artifact, individual gates or coverage producer inputs.

| Verification ID | Evidence required on Linux and Windows | Status / Slice |
| --- | --- | --- |
| GATE-R01 | Original all-green Python Oracle quality on both OSes; wheel build/verification on Windows | PASS / R13-S06 |
| GATE-R02 | Workspace tests, formatting, Clippy and architecture guard | PASS / R13-S06 |
| GATE-R03 | Deterministic Core/Money properties and bounded campaigns | PASS / R13-S06 |
| GATE-R04 | R13 full Compiler differential corpus | PASS / R13-S06 |
| GATE-R05 | Canonical NSO byte equality and workspace regressions | PASS / R13-S06 |
| GATE-R06 | Compiler/Runtime required hash equality | PASS / R13-S06 |
| GATE-R07 | Full Runtime READ/CHECK/EMIT differential corpus | PASS / R13-S06 |
| GATE-R08 | Approval/Checkpoint differential corpus | PASS / R13-S06 |
| GATE-R09 | Idempotency differential corpus | PASS / R13-S06 |
| GATE-R10 | Controlled WRITE differential and security/fault gates | PASS / R13-S06 |
| GATE-R11 | Unknown commit differential and security/fault gates | PASS / R13-S06 |
| GATE-R12 | Post-write differential and security/fault gates | PASS / R13-S06 |
| GATE-R13 | Package/Trust and live cross-language cryptography | PASS / R13-S06 |
| GATE-R14 | Audit/Replay exit and Runtime gates; live replay WRITE calls = 0 | PASS / R13-S06 |
| GATE-R15 | Runner, process deadline, Worker/progress and bridge exit gates | PASS / R13-S06 |
| GATE-R16 | Qualified coverage, properties/fuzz, fmt/Clippy, dependencies/advisories/unsafe controls | PASS / R13-S06 |

The three frozen qualified snapshots and their unchanged comparison programs
define the previously approved Oracle differences and collection rules. R13-S06
adds no semantic exception, denominator exclusion or threshold waiver. The lock
preserves NSL 0.1/0.2, IR 1.0/1.1 and `NSL-0.2-STRICT` identity.

Rust statement coverage is **99.00%** (22,532 / 22,759 executable lines, the
approved Linux LLVM statement proxy); branch coverage is **98.03%**
(3,084 / 3,146). LLVM warnings are **0**. Both stable hosts validate identical
portable measured inputs; these percentages are not a separate native Windows
coverage measurement. The unrounded 99% / 98% thresholds remain enforced.
The local authoritative Python quality invocation ran once: 2,391 tests,
statement **99.28%**, branch **98.11%**.

Run from the repository root with Python 3.12 and the full Git history:

```text
python -I -B -m unittest discover -s rust-transition/parity/tests -v
python -I -B rust-transition/parity/check_lock.py
python -I -B rust-transition/parity/check_lock.py --live-github --artifacts
```

The last command requires an authenticated `gh` with repository Actions read
access. It checks the pinned run attempts and log/report bytes, downloads the
original artifact ZIPs, verifies their inventories and all nested digests, and
executes the original bundle for the current OS. The Linux bundle retains the
approved glibc 2.31 baseline and Ubuntu 20.04 smoke evidence. The READ mock smoke
compares exact Result bytes and makes no live WRITE call. GitHub artifacts/logs
have finite retention; missing, expired or changed remote evidence fails live
verification instead of silently substituting a rebuilt artifact.

The `NSL Rust Parity Freeze` workflow executes these checks on Linux and Windows.
The lock validation has negative controls for wrong sources/digests/versions,
missing or failed OS gates/reports, detached logs, pending CI, malformed JSON,
coverage boundaries and unfinalized evidence.

| Requirement IDs | R13-S06 traceability status | Verification / evidence |
| --- | --- | --- |
| NSL-RUST-BASE-002, NSL-RUST-BASE-003 | VERIFIED for candidate freeze | Exact Oracle/source/tree/version/lock identity; freeze integrity tests |
| NSL-RUST-BASE-004 | VERIFIED for candidate freeze | GATE-R01, fresh Python Linux/Windows quality; Windows wheel job |
| NSL-RUST-BASE-005 | VERIFIED for candidate freeze | Metadata-only source equivalence; original snapshot and comparison hashes |
| NSL-RUST-GOAL-002, NSL-RUST-GOAL-003 | VERIFIED within frozen corpus scope | GATE-R04 through R09; full Compiler/Runtime reports |
| NSL-RUST-GOAL-004 | VERIFIED within frozen security/fault scope | GATE-R10 through R14; no-live-replay-WRITE and fault assertions |
| NSL-RUST-GOAL-005 | PRESERVED | Oracle remains fixed; Python retirement is false |
| NSL-RUST-ART-001, NSL-RUST-ART-003, NSL-RUST-ART-007 | VERIFIED for the two locked bundles | Original manifests, source/build/dependency and corpus digests, artifact execution |

R13-GATE is **PASS** and the native semantic parity candidate is **FROZEN**.
R14 Platform shadow admission has not started. Production Primary designation,
Platform E2E acceptance and Python retirement are subsequent milestones.
