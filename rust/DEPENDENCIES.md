# Rust dependency baseline

## Dependency review

- Add a dependency when its owning crate needs it. Check the standard library and existing workspace dependencies first. The Slice Plan lists `serde`, `serde_json`, `sha2`, `bigdecimal`, `tokio`, `ed25519-dalek`, and property-test and fuzzing crates as candidates. Review exact packages and versions when an implementation Slice needs them.
- Enable only the features the crate uses. Review default features and disable them when they add unnecessary network, filesystem, or unsafe-code surface. Use `cargo tree --edges features` to check which dependency enables each feature. Keep test and fuzzing dependencies scoped to their verification targets.
- Review direct and transitive packages for their source and version, upstream repository and ownership, SPDX license and obligations, known security advisories, and relevant unsafe code or build scripts. Record the review with the dependency change. Check advisories against the resolved versions in [`Cargo.lock`](Cargo.lock) using the [RustSec advisory database](https://rustsec.org/).
- Review local path dependencies against the workspace membership and architecture. Git dependencies, out-of-workspace path dependencies, and alternate registries or source overrides require explicit review before use.
- Commit the Cargo-generated [`Cargo.lock`](Cargo.lock) with dependency changes. Keep dependency updates in a separate change from semantic work and run the relevant regressions. Record the resolved inventory and lockfile SHA-256 so the build can be traced to the reviewed dependency set.

## R1-S02 inventory and verification

The lockfile is format `4` and lists the 14 workspace members, all at `0.2.1`. On Rust and Cargo `1.99.1` (`x86_64-unknown-linux-gnu`), the resolved graph contained no dependency edges, external packages, Git or path dependency declarations, or enabled features. The default and all-feature trees were identical across the targets reported by Cargo. Third-party license, provenance, and advisory reviews had no packages to assess in this baseline.

```text
Cargo.lock SHA-256
eda03806b4e1724152009be617842bdcbddd01c92e423274a0b0d6d9581f20a8
```

From `rust/`, run the following with the pinned toolchain. Cargo's [`--frozen`](https://doc.rust-lang.org/cargo/commands/cargo-build.html#manifest-options) combines the lockfile requirement of `--locked` with `--offline`. Compare the default and all-feature trees, inspect the resolved package sources and feature sets in the metadata, and confirm the lockfile digest is identical before and after the build.

```bash
sha256sum Cargo.lock
cargo tree --workspace --frozen --target all --edges normal,build,dev,features
cargo tree --workspace --frozen --target all --all-features --edges normal,build,dev,features
cargo metadata --format-version 1 --frozen --all-features
cargo build --workspace --frozen
sha256sum Cargo.lock
```

The workspace build passed from an empty target directory and the lockfile digest matched before and after.

## R2-S03 Decimal dependency review

`nsl-core` uses `bigdecimal =0.4.11` behind its private Decimal representation. Only `std` is enabled explicitly. Cargo resolves the following crates.io packages. The lockfile records the registry checksums.

| Package | Version | SPDX | Upstream | Use |
| --- | --- | --- | --- | --- |
| `bigdecimal` | `0.4.11` | `MIT OR Apache-2.0` | [akubera/bigdecimal-rs](https://github.com/akubera/bigdecimal-rs) | Decimal storage and explicit rounding |
| `num-bigint` | `0.4.8` | `MIT OR Apache-2.0` | [rust-num/num-bigint](https://github.com/rust-num/num-bigint) | Arbitrary-precision integer arithmetic |
| `num-integer` | `0.1.47` | `MIT OR Apache-2.0` | [rust-num/num-integer](https://github.com/rust-num/num-integer) | Transitive integer operations |
| `num-traits` | `0.2.19` | `MIT OR Apache-2.0` | [rust-num/num-traits](https://github.com/rust-num/num-traits) | Transitive numeric traits |
| `autocfg` | `1.5.1` | `MIT OR Apache-2.0` | [cuviper/autocfg](https://github.com/cuviper/autocfg) | Build-time compiler probes |
| `libm` | `0.2.16` | `MIT` | [rust-lang/compiler-builtins](https://github.com/rust-lang/compiler-builtins) | Unconditional upstream dependency with its default `arch` feature |

Preserve the applicable license notices when redistributing these packages. The `bigdecimal` build script generates defaults and `num-traits` probes the compiler. NSL selects its own rounding rule. The resolved graph includes upstream unsafe code, including architecture-specific `libm` implementations and integer intrinsics in the numeric dependencies. The NSL wrapper uses integer operations and the workspace unsafe-code policy still applies to all NSL crates. The graph enables no `serde` support. The [RustSec snapshot](https://github.com/RustSec/advisory-db/tree/af7b3ec33460b8e2de8d422e16d628518891a519) contained no entries for the six resolved packages at review time.

```text
Cargo.lock SHA-256
d63414cd359436c1992d238f3946fe584cd057dbb55f57f444588356171b15d1
```

## R3-S01 workspace dependency

`nsl-ir` uses the existing `nsl-core` workspace member for its typed values and metadata. The resolved graph adds the permitted internal edge `nsl-ir → nsl-core`, with the same external packages, versions, and features as R2-S03.

```text
Cargo.lock SHA-256
8d1716d47e289ee0ea3243bcf2feafc0f0b6df8b393509075c8b45fcfe5e3641
```

## R3-S04 SHA-256 dependency review

`nsl-ir` pins `sha2 =0.11.1` with default features disabled. The resolved crates.io graph uses the digest block API and target-specific CPU detection. Cargo records the registry checksums. Redistributed packages carry the applicable license notices.

| Package | Version | SPDX | Upstream |
| --- | --- | --- | --- |
| `sha2` | `0.11.1` | `MIT OR Apache-2.0` | [RustCrypto/hashes](https://github.com/RustCrypto/hashes) |
| `digest` | `0.11.3` | `MIT OR Apache-2.0` | [RustCrypto/traits](https://github.com/RustCrypto/traits) |
| `crypto-common` | `0.2.2` | `MIT OR Apache-2.0` | [RustCrypto/traits](https://github.com/RustCrypto/traits) |
| `block-buffer` | `0.12.1` | `MIT OR Apache-2.0` | [RustCrypto/utils](https://github.com/RustCrypto/utils) |
| `cpufeatures` | `0.3.1` | `MIT OR Apache-2.0` | [RustCrypto/utils](https://github.com/RustCrypto/utils) |
| `hybrid-array` | `0.4.15` | `MIT OR Apache-2.0` | [RustCrypto/hybrid-array](https://github.com/RustCrypto/hybrid-array) |
| `typenum` | `1.20.1` | `MIT OR Apache-2.0` | [paholg/typenum](https://github.com/paholg/typenum) |
| `cfg-if` | `1.0.5` | `MIT OR Apache-2.0` | [rust-lang/cfg-if](https://github.com/rust-lang/cfg-if) |
| `libc` | `0.2.191` | `MIT OR Apache-2.0` | [rust-lang/libc](https://github.com/rust-lang/libc) |

The resolved implementation includes upstream unsafe code for fixed-size buffers, target-specific instructions and discovery, and platform FFI. `nsl-ir` uses the safe `Sha256` API with no network or filesystem access. The workspace forbid policy remains in force. The [RustSec snapshot](https://github.com/RustSec/advisory-db/tree/02e2517f457a359fc6d3440ea4560c8ea188fee8) includes [RUSTSEC-2021-0100](https://rustsec.org/advisories/RUSTSEC-2021-0100.html), patched in `sha2` versions `>=0.9.8`, and no advisory affecting these locked versions.

```text
Cargo.lock SHA-256
d847b84574c4f686b3c07956a9a06c2738af0427a16efbe167e145ff3fd6746c
```

## R4-S01 source identity dependency

`nsl-source` also uses the reviewed `sha2 =0.11.1` with default features disabled. The SourceId calculation hashes the logical path and decoded text in the source crate. The graph adds one edge to the existing SHA-256 packages and resolves the same external versions and features as R3-S04.

```text
Cargo.lock SHA-256
6ed77779be94a6555d6dac87951699825e4ed0e999a113d7004aaa42c70c8524
```

## R5-S02 Tool Contract identity dependency

`nsl-contract` hashes canonical Tool Contract bytes with the reviewed `sha2 =0.11.1` pin and default features disabled. The resolved external inventory is the [R3-S04 SHA-256 graph](#r3-s04-sha-256-dependency-review). Contract and NSO JSON encoding share the Core writer.

```text
Cargo.lock SHA-256
b51495d0822b93a4de74258457a4c356fcac54188fa5c2b185ca5dbc684956d6
```

## R5-S04 static type checker dependency

`nsl-compiler` adds the internal workspace edge to `nsl-contract` for exact required-tool resolution and input/output typing. The contract crate reaches Core and the already reviewed SHA-256 graph; it does not reach Runtime, Compiler, or Source. External packages, versions, checksums, and features are unchanged. The locked workspace check, frozen build, and architecture guard pass.

```text
Cargo.lock SHA-256
39236a3b5fddd19421b37400ae8f22386cd569cd452e845348fd4997951fd5bc
```

## R5-S05 exact bound arithmetic dependency

`nsl-compiler` uses `num-bigint =0.4.8` directly, with default features disabled and only `std` enabled, for exact resource-count sums and products. This is the package already reviewed in R2-S03 (`MIT OR Apache-2.0`, [rust-num/num-bigint](https://github.com/rust-num/num-bigint)); the same redistribution notices and reviewed upstream integer implementation apply. No new package, version, registry checksum, or resolved external feature is introduced. Comparing locked all-feature metadata before and after this Slice confirms that all 15 external package inventories and feature sets are identical. The architecture guard and frozen build pass.

```text
Cargo.lock SHA-256
416ce7d68486a3e05612ade0a014124d6aba1bc25fa714eb9fa615801d5c8238
```

## R6-S02 asynchronous execution dependency review

Runtime adds the permitted `nsl-contract → nsl-core` graph and reuses `sha2 =0.11.1` with default features disabled. Tokio is pinned to **`=1.54.1`**, with only `rt`, `sync`, and `time` in production and `test-util` in development for virtual-clock tests. No network, filesystem, process, signal, multi-thread runtime, macro, or provider transport feature is enabled. These dependency-only changes are committed before the execution implementation.

| New package | Version | SPDX | Upstream | Purpose |
| --- | --- | --- | --- | --- |
| `tokio` | `1.54.1` | `MIT` | [tokio-rs/tokio](https://github.com/tokio-rs/tokio) | Private timer and cooperative cancellation notification |
| `pin-project-lite` | `0.2.17` | `Apache-2.0 OR MIT` | [taiki-e/pin-project-lite](https://github.com/taiki-e/pin-project-lite) | Tokio's transitive safe pin-projection facade |

Both packages come from crates.io with checksums in `Cargo.lock`; preserve their applicable notices on redistribution. Neither package has a build script. Upstream uses unsafe code for scheduler/synchronization/timer internals and pin projection; NSL uses only their safe APIs and retains `forbid(unsafe_code)`. Tokio-specific types do not enter the public Tool Execution Port, identities, or result model.

The [RustSec snapshot `233155b4`](https://github.com/RustSec/advisory-db/tree/233155b4025b854c68a4b199c0e32d7fd53291a2) lists seven Tokio advisories, all patched in the locked version. In particular [RUSTSEC-2026-0384](https://rustsec.org/advisories/RUSTSEC-2026-0384.html) requires `>=1.54.1`, and [RUSTSEC-2026-0386](https://rustsec.org/advisories/RUSTSEC-2026-0386.html) is patched by `>=1.53.3`. There is no `pin-project-lite` advisory. The prior 15 package identities/checksums are unchanged; the graph now contains 17 external packages. Locked metadata, regression tests and the frozen build verify the resolved graph.

```text
Cargo.lock SHA-256
628268a256b8144d2e6f26a9db9835b620896fed75eec7a3a92b05fae7dfe562
```

## Architecture dependency guard

From `rust/`, run `python tools/check_architecture.py` with Python 3.12 and the pinned Rust toolchain. The guard reads Cargo's locked, all-feature graph for all target platforms. It follows dependencies by resolved package ID, including build and development edges, so renaming a crate or depending on it indirectly still exposes the dependency chain.

`nsl-core` has no permitted workspace dependencies. `nsl-ir` may depend on `nsl-core` and reach the reviewed Decimal packages through it. External packages are checked against the allowlist of the workspace crate that introduces them. The `nsl-ir` allowlist contains the reviewed SHA-256 graph above. `nsl-compiler` cannot reach `nsl-runtime`. `nsl-runtime` cannot reach `nsl-compiler` or `nsl-source`, which owns the AST.

Every member must inherit the workspace `unsafe_code = "forbid"` lint. Cargo's compile checks enforce that lint on workspace targets. Run `python -m unittest discover -s tools` to exercise the guard against temporary Cargo workspaces and verify compiler rejection of unsafe integration-test code.

## R8-S01 WRITE identity graph

`nsl-write` now depends on workspace `nsl-core` / `nsl-ir` and the already reviewed
`sha2 = 0.11.1` with default features disabled. Cargo.lock changes only its local
workspace dependency edges; all **17 external package identities, versions and
checksums remain unchanged**. The guard now forbids WRITE from reaching Runtime,
Compiler or Source, including transitive/renamed edges. Its **8 tests** include a
new temporary-workspace negative case for those reverse dependencies.

Runtime receives no WRITE-to-Runtime reverse edge: the builder uses a borrowed
Core/IR context projection. Locked metadata and the frozen workspace build verify
the graph. Current Cargo.lock SHA-256:

```text
d45307992ead2ecdf9f4e770060912e951d0bb75bf885c53320341e81bea6e28
```


## R8-S02 idempotency contract graph

`nsl-write` adds the permitted internal workspace edge to `nsl-contract` for
current canonical Tool Contract hash and durable retention semantics. Core/IR
models remain shared, with no dependency on Runtime, Compiler or Source. All
**17 external packages, versions, checksums and resolved features are unchanged**
from R8-S01. Cargo.lock changes only the internal WRITE dependency list. The
locked check, architecture guard and frozen workspace build pass; lockfile bytes
match before and after the build.

```text
Cargo.lock SHA-256
0c9622b402712dd5cdd5a79f2bca9b4ec8a7ae4f2e2804586f3acc1e14a8870a
```


## R8-S03 current-policy guard graph

The Guard reuses Core/IR/Contract through the existing `nsl-write` graph. Borrowed
principal and execution-evidence projections preserve the prohibition on WRITE
reaching Runtime, Compiler or Source; no existing Runtime model is moved and no
external package/feature or workspace edge is added. All **17 external packages**
and Cargo.lock bytes remain unchanged. Locked metadata, the dependency guard and
the frozen build pass. Cargo.lock SHA-256 remains:

```text
0c9622b402712dd5cdd5a79f2bca9b4ec8a7ae4f2e2804586f3acc1e14a8870a
```


## R8-S04 durable requested-evidence graph

Request/record/receipt assembly reuses the existing Core/IR/Contract and SHA-256
dependencies of `nsl-write`. The async storage boundary uses standard-library
Future/Pin/Box types; borrowed identity/checkpoint projections preserve the
prohibition on WRITE reaching Runtime, Compiler or Source. No package, feature,
version or workspace edge changes. The **17 external packages** and Cargo.lock
bytes remain unchanged. Locked check, architecture guard and frozen build pass.
Cargo.lock SHA-256 remains:

```text
0c9622b402712dd5cdd5a79f2bca9b4ec8a7ae4f2e2804586f3acc1e14a8870a
```

## R8-S05 integration gate development graph

`nsl-integration` adds development-only paths to existing `nsl-core`, `nsl-ir`,
`nsl-contract`, `nsl-runtime` and `nsl-write`, and reuses reviewed `sha2 =0.11.1`
with default features disabled for corpus inventory checks. Its production
library/dependency graph remains empty. WRITE still cannot reach Runtime,
Compiler or Source. No external package, feature, version or checksum changes:
comparison with the previous lock confirms all **17 external package records**
are identical. Cargo.lock changes only the integration crate's declared list.
Locked workspace check, all-target/all-feature Clippy, dependency guard and frozen
build pass; the lock digest is stable before/after the build.

```text
Cargo.lock SHA-256
5dfa85682c9050eb3eda9fb72946ab36134367e4af675b9575f36947e24e2314
```

## R9-S01 commit-aware port

The WRITE invocation trait/future and outcome models use only existing workspace
types and `std`. They add no Runtime/Tokio reverse edge, external package, feature
or version. Cargo.lock is byte-identical to R8-S05 and its SHA-256 remains
`5dfa85682c9050eb3eda9fb72946ab36134367e4af675b9575f36947e24e2314`.
Locked metadata/check, architecture guard, Clippy, tests and frozen build pass.

## R9-S02 cooperative WRITE cancellation and deadline

`nsl-write` reuses the already reviewed **Tokio =1.54.1** package for private
sticky signal storage (`sync`) and optional deadline waiting (`time`). Its tests
reuse existing `rt` and `test-util` features for a paused current-thread driver.
There is no Runtime/Compiler/Source reverse edge or Tokio type in the public
semantic method signatures. A normal invocation creates no runtime or timer;
the deadline method requires the host's Tokio time driver. No task is spawned
by the production coordinator.

All **17 external package records**, versions and checksums are identical to
R9-S01, and these features were already enabled by the Runtime dependency graph.
Cargo.lock changes only by adding Tokio to the WRITE crate's dependency list.
The before/after frozen-build lock SHA-256 is:

```text
8b4279337d80c827fff79fb3dcb5f3c06155fdae2d5b86231734fde0c8c76563
```

## R9-S03 durable outcome evidence

Outcome records, hashing, receipt admission and the storage port reuse existing
Core/SHA-256 types and `std`. No crate edge, external package, feature, version or
checksum changes. Cargo.lock remains byte-identical to R9-S02, with SHA-256
`8b4279337d80c827fff79fb3dcb5f3c06155fdae2d5b86231734fde0c8c76563`.
The storage context borrows compatible Runtime-owned maps/journal without a
Runtime dependency. Locked check, architecture guard and frozen build verify the
unchanged supply-chain and layer boundaries.

## R9-S04 post-WRITE verification

Verification models, request hashing and the READ-only port reuse existing
Core/Contract/WRITE types, SHA-256 and `std`. No crate edge, external package,
feature, version or checksum changes. Cargo.lock is byte-identical to R9-S03:
`8b4279337d80c827fff79fb3dcb5f3c06155fdae2d5b86231734fde0c8c76563`.
The verifier borrows R9-S03's durable capability and a compatible Runtime-owned
map projection, preserving the forbidden WRITE-to-Runtime/Compiler/Source edges.
Locked check, architecture guard and frozen build verify the unchanged graph.

## R9-S05 Runtime controlled execution

Adds the planned production **`nsl-runtime → nsl-write`** workspace edge so
Runtime can orchestrate existing WRITE ports and immutable evidence capabilities.
WRITE still cannot depend on Runtime, Compiler or Source. No new transport,
external package, feature, version or checksum is introduced; all **17 external
package records** are byte-for-byte equivalent to R9-S04. Cargo.lock changes
only by adding `nsl-write` to the Runtime dependency list. Locked metadata/check,
architecture guard and frozen build verify the graph, with before/after lock hash:

```text
294e934fa954969fc16f4b1d9d2d345dd0e671d5749de669b1db8d799ff0f1ce
```

## R9-S06 differential / fault exit gate

The Runtime test harness reuses existing Core/IR/Contract/WRITE/Runtime models,
SHA-256, Tokio `rt`/`time`/`test-util` and `std`. No production source, manifest,
crate direction, external package, feature, version or checksum changes. All
17 external package records and Cargo.lock remain byte-identical to R9-S05:
`294e934fa954969fc16f4b1d9d2d345dd0e671d5749de669b1db8d799ff0f1ce`.

## R10-S01 NSP ZIP backend and CRC review

`nsl-package` adds permitted Core/IR and shared SHA-256 edges, plus exact
`zip =9.9.0` and `crc32fast =1.5.6`, both with default features disabled. The
private ZIP iterable reader preserves duplicates and permits count admission
before building an archive-wide index. This API is explicitly unstable upstream;
the exact pin and private wrapper isolate that representation. No ZIP type is
part of NSL's public content model. Compression, encryption and extraction APIs
are unused; compressed/encrypted members are rejected before content admission.

Review evidence: [ZIP API/source](https://docs.rs/zip/9.9.0/zip/),
[upstream security policy](https://github.com/zip-rs/zip2/blob/master/SECURITY.md),
[OSV query API](https://google.github.io/osv.dev/api/#osvquerybatch). On
**2026-12-01**, querying the 29 newly resolved exact package versions returned
no advisory IDs. `nsl-package/dependency-review.json` records the versions, registry
checksums, sources, SPDX expressions, enabled features and query results.
The prior 17 package records are unchanged; the resolved all-target inventory
now contains 46 external package records. Wasm/BSD/Windows-only dependencies are
recorded even when not built on Linux. No Git/alternate-registry source is added.

The ZIP and platform/transitive libraries contain reviewed external unsafe code
and build/proc-macro helpers; workspace code still forbids unsafe. The wrapper
uses only in-memory central metadata and checked stored-byte slices. NSL wrapper code directly calls
no filesystem extraction, decompression, cryptography, random-source or platform
permission API. The backend includes platform/filesystem/random facilities
transitively; default-feature disabling does not erase those library facilities.

Choose MIT/Apache-compatible alternatives when offered; preserve applicable
license/copyright notices and the mandatory Unicode-3.0 notice. `r-efi` offers
MIT/Apache alternatives, so use does not require choosing LGPL.

| New package | Exact version | SPDX | Upstream |
| --- | --- | --- | --- |
| `bitflags` | `2.13.2` | `MIT OR Apache-2.0` | [source](https://github.com/bitflags/bitflags) |
| `bumpalo` | `3.20.4` | `MIT OR Apache-2.0` | [source](https://github.com/fitzgen/bumpalo) |
| `cfg_aliases` | `0.2.2` | `MIT` | [source](https://github.com/katharostech/cfg_aliases) |
| `constant_time_eq` | `0.6.2` | `CC0-1.0 OR MIT-0 OR Apache-2.0` | [source](https://codeberg.org/cesarb/constant_time_eq) |
| `crc32fast` | `1.5.6` | `MIT OR Apache-2.0` | [source](https://github.com/srijs/rust-crc32fast) |
| `equivalent` | `1.0.3` | `Apache-2.0 OR MIT` | [source](https://github.com/indexmap-rs/equivalent) |
| `getrandom` | `0.4.3` | `MIT OR Apache-2.0` | [source](https://github.com/rust-random/getrandom) |
| `hashbrown` | `0.17.2` | `MIT OR Apache-2.0` | [source](https://github.com/rust-lang/hashbrown) |
| `indexmap` | `2.14.2` | `Apache-2.0 OR MIT` | [source](https://github.com/indexmap-rs/indexmap) |
| `js-sys` | `0.3.107` | `MIT OR Apache-2.0` | [source](https://github.com/wasm-bindgen/wasm-bindgen/tree/master/crates/js-sys) |
| `memchr` | `2.8.3` | `Unlicense OR MIT` | [source](https://github.com/BurntSushi/memchr) |
| `nix` | `0.32.0` | `MIT` | [source](https://github.com/nix-rust/nix) |
| `proc-macro2` | `1.0.107` | `MIT OR Apache-2.0` | [source](https://github.com/dtolnay/proc-macro2) |
| `quote` | `1.0.47` | `MIT OR Apache-2.0` | [source](https://github.com/dtolnay/quote) |
| `r-efi` | `6.0.0` | `MIT OR Apache-2.0 OR LGPL-2.1-or-later` | [source](https://github.com/r-efi/r-efi) |
| `rustversion` | `1.0.23` | `MIT OR Apache-2.0` | [source](https://github.com/dtolnay/rustversion) |
| `syn` | `2.0.119` | `MIT OR Apache-2.0` | [source](https://github.com/dtolnay/syn) |
| `syn` | `3.0.10` | `MIT OR Apache-2.0` | [source](https://github.com/dtolnay/syn) |
| `typed-path` | `0.13.0` | `MIT OR Apache-2.0` | [source](https://github.com/chipsenkbeil/typed-path) |
| `unicode-ident` | `1.0.27` | `(MIT OR Apache-2.0) AND Unicode-3.0` | [source](https://github.com/dtolnay/unicode-ident) |
| `wasm-bindgen` | `0.2.130` | `MIT OR Apache-2.0` | [source](https://github.com/wasm-bindgen/wasm-bindgen) |
| `wasm-bindgen-macro` | `0.2.130` | `MIT OR Apache-2.0` | [source](https://github.com/wasm-bindgen/wasm-bindgen/tree/master/crates/macro) |
| `wasm-bindgen-macro-support` | `0.2.130` | `MIT OR Apache-2.0` | [source](https://github.com/wasm-bindgen/wasm-bindgen/tree/main/crates/macro-support) |
| `wasm-bindgen-shared` | `0.2.130` | `MIT OR Apache-2.0` | [source](https://github.com/wasm-bindgen/wasm-bindgen/tree/master/crates/shared) |
| `windows-link` | `0.2.1` | `MIT OR Apache-2.0` | [source](https://github.com/microsoft/windows-rs) |
| `windows-sys` | `0.61.2` | `MIT OR Apache-2.0` | [source](https://github.com/microsoft/windows-rs) |
| `zeroize` | `1.9.2` | `Apache-2.0 OR MIT` | [source](https://github.com/RustCrypto/utils) |
| `zeroize_derive` | `1.5.0` | `Apache-2.0 OR MIT` | [source](https://github.com/RustCrypto/utils) |
| `zip` | `9.9.0` | `MIT` | [source](https://github.com/zip-rs/zip2) |

Cargo.lock SHA-256 after locked/frozen verification:

```text
82f765bdeaa6d22ee6f15c6c3d27dc1c91bb819f9b4a9112bd6c8626d7574186
```


## R10-S02 strict Ed25519 backend review

`nsl-package` pins `ed25519-dalek =3.0.0` with defaults disabled and only
`zeroize` enabled. A direct, defaults-disabled `curve25519-dalek =5.1.0` constraint
pins the transitive arithmetic implementation to the patched version for
[RUSTSEC-2026-0620](https://rustsec.org/advisories/RUSTSEC-2026-0620.html).
No direct curve API is used. Standard-library or existing hash/ZIP dependencies
cannot supply reviewed Ed25519 signing/verification; cryptography is delegated
to the backend selected by Contract Closure CC-07, never implemented in NSL.

[Upstream documentation](https://docs.rs/ed25519-dalek/3.0.0/ed25519_dalek/)
and the downloaded exact sources were reviewed. Only raw 32-byte seed/public-key
imports, raw 64-byte signatures, safe `Signer::sign` and `verify_strict` are used.
No legacy, hazmat, batch, RNG, digest/prehash, PKCS#8, PEM or serde feature is
enabled on the Ed25519 adapter. The resolved curve features are `digest` and
`zeroize`; the former is upstream's internal SHA-512 arithmetic dependency,
not a public NSL prehash API. Cargo's all-feature architecture guard rejects
unified `legacy_compatibility`/`hazmat` features on either Dalek crate.

The signing key's owned seed is zeroized by the enabled upstream feature.
Borrowed caller input remains the caller's responsibility. The wrapper never
exports private bytes, derives Debug for secret state, or exposes backend types.
Dalek's SIMD implementations and proc-macro/build helpers include reviewed
external unsafe code; NSL retains `forbid(unsafe_code)`. `rustc_version`/`semver`
are build-time compiler discovery, and `fiat-crypto` is a target-cfg arithmetic
alternative recorded by all-target metadata. The wrapper calls no filesystem,
network, key generation or extraction API.

On **2026-12-02**, OSV querybatch returned no advisory IDs for all nine exact
new package versions. `crates/nsl-package/ed25519-dependency-review.json` records
queries/results, provenance, versions, checksums, SPDX and resolved features.
All prior **46 external package records** remain identical; there are now **55**.
Preserve BSD-3-Clause notices/disclaimers, and the applicable MIT/Apache notices
when choosing those alternatives for multi-licensed packages.

| New package | Exact version | SPDX | Upstream |
| --- | --- | --- | --- |
| `curve25519-dalek` | `5.1.0` | `BSD-3-Clause` | [source](https://github.com/dalek-cryptography/curve25519-dalek/tree/main/curve25519-dalek) |
| `curve25519-dalek-derive` | `0.1.1` | `MIT/Apache-2.0` | [source](https://github.com/dalek-cryptography/curve25519-dalek) |
| `ed25519` | `3.0.0` | `Apache-2.0 OR MIT` | [source](https://github.com/RustCrypto/signatures) |
| `ed25519-dalek` | `3.0.0` | `BSD-3-Clause` | [source](https://github.com/dalek-cryptography/curve25519-dalek/tree/main/ed25519-dalek) |
| `fiat-crypto` | `0.3.0` | `MIT OR Apache-2.0 OR BSD-1-Clause` | [source](https://github.com/mit-plv/fiat-crypto) |
| `rustc_version` | `0.4.1` | `MIT OR Apache-2.0` | [source](https://github.com/djc/rustc-version-rs) |
| `semver` | `1.0.28` | `MIT OR Apache-2.0` | [source](https://github.com/dtolnay/semver) |
| `signature` | `3.0.0` | `Apache-2.0 OR MIT` | [source](https://github.com/RustCrypto/traits) |
| `subtle` | `2.6.1` | `BSD-3-Clause` | [source](https://github.com/dalek-cryptography/subtle) |

Cargo.lock SHA-256 (also chained to the preserved R10-S01 review):

```text
b02eb4944347b31abd49bf3c8d68fd16932186c2c5e5ae5bb9eaab7fee02b462
```


## R10-S03 cross-language crypto test graph

The native test example and fixture inventory reuse the existing `nsl-package`
Core/IR/backend dependencies. No manifest, workspace edge, external package,
feature, version or checksum changes. All **55 external package records** and
Cargo.lock remain byte-identical to R10-S02, with SHA-256:

```text
b02eb4944347b31abd49bf3c8d68fd16932186c2c5e5ae5bb9eaab7fee02b462
```

The live Python test tool uses only standard-library orchestration plus the
Oracle lock's exact cryptography 46.0.7 / cffi 2.1.1 / pycparser 3.12 installation.
CI installs those same versions for the test gate. No Python or Rust production
dependency update or new third-party action is introduced: the separate Oracle
checkout reuses the already pinned checkout action. The R10-S02 review and
actual unified-feature guard remain in force. Locked check, Clippy, architecture,
regression tests and frozen build verify the unchanged Rust graph.


## R10-S04 verified package / artifact graph

`nsl-trust` adds internal paths to `nsl-core`, `nsl-ir` and `nsl-package`. It reuses
Core credential/identity/UTC primitives and IR canonical encoding/SHA-256; no new
external dependency is necessary. Package has no reverse Trust edge. The guard
now forbids Trust from reaching Runtime/Compiler/Source/WRITE, and Package from
reaching Trust. A transitive negative test exercises that boundary.

All **55 external package records and resolved features** are unchanged. The
R10-S02 crypto dependency review is preserved and chained to the current lock by
`crates/nsl-trust/dependency-review.json`. The old R10-S03 live report is preserved;
only its current report's lock input digest is refreshed, with all 145 outcome
records asserted identical. Locked check, guard, Clippy, tests/doc tests and the
frozen build verify the graph. Cargo.lock SHA-256:

```text
d7eb94143bbf23619872277b7a8d5907ada4afb72adc5c51802e7dbd80be44de
```


## R10-S05 Runtime preflight graph

Runtime adds the permitted production edge to nsl-trust and a development-only
nsl-package edge for real signed regression setup. Trust/Package have no Runtime
reverse dependency. Core adds an integer UTC civil-microsecond getter with no
new dependency. All **55 external package records, checksums and resolved features**
remain unchanged. The R10-S04 review is preserved and chained by
`crates/nsl-trust/preflight-dependency-review.json`. The former live crypto report
is preserved separately; all 145 case outcome records are unchanged and only the
current lock input digest is updated. Locked checks, guards, Clippy, regression,
doc tests and frozen build verify the graph. Cargo.lock SHA-256:

```text
693333d0f67a39c7f623ba1b5b206f8878fae3377c2a3d5657c874a94ca2cddd
```
