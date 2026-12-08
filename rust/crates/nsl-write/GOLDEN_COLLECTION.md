# R13-S02 portable WRITE golden collection

The original Oracle `28a949e`, `generate_write_intents.py` and
`write-goldens-oracle.tsv` remain unchanged. Its six observations contain a
repository-relative file identifier in column zero; native `str(Path)` gives
Windows backslashes. Changing only those labels in memory reproduces the exact
failed Windows CI hash. `golden-path-environments.json` preserves that evidence.

The user approved a separate `collect_write_goldens_posix.py` collector for
this one gate item. It emits relative labels with `as_posix()` and sorts by
those labels. It reuses the unchanged generator's frozen-Oracle models,
canonical input/result encoding and payload/write-intent hash functions.
There is no captured-output rewriting. Values containing backslashes remain
unchanged. The output must match the original full corpus bytes and SHA-256;
neither model errors nor mismatched expected hashes can be waived.

Ownership: this is a fixture collection adapter outside production Runtime.
It adds no Rust behavior, dependency, provider call or retry. Tests exercise
POSIX/Windows path flavours, Unicode labels, invalid roots, empty/single/multiple
candidate collections, unchanged nested data, provider candidate ordering and
malformed input. The full Runtime gate compares all six actual Oracle rows twice.

Traceability: NSL-RUST-CORPUS-003–007 and NSL-RUST-DIFF-005–010 retain their
existing scope; verification `R13-S02-WRITE-GOLDEN-POSIX` adds the approved
portable collection rule and exact-byte evidence. It is a file-label contract,
with zero additional Runtime semantic differences.
