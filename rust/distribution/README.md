# R13-S05 Rust runtime bundle

The builder exports the caller's full source commit with `git archive` and builds
the existing runner with Rust **1.99.1**, Edition **2024**, `--locked --offline
--release --no-default-features`. The two native targets are
`x86_64-unknown-linux-gnu` and `x86_64-pc-windows-msvc`.

Each bundle directory contains exactly:

```text
nsl-rs-runtime-bundle/
  nsl-rs-runner[.exe]
  runtime-manifest.json
  runtime-manifest.sha256
  compatibility-manifest.json
```

The runtime manifest binds repository, source commit/tree, full `rustc -vV`
identity, Cargo version, target, Cargo.lock digest, binary name/size/SHA-256,
builder/support-file digests, explicit build flags, build environment and commit epoch. Implementation `0.2.1`,
language `0.1`/`0.2`, IR `1.0`/`1.1`, strict profile and public wire `1.0` versions
are separate fields. The original corpus manifest is copied byte for byte; its
version/hash, frozen Python Oracle lock hash and three qualified full-corpus
manifest hashes are bound by the runtime manifest.

The runner uses the existing `DEVELOPMENT_MOCK` READ host. The manifest declares
that host profile explicitly and no live WRITE provider. `bridge-smoke` is not
enabled. Native Controlled WRITE semantics remain covered by the existing
quality gates. Runtime bundle construction is separate from R13-S06 parity
freeze and R14 Platform admission, production hosting and cutover.

The existing corpus validator verifies every case/reference and canonical NSO
before building. The source executable, copied executable and executable
extracted from the transport tar all run the existing READ example and must
produce its exact Result bytes, without stderr. The inner USTAR transport fixes
member order, source-commit mtime, uid/gid and modes and preserves the Linux
executable bit through GitHub Actions' outer ZIP. Two encodings of identical
payload bytes have identical hashes. This does not assert bit reproducibility
of independent compiler/linker invocations or identical binaries across targets.

An existing output directory, tar or report is never overwritten. The standalone
inspector requires a manifest digest from a trusted caller and checks the exact
four members, regular-file constraints, binary and compatibility hashes, source
and version identities, toolchain and feature claims. The checksum beside an
artifact is an integrity aid; Platform trust and admission records belong to R14.

## Approved Linux ABI baseline

The supported GNU Linux baseline is **glibc 2.31 / Ubuntu 20.04 userspace**.
The first CI bundle from `745bfed` linked on Ubuntu 26.04 and required
`GLIBC_2.32`, `GLIBC_2.33` and `GLIBC_2.34`; executing the downloaded artifact on
the actual Ubuntu 20.04/glibc 2.31 development host failed before runner startup.
That bundle remains historical evidence and is not the qualified distribution.
The user approved retaining the GNU target and adding the glibc 2.31 build,
manifest identity and execution gate.

[linux-build-environment.json](linux-build-environment.json) pins both OCI
manifest digests and amd64 image configuration IDs: Docker Official Images
`buildpack-deps:focal` for GCC 9.4.0/binutils 2.34 linking, and the independent
minimal `ubuntu:20.04` image for execution. No APT installation is performed.
All 419 installed build packages are bound by
[linux-build-packages.tsv](linux-build-packages.tsv) and verified before use.
Rust 1.99.1 is mounted read-only from the selected host toolchain; only the Cargo
registry is copied into a private cache. Build and smoke containers have no
network, a read-only root filesystem, dropped capabilities and no host credentials.

Before publication, `readelf` in the pinned build image checks every required
`GLIBC_*` version, the GNU interpreter and permitted baseline system libraries.
Versions above 2.31, unknown/private GLIBC tags and unexpected libraries/loaders
fail closed. The manifest separately records the supported floor and the actual
maximum required symbol version, plus both image identities and the policy hash.
The producer and extracted transport binary must execute the existing READ Job
in the minimal Ubuntu 20.04 image with exact Result bytes. This is a userspace
compatibility check sharing the Docker host kernel; the downloaded Linux artifact
is also tested on the actual Ubuntu 20.04 development host before completion.
Windows retains the native MSVC build and records its native OS identity.

Docker image-store representations are normalized only after verifying the
original OCI index bytes, its unique linux/amd64 child manifest and the original
configuration digest. [Moby's containerd implementation](https://github.com/moby/moby/blob/master/daemon/containerd/image_inspect.go)
reports the target descriptor as `.Id`; classic Docker reports the config digest.
The frozen image pins, configuration digests, package inventory and ABI checks
remain identical on both stores. Raw OCI identity proofs are preserved in
`images/*.oci` and hashed in the build-support manifest.

The 25 tool tests cover the original bundle contract and the added ABI/version,
image identity, package inventory, loader and offline container boundaries.

From the repository root, after installing the existing development and corpus
tool requirements and fetching the locked Cargo dependencies:

```bash
.venv/bin/python -I -B -m unittest discover -s rust/distribution/tests -v
.venv/bin/python -I -B rust/distribution/build_bundle.py build \
  --commit FULL_COMMIT --target x86_64-unknown-linux-gnu \
  --output dist/local/nsl-rs-runtime-bundle \
  --archive dist/local/runtime-bundle.tar --report dist/local/bundle-report.json
.venv/bin/python -I -B rust/distribution/build_bundle.py verify \
  --bundle dist/local/nsl-rs-runtime-bundle --expected-manifest-sha256 TRUSTED_DIGEST
```

The separate [bundle workflow](../../.github/workflows/nsl-rust-bundle.yml) tests,
builds and smoke-tests both targets. The original Rust/Python quality workflows
continue to evaluate the same source commit. Generated binaries/logs stay in
ignored `dist/` and `test/`; immutable manifests and CI evidence summaries are
recorded under `rust-transition/bundles/<source-commit>/<target>/`.

| Requirement | Slice status | Verification | Evidence |
| --- | --- | --- | --- |
| NSL-RUST-ART-001 | Implemented in R13-S05 builder | R13-S05-ID | Git archive, pinned toolchain/target/lock/binary and OS/ABI/image manifest |
| NSL-RUST-ART-002 | Implemented in R13-S05 builder | R13-S05-VERSION | Separate version fields and both-target unit tests |
| NSL-RUST-ART-003 | Implemented in R13-S05 builder | R13-S05-CORPUS | Existing corpus verifier, exact manifest copy and hash |
| NSL-RUST-ART-004 | Local bundle inspection implemented; Platform admission deferred to R14 | R13-S05-TAMPER | Binary/manifest/corpus mutation and external-digest tests |
| NSL-RUST-ART-005 | Bundle entries immutable; Platform admission lock deferred to R14 | R13-S05-IMMUTABLE | Existing directory/tar/report refusal; no runtime admission lock added |
| NSL-RUST-ART-006 | Preserved in R13-S05 | R13-S05-ORACLE | Original `python-oracle-lock.json` and wheel identity retained |
| NSL-RUST-ART-007 | Implemented build identity in R13-S05 | R13-S05-CI | Per-commit manifests, pinned image/package identity, ELF ABI rejection and Ubuntu 20.04/native READ smoke |
