# R13-S04 approved test-source qualification

The user approved preserving the original source snapshots and adding separate
qualified snapshots after reviewing the 98.64% / 97.17% isolated measurement.
This approval does not change the Oracle, corpus bytes, comparison rules,
coverage scope, aggregation, denominator floor or 99% / 98% release thresholds.

`snapshots/addendum.json` binds all six original baseline JSON files, every
append-only source delta, the added private test files, reviewed orchestration
wiring and the three qualified snapshots. `snapshots.py` pins the addendum's
SHA-256 and verifies every original source byte, including old inline tests,
is still the exact prefix of the qualified file. The suffix starts with
`#[cfg(test)]`; its complete reviewed bytes are pinned separately. Existing
production functions and old test bodies are unchanged. The new test bodies
follow the repository's existing `tests/internal/` convention. Every file in
`rust/crates/*/src/**/*.rs` remains in the same coverage scope; there is no new
file/line/branch suppression.

The separate Compiler/Runtime/Security snapshots retain all original metadata,
generators, outputs, comparison policies and selected security assertions.
Their file inventories are 301 / 731 / 738, against the unchanged originals'
299 / 720 / 727. Every original security test name remains in its target's
listing. Whole-workspace execution also retains every original test.

CI explicitly calls `run_gate.py GATE --r13-s04-test-qualification`. The original
gate entry points retain their original source snapshot defaults. The Runtime
historical environment proof checks the verified original prefix for approved
test-only additions; the current qualified manifest separately checks each
whole current file. The historical two-file Base64 environment change and its
single observed result-column difference are still checked exactly.

The historical Compiler report remains admissible as a Runtime prerequisite for
its unchanged corpus. The Security gate and release gate require the fresh
qualified Compiler/Runtime reports. The original 86 tool tests execute through
`snapshots.py`; at their synthetic report-fixture boundary, only the embedded
Compiler manifest identity is selected for the qualified snapshot. All original
test bodies, assertions and subsequent negative mutations remain unchanged.
No test is filtered or skipped to qualify a report.

The new internal tests cover raw NSO projection of required/nested fields and
both manifest bindings, borrowed checkpoint work queues and encoding failures,
private approved-handoff corruption, post-commit suffix limits and privacy
encoding failure, Replay restoration identity/contract/result boundaries,
mock claim conflicts/release, duplicate provider admission and signed-package
count/Skill binding. Faults use synthetic data and injected in-memory ports.
They add no production permission, live provider or automatic WRITE retry.
The complete eight-entry WRITE diagnostic code/message table is also checked
against the original Oracle compiler, including cases rejected by earlier Rust
constructors before they can reach the public safety-analysis stage.
