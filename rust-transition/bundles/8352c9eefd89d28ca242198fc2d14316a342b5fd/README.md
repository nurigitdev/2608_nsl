# R13-S05 qualified runtime bundles

Source: [`8352c9e`](https://github.com/nurigitdev/2608_nsl/commit/8352c9eefd89d28ca242198fc2d14316a342b5fd).
The files in each target directory are exact copies from that source's CI
artifacts. The binaries and transport tar files remain in GitHub Actions and
local ignored `dist/r13-s05-ci-final/`; their SHA-256 values and artifact IDs are
recorded here. These records are added separately from the commit built in CI.

| Target | Manifest | Transport SHA-256 |
| --- | --- | --- |
| Linux GNU | [runtime-manifest.json](x86_64-unknown-linux-gnu/runtime-manifest.json) | `799bdccaf39f61046fa76022c865ebb7d0457287a83feda96047aef2332fc981` |
| Windows MSVC | [runtime-manifest.json](x86_64-pc-windows-msvc/runtime-manifest.json) | `a44b93d398b9b6263ba51ad4606ba7beb5745f34d71c86aef8befeaf2469195d` |

Linux supports the approved glibc 2.31/Ubuntu 20.04 userspace baseline. Its ELF
maximum required glibc version is 2.30. The downloaded artifact passes the READ
smoke on the actual Ubuntu 20.04 development host and the independent pinned
minimal Ubuntu image. Both target transports reproduce byte for byte when the
same payload is encoded again. Windows executes the real release binary in CI.
The default READ mock host and frozen Oracle `28a949e` remain unchanged.

[CI evidence](ci-evidence.json) binds bundle, Python and Rust Linux/Windows
results to the exact source, plus the current 99.00% statement / 98.03% branch
Rust coverage counters with zero LLVM warnings. Statement is the approved Linux
LLVM executable-line proxy; Windows revalidates the portable measured inputs.

R13-S05 is complete. R13-S06 semantic parity freeze has not started; no Platform
admission lock or production cutover is asserted by this bundle record.
