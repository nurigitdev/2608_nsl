# R10-S05 Runtime trust preflight security review

The baseline stays `28a949ec96581cbdc52c8133527b23bb5b72ee0a`. This review covers
the host trust configuration, bounded identity validation and Runtime entry points.

## Authority and ordering

`ExecutionTrustProfile` owns a validated immutable specification. Production
requires explicit package/artifact/semantic identities, policy, nonempty publisher
and key allowlists and a 1..31,536,000-second maximum age. Development unsigned
WRITE requires explicit permission. The existing canonical hashes pin Skill
version/build identity; no invented lifecycle field is added to IR or the profile.
Trust status must be VERIFIED. Current key/publisher revocation is represented by
the trusted host's current allowlists/profile, not inferred from old evidence.

`RuntimePreflightValidator` first re-encodes/re-hashes the canonical artifact and
recomputes semantic identity. It then applies the Oracle's ordered checks for
trust status, package identity/bindings, artifact/semantic bindings, policy,
publisher, signing key, future verification time and half-open expiry. READ-only
unsigned artifacts preserve Oracle NOT_REQUIRED behavior. Signed READ artifacts
still receive the full trust checks. Reasons and safe blocked messages match.

Runtime adds the permitted Runtime→Trust edge; Trust/Package cannot reach Runtime.
`RuntimeTrustConfiguration` owns immutable Arc snapshots of the R10-S04 artifact
and profile plus an explicit UTC check time. Ordinary structural admission and
principal authorization retain their prior order; trust admission precedes
input/context binding, statement execution and tool effects. Missing configuration
cannot authorize Production WRITE or implicit development WRITE.

The profile environment must match Runtime's configured environment. After the
Oracle validator, profile tenant is bound to the actual principal/context and
the complete execution SkillObject must match the configured artifact. This
includes version and build/artifact identity, so a different object cannot borrow
a valid proof. Environment mismatch is a codeless typed binding error at
`$.profile.environment`; tenant/Skill mismatch retain the existing Oracle wrapper
reason codes. The trusted host owns environment, UTC clock, current profile and
the signature-verifier port. None is accepted as a language-level assertion.

Approval resume revalidates against `ControlledWriteOptions.now`, not the initial
configuration's timestamp, before intent construction, current policy, idempotency
reservation, durable requested storage or WRITE invocation. The original resumed
context/evidence remains observable on failure; no automatic retry is added.
The old `ControlledHostEvidence.trust_valid` boolean can conservatively deny a
guard decision but cannot create trust or bypass artifact/profile admission.

## Typed bounds and approved Oracle behavior

The user approved an expiry overflow mapping for this Slice. Python datetime
addition at the UTC maximum can raise OverflowError without a reason code.
Rust compares exact civil microseconds and explicitly rejects a computed expiry
beyond year 9999 with `ExpiryOverflow { path: "$.trust.verified_at" }`, also without
a reason/diagnostic code. Future-evidence rejection and all preceding reason-code
checks keep their priority. At the last representable expiry, 1µs before is valid
and the exact boundary is stale. Gregorian common-leap, century and UTC-range
tests cover the Core integer conversion; all arithmetic fits i64 under validated
age/date bounds. No floating-point time or panic/fallback acceptance is used.

Canonical bytes/depth/nodes remain caller-supplied NsoLimits. Exhaustion is a
codeless typed resource error. The existing 256 KiB stack and 16-level execution
tests remain in place; context-owning async futures stay heap-pinned.

Profile text fields reuse Core's credential screening. Oracle's frozenset
allowlist constructor checks nonblank strings but its credential walker does not
traverse frozensets. That observable constructor rule is retained. Actual package
trust IDs still pass the unchanged R10-S04 credential boundary, and mismatching
allowlist entries cannot authenticate an artifact. Profile Debug shows only
environment/counts; allowlist contents are not echoed into evidence/errors.
Preflight evidence exposes only the Oracle fields; errors retain no input or
backend error chain. No Runtime IR field, wire result schema, credential access,
transport or external dependency is introduced.

## Tests and continuity

The 83-case original Oracle corpus includes profile boundaries, READ/WRITE policy
matrices, evidence/results, exact reasons/messages, tamper defense, precedence,
future time, microsecond expiry and the single approved overflow mapping. Invalid
object mutation is exercised only in a private cfg(test) child module; it does
not expose a public constructor that can forge signed artifact provenance.
Two independent Oracle exports produce identical corpus bytes and SHA-256.

Runtime tests use actual signed synthetic artifacts and assert zero policy,
reservation, durable-storage and WRITE calls for trust failures, including stale
and future evidence on resume. Explicit unsigned development remains supported.
All original READ/pre-WRITE/Controlled WRITE observations remain intact with real
test admission inputs. One old raw-model zero declared EMIT-budget scenario is
now checked as canonical admission rejection: the frozen Oracle NSO encoder also
rejects zero. Positive suffix-budget/commit tests and existing statement/resource
zero-boundary tests remain. No frozen observation was rewritten to hide a drift.

R10-S04's live crypto report is preserved byte-for-byte separately. The current
report changes only Cargo.lock's input digest; all 145 outcome records remain
identical. The existing Ed25519 strict weak-key difference is unchanged. The
dependency inventory records unchanged identities/checksums/features for all
55 external packages. Runtime→Trust and development-only Runtime→Package are
the only new dependency edges. Frozen Python source, lock and SRS remain intact.
