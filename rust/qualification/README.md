# R13-S04 release qualification work

Local R13-S04 release admission is **PASS**. Remote evidence is recorded per
evaluated commit in the [Rust workflow](https://github.com/nurigitdev/2608_nsl/actions/workflows/nsl-rust-quality.yml)
and [Python workflow](https://github.com/nurigitdev/2608_nsl/actions/workflows/nsl-quality.yml).
See [TEST_QUALIFICATION.md](TEST_QUALIFICATION.md) for explicit qualification and
original-byte preservation checks. R13-S05 has not started.

The additive test workspace preserves the original Oracle `28a949e`, production
function bodies and all preceding corpus/source snapshots. It contains deterministic
property tests, real CLI and checkpoint boundaries, archive/canonical expansion
limits, current WRITE binding rejection before policy, and composed original
public-boundary tests. The complete unchanged production workspace still runs
independently.

- [Coverage measurement contract](COVERAGE_CONTRACT.md): per-executable owned
  profiles and native LLVM definition-group summaries, with no warnings waived,
  no denominator reduction and unchanged 99%/98% thresholds.
- [Initial measurement investigation](COVERAGE_MEASUREMENT_ISSUE.md): historical
  mixed-profile evidence is retained; isolation was subsequently approved.
- [Dependency and unsafe review](DEPENDENCY_REVIEW.md): the exact existing 55
  external packages/features, a pinned RustSec review and compiler controls.

The bounded Source campaign uses eight seeds and 1,024 rounds, exercising 32,768
input/mode/version entries per pass. The NSO/package campaign exercises 16,384
entries per pass. Each restarts from its seeds and asserts its entire transcript
matches a second pass, including positive canonicalization/trust controls. These
are input executions, not a unique-input or exhaustive-fuzz claim.

The project's one local Python quality command has already been used for this
Slice: 2,391 tests, statement 99.28%, branch 98.11%. Do not rerun pytest during
continuation. Continue native/tool verification as needed.

The qualified Rust measurement is **22,532 / 22,759 = 99.00%** statement
(LLVM executable-line proxy) and **3,084 / 3,146 = 98.03%** branch, with zero LLVM
warnings. Integer thresholds pass before rounding. The scope/denominator floor,
native max-then-sum aggregation and 99%/98% requirements are unchanged.

Rust 1.99.1 passes 471 workspace tests, 330 qualification test executions and
10 doc tests, plus fmt and Clippy with warnings denied. Original public suites
are intentionally composed in some test binaries; these execution counts are
not unique adversarial case counts. The 86 original tool tests and 26 collector,
snapshot, dependency and release-admission tests pass. The 29 Compiler, 84
Runtime and 47 Security Oracle outputs each reproduce from two fresh archives;
the live crypto gate checks 145 cases with its four existing approved differences.

`release-baseline.json` pins the complete native/qualification source and test
inventory. `release_gate.py` rejects stale, missing or reduced coverage, changed
inputs, insufficient integer counters and incomplete dependency/Oracle evidence.
The GitHub workflow collects qualified coverage on Linux and revalidates its
exact portable inputs in both stable Linux and Windows jobs. It does not claim
a separate Windows instrumentation measurement.

The approved Windows supply-chain correction reads the pinned RustSec Git tree
and blobs directly. Git-backed tests verify identical records and hashes with LF
and CRLF checkouts, while preserving strict commit, identity and envelope checks;
see [the dependency review](DEPENDENCY_REVIEW.md). No native source, coverage
producer input, original snapshot, Oracle or dependency pin changes for this fix.
