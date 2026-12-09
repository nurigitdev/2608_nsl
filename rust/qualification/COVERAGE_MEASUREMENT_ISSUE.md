# R13-S04 coverage collection decision

Historical status: the initial measurement decision was approved by the user.
The implemented isolated collector is documented in `COVERAGE_CONTRACT.md`.
The Slice remains incomplete, uncommitted and unpushed; the subsequent internal
test/source-snapshot decision is in `RUST_TEST_SNAPSHOT_PROPOSAL.md`.

## Observations on 2026-12-09

- Base commit: `9a894049c55c2b00bd62e850a200207604c45cd5`.
- Oracle remains `28a949ec96581cbdc52c8133527b23bb5b72ee0a`.
- The original Compiler, Runtime and Security gate snapshots validate exactly.
  No production Rust/Python source, original corpus, source manifest, workspace
  manifest/lock, or previous CI workflow has been changed.
- The additive test-only consumer in this directory has the same 55 external
  package versions, registry sources and checksums as the production lock.
- The nine new native tests pass: three deterministic property tests, two
  checkpoint boundaries, two CLI boundaries and two expanded campaigns.
- The Source campaign executes 32,768 input/mode/version entries per pass;
  NSO/package executes 16,384. Both independently restart their eight fixed
  seeds for a second pass and assert identical complete outcome transcripts.
  These are execution entries, not a unique-input count.

| Campaign | Accepted | Rejected | SHA-256 per pass |
| --- | ---: | ---: | --- |
| Source | 2,914 | 29,854 | `ecf297213bbc5f828119a05a510e6e74fd751e57796503caf38baa14399c542d` |
| NSO/package | 947 | 15,437 | `29d46e78821cb7fdd50a9c336b3c16a7985f3f61fe1f24b63d3dc022f6ca0eaf` |

## Issue requiring a decision

The previous multi-object LLVM export warned:

```text
warning: 150 functions have mismatched data
```

A probe combining those unchanged test profiles and the separately built public
API qualification harness warned:

```text
warning: 159 functions have mismatched data
```

The probe returned exit status zero. Its 98.63% executable-line proxy and 97.39%
branch result therefore cannot serve as a new release qualification: this is a
diagnostic probe that reused historical profiles, not the final fresh campaign.
The mismatch warning does not itself prove that all previously reported counts
were wrong. It does require a reviewed treatment before declaring the R13-S04
coverage threshold satisfied. No warning is suppressed here.

Evidence is in `/tmp/nsl-r13-s03-coverage.log`,
`/tmp/nsl-r13-s04-probe.log`, `/tmp/nsl-r13-s04-probe.py` and the profile directory
referenced by `/tmp/nsl-r12-s04-coverage-path`. The Source/NSO/package transcripts
and boundary results are in `/tmp/nsl-r13-s04-qualification-tests.log`,
`/tmp/nsl-r13-s04-property-host.log` and the probe's native-test logs.

## Recommended next step

Keep the Oracle, corpora, prior snapshots and coverage reports immutable. Qualify
a new collector that isolates fresh profiles by executable/build identity and
validates profile/object ownership before aggregation. Exercise the collector on
small known line/branch fixtures, including missing/stale/mismatched-profile
negative controls, and explicitly verify how instantiations combine. Record the
new measurement contract and its difference from the historical collector.

Retain the existing production source scope, executable-line proxy terminology,
native branch counters, inline-unit inclusion, and 99%/98% thresholds. Add no
exclusions and remove no denominator. If a different aggregation definition or
production code change proves necessary, stop for a separate decision.

Only after that measurement is qualified should this Slice finish the quality,
unsafe, property/fuzz, dependency and Linux/Windows CI release gates. The single
local Python pytest quality invocation has not yet been used for R13-S04.
