# R13-S04 qualification consumer dependency review

This separate workspace is a test-only consumer. Its path dependencies resolve
only to the existing production crates under `rust/crates`; no production
manifest, dependency direction, API, feature declaration or lockfile changes.
The optional CLI `bridge-smoke` feature is used only by its already approved
synthetic acceptance host. The original default READ behavior is unchanged.

Direct numeric/hash/async/archive test dependencies reuse exact existing pins:
`num-bigint =0.4.8` (`std` only), `sha2 =0.11.1` (defaults off),
`tokio =1.54.1` (`rt`, `sync`, `time`, `test-util`), `zip =9.9.0` (defaults off).
The independent lock contains exactly the same **55 external name/version/
source/checksum records and resolved features** as the original all-feature
workspace. There are no new external packages. Package license, repository,
checksum and feature inventories are checked by `supply_chain.py`; the existing
upstream unsafe/build-script and license reviews in `rust/DEPENDENCIES.md`
continue to apply.

The RustSec database was cloned for this review and pinned to
[`35cac1c5054654c38bccc4e77818412dd03f1f3d`](https://github.com/RustSec/advisory-db/tree/35cac1c5054654c38bccc4e77818412dd03f1f3d).
All 25 advisory records for the resolved package names are evaluated against the
actual locked versions, including informational unsoundness notices. The locked
versions satisfy the recorded patched/unaffected ranges. Unsupported range
syntax fails closed; the checker does not claim general-purpose Cargo SemVer
support beyond its explicitly tested supported syntax.

The advisory inventory comes from `git ls-tree` at that exact commit, and each
record is read with `git cat-file blob <commit>:<path>`. The recorded SHA-256 is
over the committed upstream bytes. Checkout newline conversion, staged edits,
deleted files and untracked files cannot change the reviewed inventory or hashes.
The current HEAD must still match the pin; malformed committed envelopes,
package/record identity mismatches and Git lookup failures remain errors.

This follows the approved Windows CI correction: run `48260920931` passed its
native, Oracle, security and bounded campaign gates, then rejected a CRLF checkout
with `invalid advisory envelope`. A `core.autocrlf=true` checkout of the same
RustSec pin reproduced that error while the committed LF blob passed. The fix
reads the original Git bytes rather than rewriting or normalizing upstream data.
Five added Git-backed regression tests cover LF/CRLF equality, dirty/staged/
missing/untracked files, malformed committed records, direct-path selection and
Git failures; the existing affected-version and wrong-pin test also checks a
changed real HEAD. All six original tool tests remain represented.

The architecture guard runs against the production graph, and the qualification
consumer's own unsafe lint is `forbid`. Four actual Rust 1.99.1 compiler controls
verify safe code succeeds while an unsafe function, unsafe block and attempted
`allow(unsafe_code)` override all fail. These compile-only controls execute no
unsafe code.

The three composed public-boundary test adapters use a documented
`expect(clippy::duplicate_mod)` for immutable original fixture helpers. Their
per-suite nominal types must remain separate; rewriting the original fixture
modules is intentionally outside this adapter. This test-only structural lint
expectation changes no production lint and excludes no coverage. Other Clippy
warnings and an unfulfilled expectation remain failures under `-D warnings`.
