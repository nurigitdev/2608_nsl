# R13-S01 — Compiler Full Corpus

`tools/check_compiler.py` composes the existing Compiler component and integrated
Oracle suites into one fail-closed gate. Its fixed reference is Python v0.2.1
commit **28a949ec96581cbdc52c8133527b23bb5b72ee0a**. This Slice changes verification,
CI and checkout byte preservation. Compiler/Core/Source/Contract/IR production
code, previous generators, comparison tests, fixtures and Cargo.lock are unchanged.

## Coverage of the corpus

The gate runs every target of `nsl-core`, `nsl-source`, `nsl-contract`,
`nsl-compiler` and `nsl-ir` (132 Rust test functions), including the earlier
strict negative, worst-case resource and bounded source-fuzz targets. It does
not reinterpret an analyzer-only mutation as source language behavior.

| Required family | Existing evidence composed by R13-S01 |
| --- | --- |
| Source / lexer / parser | UTF-8/header, version-aware tokens, values/raw text/spans, explicit parser modes, numeric/nesting errors and AST projections |
| Include | Relative normalized paths, exact identity, cycle/depth/files/bytes, composition, resolver calls, graph and manifest |
| Type | 6,925 rules, 95 source skills, exact Bool/numeric/Money types, classifications, field/projection and Optional boundaries |
| Bounds | Typed IR models, source diagnostics, exact limit equality and codeless wide-integer formatting aborts |
| Tool Contract | Constructors, catalog lookup/duplicates, CREATE/CREATE_DRAFT/UPDATE canonical bytes/hashes and internal Optional rejection |
| Approval / WRITE safety | Independent IDs, ordering/linkage/use, strict WRITE placement/count, operations, capability and contract safety |
| IR / NSO | IR 1.0/1.1 models/schema, scalar encoding, strict decoding, round-trip, credentials and tamper rejection |
| Diagnostics / hash | Available code/phase/original span, semantic message/path/snippet protection, shared redaction, manifest/bundle/semantic/artifact/contract identity |

The existing full public Compiler test repeats every case on the same Compiler
instance. Its **797 cases** retain **144 successes, 651 diagnostics and 2 typed
numeric aborts**. Successful cases compare typed IR, complete canonical NSO bytes,
semantic and source-bundle hashes and artifact SHA-256. The two original
canonical language/IR version pairs retain their original source/contracts.

Diagnostic comparisons retain the original R5-S09 visibility: Lexer diagnostics
are points when the Oracle supplies no end position; Parser and semantic/Include
errors use the original token/node spans. Semantic diagnostic text, snippet and
logical path are compared where exposed by that public variant. No synthetic
end range is invented. Component suites retain their additional fields and
boundary assertions. The two numeric aborts are exactly
`bounds:diagnostic_digits_inner_9:0.1` and `:0.2`; neither becomes a diagnostic or
an ordinary successful compilation.

These counts overlap the component source corpora and must not be summed as
unique programs. The aggregate Compiler gate reports component outcomes and
file identities separately.

## Frozen inputs and independent generation

`full-corpus-baseline.json` fingerprints **299 input files**: the five crates'
production Rust files, test comparators/helpers and fixtures, old Python
generators, required workspace/toolchain/lock files, compatibility NSL/JSON/NSO
assets, the voucher WRITE catalog and the original Oracle lock. It also records
the exact 12 families, 29 generation steps, full case inventory and existing
approved boundary rules. Missing or extra files, altered hashes, changed outcome
or abort inventories, duplicate cases, missing families and new exception entries
fail before native comparison can report PASS. Managed manifest parsing also
rejects duplicate keys and files over 1 MiB.

The tool validates the original Oracle commit/tree and exports **two independent
Git archives**. Existing generators run in fresh `python -I -B` processes; each
script inserts its frozen Oracle root rather than importing current Python NSL.
The child uses explicit `-X utf8` because `-I` ignores `PYTHONUTF8` and some
original generators use default-encoding `Path.read_text()`. This pins fixture
file I/O even on non-UTF-8 host locales; a real child regression covers that
case without changing those generators. The wrapper also sets UTF-8 and LF for
text output on Linux/Windows. This controls the
text stream's encoding/newline, without rewriting source text, diagnostics or
canonical artifact contents. The two original generated Rust IR model/schema
files use their established `rustfmt +1.99.1 --edition 2024` formatting step;
all other results are compared without post-generation normalization.

