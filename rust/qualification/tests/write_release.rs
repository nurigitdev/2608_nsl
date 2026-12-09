//! Compose the original public WRITE boundary assertions in one consumer so
//! complementary cases exercise the same native library instantiation.
//! The original files and their Oracle bytes remain immutable.
#![expect(
    clippy::duplicate_mod,
    reason = "Frozen fixture helpers retain their original per-suite nominal types"
)]
#[path = "release_support/admission_edges.rs"]
mod admission_edges;
#[path = "../../crates/nsl-runtime/tests/controlled_runtime.rs"]
mod controlled_runtime;
#[path = "../../crates/nsl-runtime/tests/controlled_write_gate.rs"]
mod controlled_write_gate;
#[path = "../../crates/nsl-write/tests/guard_support/mod.rs"]
mod guard_support;
#[path = "../../crates/nsl-write/tests/idempotency.rs"]
mod idempotency;
#[path = "../../crates/nsl-write/tests/invocation_support/mod.rs"]
mod invocation_support;
#[path = "../../crates/nsl-write/tests/post_write_verification.rs"]
mod post_write_verification;
#[path = "../../crates/nsl-write/tests/requested_support/mod.rs"]
mod requested_support;
#[path = "../../crates/nsl-write/tests/snapshot_metadata.rs"]
mod snapshot_metadata;
#[path = "../../crates/nsl-write/tests/support/mod.rs"]
mod support;
#[path = "../../crates/nsl-runtime/tests/trust_preflight.rs"]
mod trust_preflight;
#[path = "../../crates/nsl-runtime/tests/trust_support/mod.rs"]
mod trust_support;
#[path = "../../crates/nsl-write/tests/write_faults.rs"]
mod write_faults;
#[path = "../../crates/nsl-integration/tests/write_gate.rs"]
mod write_gate;
#[path = "../../crates/nsl-write/tests/write_guard.rs"]
mod write_guard;
#[path = "../../crates/nsl-write/tests/write_intents.rs"]
mod write_intents;
#[path = "../../crates/nsl-write/tests/write_invocation.rs"]
mod write_invocation;
#[path = "../../crates/nsl-write/tests/write_outcomes.rs"]
mod write_outcomes;
#[path = "../../crates/nsl-write/tests/write_requested.rs"]
mod write_requested;
