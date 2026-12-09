# R13-S04 isolated coverage measurement

The approved collector replaces mixed-executable profile loading. Historical
reports and the Python Oracle remain unchanged. Rust 1.99.1 remains the native
quality/semantic toolchain; instrumentation uses `nightly-2026-11-15` with its
own matching LLVM tools on Linux x86_64 ELF.

## Profile ownership and failure rules

Cargo supplies the exact owned workspace and qualification executables. Every
test target runs without filtering, ignored tests or missing completions. The
normal runner also receives the explicit invalid-usage negative control.

Each invocation has a new, exclusively created profile directory. Its creation
marker and profiles use timestamps from the same filesystem clock. Symlinks,
escaping paths, older profiles, absent profiles and foreign build IDs fail.
ELF build IDs bind raw and indexed profiles to one executable; binary SHA-256 is
checked before and after execution. Child runner profiles must belong to an
owned executable as well. Only profiles for the same build ID are merged.

Each executable is exported separately. Any LLVM stderr diagnostic, including a
zero-exit hash-mismatch warning, is a failure. A zero-test crate containing only
attributes/docs can have no coverage-map/function sections and zero profile
functions; that explicit empty mapping contributes zero counters. Its native
test result and executable/profile identity are still required.

## Native aggregation, not a changed denominator

The collector asks LLVM for both its JSON source mappings and its native
per-function line/branch summaries. Definitions are grouped by main source file
and starting line/column. Within each definition group, covered and total counts
merge independently by maximum; definition groups are then summed. This follows
LLVM's [instantiation summary implementation](https://github.com/llvm/llvm-project/blob/main/llvm/tools/llvm-cov/CoverageSummaryInfo.cpp)
and [coverage counter summary types](https://github.com/llvm/llvm-project/blob/main/llvm/tools/llvm-cov/CoverageSummaryInfo.h).

For every executable, the reconstructed per-file totals must equal LLVM's own
JSON file summaries exactly. Cross-executable aggregation uses that same
definition-group rule. Complementary partial coverage in two different binary
instantiations does not become artificial full coverage. Complementary runs of
the same binary can legitimately merge their raw counters before export.

Statement remains the historical **LLVM executable-line proxy**, including
separate nested-function/closure summaries. It is not a unique physical-source-
line union. Branches remain LLVM's native branch counters, including its native
handling of folded branches and instantiations; no new suppression is applied.

The scope is the resolved `rust/crates/*/src/**/*.rs`, including existing inline
unit tests and all features. Physical test files remain outside that unchanged
scope. The test-only consumer can compose existing public-boundary test modules
to exercise the same native library instantiation, without changing their source
or adding their test bodies to the metric. Every original workspace test still
runs independently as well.

Minimum denominators remain **22,759 lines and 3,146 branches**. A smaller
denominator fails. Thresholds use integer comparisons before rounding:
**99% statement proxy / 98% branch**. No new file/line/branch exclusion exists.

## Calibration and negative controls

`tests_py/test_coverage.py` compiles and runs a known five-line, two-branch model.
Either arm alone yields `4/5` lines and `1/2` branches; two runs of one binary
yield `5/5` and `2/2`. Two different binary instantiations retain the native
`4/5`, `1/2` max-summary semantics, which are checked against LLVM itself.

Additional controls exercise missing/truncated/stale/foreign/symlink profiles,
an actual zero-exit LLVM hash-mismatch warning, empty mappings, duplicate/missing
function rows, summary disagreements, skipped/filtered/missing test completions,
rounded-threshold false positives and denominator reduction. The producer input
snapshot covers the original pinned gate inputs, native qualification sources,
locks and collector itself, and must remain unchanged throughout collection.