All **29 generated outputs** must match their committed bytes and each other's
SHA-256. The compiler-limit generator consumes that pass's freshly generated
compiler fixture. Generators that consume earlier committed corpora have those
corpora independently regenerated and verified in the same pass. Some historical
inputs, such as the Core value-model JSON, are retained fingerprinted goldens
consumed by the existing native tests rather than newly synthesized fixtures.
The report lists every regenerated file independently; no input is relabeled as
freshly generated.

The full Compiler TSV remains SHA-256
`aeaf4a268fd2ae94da588aaaa32f886d25a0d5da90de5581797adef35220ac0a`.
The combined ordered output inventory has SHA-256
`1e8da80fe80853297bb3313d0ff672061e3c5e6a0df4b2f8e1f662d8f7ab5e76`.
The gate has no baseline-writing or automatic exception-acceptance option.

Existing approvals remain component-scoped: typed duration/numeric/nesting
errors, bounded Include identity, Optional contract encoding rejection, wide
bound-diagnostic conversion, explicit Compiler output budgets and shared public
redaction. Their test oracles and comparator code are retained unchanged and
fingerprinted. **New approved differences: 0; unapproved differences: 0.**
A future behavioral fix requires the plan's separate bounded commit and renewed
gate evidence; changing a golden or broadening an exception is not a gate fix.

## Running and CI

From the repository root with pinned Rust 1.99.1 and Python 3.12 in PATH:

```bash
.venv/bin/python -I -B rust/tools/check_compiler.py --output test/r13-s01-compiler-report.json
```

CI uses the separately checked-out immutable Oracle and runs the same command on
Linux and Windows. Raw-byte fingerprints have explicit LF Git attributes for
the relevant Rust/TOML/generator inputs; binary `.nso` bytes retain their prior
attributes. The new gate's unit tests reject incomplete inventories, changed
aborts/outcomes, duplicate cases/manifest keys, oversized manifests, altered
hashes, new waivers, mismatched generated bytes and native test failures. They
also verify two separate archives and the exact pinned formatting command.

`full-corpus-verification.json` records the fresh local quality and coverage
measurements. Workspace Rust coverage retains the resolved `crates/**/src/**`
scope, inline unit tests and optional `bridge-smoke` feature with no new
exclusions. Statement is the LLVM executable-line proxy, and branch uses native
LLVM counters. R13-S01 verifies Compiler parity; it does not claim closure of the
later Runtime, security/fault, coverage-release or bundle-freeze gates.

## Traceability

| Requirement | R13-S01 status | Verification ID / evidence |
| --- | --- | --- |
| NSL-RUST-COMP-001–020 | VERIFIED baseline behavior | R13-S01-COMPILER: 797 integrated cases plus unchanged component tests, deterministic repeat and architecture guard |
| NSL-RUST-SRC-001–014 | VERIFIED existing source evidence | R13-S01-SOURCE: regenerated Source/Lexer/Parser/Include fixtures, existing robust boundaries and bounded fuzz |
| NSL-RUST-IR-001–016 | VERIFIED existing IR evidence | R13-S01-NSO: regenerated model/schema/scalar/hash/round-trip fixtures and native tests |
| NSL-RUST-HASH-001–004 | VERIFIED Compiler identities | R13-S01-HASH: source bundle, semantic, artifact and Tool Contract bytes/digests |
| NSL-RUST-CORPUS-003–007 | VERIFIED Compiler scope | R13-S01-INVENTORY: 299 fingerprints, 29 outputs from two archives, original exceptions preserved |
| NSL-RUST-DIFF-001–004/010 | VERIFIED Compiler scope | R13-S01-PARITY: success/failure, diagnostics, NSO and hashes; any new difference fails |
