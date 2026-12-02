# R10-S06 package security and fuzz gate

The gate adds test-only admission targets and CI checks. Package, crypto, Trust
and Runtime production behavior, public APIs, dependency features and Cargo.lock
remain unchanged. All keys and inputs are synthetic. Package admission stays in
`nsl-package`; verified artifact issuance and execution preflight stay in
`nsl-trust` and Runtime. No filesystem extraction or business-system port is
introduced by this Slice.

## Security checks

`tests/package_security.rs` replays 36 selected original Oracle negatives with
their exact NSP error categories, through both content admission and development
policy verification. A verifier spy must observe zero crypto calls for these
invalid inputs. Families cover traversal/absolute/drive/backslash/non-ASCII
paths, duplicate and non-regular members, unsupported compression/encryption,
missing/wrong members, malformed/noncanonical/duplicate-key manifests, package
and member byte limits, altered artifact/semantic bindings and invalid signature
metadata. The full original corpus remains an independent workspace test.

Real Ed25519 packages additionally prove invalid signatures, unknown/wrong keys
and unsigned production input are rejected. Artifact replacement with a repaired
ZIP CRC is rejected before crypto. Valid signatures are checked exactly once.
Forged directory counts include 0/1/actual-1/actual/actual+1/u16::MAX-1/u16::MAX;
the ZIP iterator is count-bounded and rejects impossible counts against physical
directory bytes. Package admission still requires the exact manifest member set.
JSON nesting probes include 0/1/31/32/33/4096, with a depth budget of 32.

Oracle container policy remains intact: local method/encryption/CRC/size fields
may differ from authoritative central metadata. Those changes also remain
admitted on genuinely signed packages. All 16 accepted spellings of unused
base64url pad bits retain the same authenticated signature bytes. The fuzz
success invariant compares admitted manifest, artifacts, protected identity and
decoded signature, rather than incorrectly requiring one container spelling.

## Bounded fuzz target

The integration test's `fuzz_one` entry point accepts arbitrary bytes and explicit
limits, and exercises NSP decode, production signature verification, manifest
decode and signature metadata decode. Each call is repeated to detect unstable
outcomes. Accepted packages must preserve canonical NSO bytes and artifact and
package hashes; authenticated content must match one of three independently
constructed, genuinely signed IR 1.0/1.1/mixed reference packages. Benign ZIP
changes can succeed; mutated data is not indiscriminately required to fail.

The deterministic campaign processes **4,253 inputs**: all 148 original decode
inputs, three real signed packages, two standalone valid metadata inputs, four
raw-byte boundaries, and 4 × 512 × 2 mutations. Mutation families include bit
flips, truncation, inserted bytes, hostile lengths/offset bytes, random blobs and
trailing EOCD fragments. Each round also replaces a manifest, NSO artifact or
signature payload and repairs ZIP CRC/size to exercise checks after archive
parsing. A separate 65,537-byte input verifies rejection above the input cap.

| Resource | Campaign bound |
| --- | ---: |
| Input/package bytes | 65,536 |
| Members | 16 |
| Member bytes | 49,152 |
| Total uncompressed bytes | 65,536 |
| Manifest/signature JSON bytes / depth / nodes | 49,152 / 32 / 4,096 |
| NSO bytes / depth / nodes | 49,152 / 32 / 8,192 |
| Seeds / rounds per seed | 4 / 512 |

The campaign also rotates archive and JSON/NSO resource budgets through boundary
values, including zero configuration budgets and inclusive limits. The writer
fixes Stored mode, Unix metadata and the 1980 timestamp explicitly, so no host
clock, pointer width or OS default enters the input/outcome digest. Current
outcomes: 61 content admissions, 3 production authentications, 1 standalone
manifest admission and 1 standalone signature metadata admission. These counts
overlap: each input visits all four targets. The exact input/outcome transcript
is length-framed and SHA-256 pinned in `tests/fixtures/security-gate.json`:

```text
0f867efe4ff5ef7c1293557ad1dcd78efe9b21f4035f6fdf02a040f4cb84e97b
```

Ordinary execution compares against committed evidence and cannot rewrite it.
This is a finite deterministic mutation campaign, not a coverage-guided fuzz
engine or a proof about every possible archive. Panics, invariant failures or
changed outcomes fail the test and both OS CI jobs. It adds no fuzzing dependency
or production exception path.

## Oracle and R10 exit evidence

Oracle stays `28a949ec96581cbdc52c8133527b23bb5b72ee0a`. All four original
generators were rerun against two independently extracted `git archive` exports;
the resulting **474** records (160 package + 125 Ed25519 + 106 Trust + 83
Preflight) reproduce the committed bytes and SHA-256 exactly. The original
observations and generator sources are unchanged.

The live 145-record crypto gate remains required on both CI platforms: 39 byte
identities, 39 Rust-to-Python positives, 39 Python-to-Rust positives, 24 matching
negatives and 4 previously approved strict weak-key rejections. The separate
Preflight corpus retains the approved typed expiry-overflow mapping. The two
existing difference categories are enumerated; this Slice approves no new one.
The security inventory binds all four original corpora, current live report,
Oracle lock, Cargo.lock and exact fuzz target source bytes. Existing corpus
tests, Trust capability tests, Runtime preflight tests and the live gate together
constitute the R10 exit gate; reading a stored report alone does not run it.

From `rust/`, with the pinned Rust environment and Python 3.12 dependencies:

```bash
cargo test --locked -p nsl-package --test package_security -- --nocapture
cargo test --locked --workspace --all-targets
cargo test --locked --doc -p nsl-package -p nsl-trust
../.venv/bin/python -I -B tools/check_crypto.py --output ../test/r10-s06-crypto-report.json
```

Linux and Windows run the bounded target as an explicit failing CI step, followed
by the live cross-language gate. The production toolchain stays Rust 1.99.1;
coverage instrumentation alone uses the already pinned nightly. R11 is outside
this Slice.
