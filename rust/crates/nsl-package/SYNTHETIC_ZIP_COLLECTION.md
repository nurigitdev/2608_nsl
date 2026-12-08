# R13-S02 synthetic ZIP fixture collection

The user approved explicit creator OS **3 (Unix)** for synthetic Trust/Package
ZIP fixtures, matching the original Linux corpus. Original Oracle `28a949e`,
generators and corpora remain unchanged. The production Oracle builder already
sets creator OS 3; its code and the standard library are never globally patched.

The separate static `collect_trust_unix_zip.py` and
`collect_package_unix_zip.py` scripts retain the original vector/model/Oracle
code. They use `tools/synthetic_zip.py` only for fixture-owned ZipInfo creation
and the append helper. Package ZIP64 writes receive explicit ZipInfo objects
instead of letting ZipFile create host-dependent metadata. Oracle test helpers
remain untouched; the collector calls a separate equivalent append adapter.
Source review guards permit only these exact construction substitutions.
Package construction calls are qualified through the private `_fixture_zip`
module binding; the original wildcard Oracle import must not overwrite the
fixture constructor with its exported standard-library `ZipInfo` class.
The factory also preserves the original Linux raw member name, including the
intentionally invalid `skills\x` vector, while retaining NUL truncation. Native
Windows constructor sanitization must not silently change the verifier input.
The actual Oracle reader/path rejection remains untouched.

No captured stdout or archive bytes are normalized after generation. Timestamps,
compression, external attributes, malformed members, CRC/payload/signature and
Trust results retain their original behavior. Prefix-bearing append archives
remain accepted by Python's original append behavior. Explicit invalid modes
and expected write failures remain observable. The entire generated outputs
must match the original corpus bytes and SHA-256: Trust 106 rows, Package 160.

The recorded Windows failure differs only in the creator OS byte of 17 ZIP
central-directory entries in six Trust tamper rows. In-memory reconstruction
exactly reproduces its CI SHA-256; `synthetic-zip-environments.json` retains
the proof, source fingerprints and original observations. Package uses the same
default in its fixture construction; its Windows full-corpus output had not yet
been reached when this decision was approved.

Tests simulate constructor defaults 0 and 3 through a fixture-local dependency,
assert identical archive bytes and unchanged standard-library class identity,
and cover Unicode/binary data, timestamps, empty/single/multiple members,
compression, external modes, append prefixes, errors and source-guard rejection.
The fixture-local tests also simulate Windows member-name sanitization and
assert preservation of the original malformed names and unchanged stdlib class.
The full Runtime gate generates both complete corpora twice with the fixed
Oracle and executes the native comparators unchanged.

Traceability: NSL-RUST-CORPUS-003–007 and NSL-RUST-DIFF-005–010 retain their
existing scope; verification `R13-S02-SYNTHETIC-ZIP-UNIX` records the approved
fixture construction contract. It adds zero Runtime semantic differences,
dependencies, provider calls or automatic WRITE retries.
