# R13-S04 internal test qualification decision

**Approved by the user; implementation in progress.** The current qualification
contract is recorded in [TEST_QUALIFICATION.md](TEST_QUALIFICATION.md). The
measurements below preserve the evidence presented before that approval.

The approved coverage collector is implemented. Its native calibration and
failure controls pass, including exact five-line/two-branch observations,
freshness and executable ownership, actual LLVM hash-mismatch warnings, empty
mappings and equality with native per-file summaries. Collection no longer
waives LLVM diagnostics.

The measured production scope retains exactly **22,759 executable-line proxy
counters and 3,146 native branch counters**. The fresh measured source snapshot
currently reaches **22,449 / 22,759 (98.64%)** and **3,057 / 3,146 (97.17%)**,
with **zero LLVM warnings**. The 99%/98% gate is FAIL, requiring at least 83 more
line and 27 more branch counters on this denominator. The complete measurement
and its exact producer inputs are recorded in
`../target/r13-s04-isolated-coverage-5/report.json`. Its exact producer inputs
match the current source files, including the formatted qualification harness.
The measurement method is qualified; the release coverage threshold is not.

All 757 native test functions in that measurement pass: 444 original workspace
tests and 313 qualification tests (including explicitly composed original
public-boundary suites). These are function executions, not unique adversarial
input counts. Two seeded campaigns independently replay 49,152 input/mode entries
per pass with exact transcript hashes. The single local Python quality command
passes 2,391 tests at 99.28% statement / 98.11% branch.

## Why another decision is needed

Some remaining failure paths belong to private decoder/state/admission helpers.
For example, typed NSO model projection follows strict schema admission;
post-approval orchestration receives a sealed, claim-validated handoff. The public
consumer cannot directly inject malformed private intermediate states into those
helpers. Internal negative unit tests can verify their fail-closed behavior
without widening production APIs or bypassing public admission.

The original Compiler/Runtime/Security snapshots fingerprint Rust source as well
as test files. Representative pinned paths include:

- `rust/crates/nsl-ir/src/codec/decode.rs`
- `rust/crates/nsl-runtime/src/engine/controlled/flow.rs`
- `rust/crates/nsl-runtime/src/checkpoint/state.rs`

Appending a `#[cfg(test)]` unit-test module changes a pinned source hash. Doing
that without an explicitly qualified source revision would make existing gates
fail. Rewriting the original snapshots or accepting arbitrary hash drift is not
part of the recommendation.

## Recommended qualified change

1. Preserve Oracle `28a949e`, original corpora, generators, comparison/exception
   rules, original source snapshots and historical coverage reports.
2. Add focused, test-only internal negative/boundary tests. Keep existing
   production code and old test bodies unchanged; prefer append-only
   `#[cfg(test)]` modules and record every exact base/current source digest.
3. Add separate R13-S04 qualified source snapshots and a reviewed test-change
   addendum. Bind the qualified snapshots to the immutable originals and verify
   the permitted source changes explicitly. Every old test must remain present.
4. Make CI select that qualified source revision explicitly, retaining complete
   original Oracle regeneration and byte/hash comparisons. Do not introduce a
   generic baseline-write or arbitrary-waiver option.
5. Keep the source metric scope, native aggregation, denominator protection and
   99%/98% thresholds. Stop if production behavior or an Oracle difference would
   need to change.

At the time of the proposal, no implementation/source snapshot/CI change had
been made. Approved test-only suffixes and explicit CI qualification wiring are
now being implemented; the original snapshots remain unchanged. R13-S05 has
not started.
