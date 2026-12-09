//! Original READ and public wire boundaries, composed without source edits.
#![expect(
    clippy::duplicate_mod,
    reason = "Frozen fixture helpers retain their original per-suite nominal types"
)]
#[path = "../../crates/nsl-runtime/tests/approval_models.rs"]
mod approval_models;
#[path = "../../crates/nsl-runtime/tests/boundaries.rs"]
mod boundaries;
#[path = "../../crates/nsl-runtime/tests/check_boundaries.rs"]
mod check_boundaries;
#[path = "../../crates/nsl-runtime/tests/check_oracle.rs"]
mod check_oracle;
#[path = "../../crates/nsl-runtime/tests/checkpoint_support/mod.rs"]
mod checkpoint_support;
#[path = "../../crates/nsl-runtime/tests/checkpoints.rs"]
mod checkpoints;
#[path = "../../crates/nsl-runtime/tests/context_oracle.rs"]
mod context_oracle;
#[path = "../../crates/nsl-runtime/tests/expression_boundaries.rs"]
mod expression_boundaries;
#[path = "../../crates/nsl-runtime/tests/expression_oracle.rs"]
mod expression_oracle;
#[path = "../../crates/nsl-runtime/tests/expression_support/mod.rs"]
mod expression_support;
#[path = "../../crates/nsl-runtime/tests/guard_oracle.rs"]
mod guard_oracle;
#[path = "../../crates/nsl-runtime/tests/model_oracle.rs"]
mod model_oracle;
#[path = "../../crates/nsl-runtime/tests/read_boundaries.rs"]
mod read_boundaries;
#[path = "../../crates/nsl-runtime/tests/read_oracle.rs"]
mod read_oracle;
#[path = "../../crates/nsl-runtime/tests/read_support/mod.rs"]
mod read_support;
#[path = "../../crates/nsl-runtime/tests/runtime_gate.rs"]
mod runtime_gate;
#[path = "../../crates/nsl-runtime/tests/snapshot_oracle.rs"]
mod snapshot_oracle;
#[path = "../../crates/nsl-runtime/tests/support/mod.rs"]
mod support;
// Statement fixtures bind their own nominal helper types and keep running in
// the unchanged workspace suite rather than being duplicated here.
#[path = "release_support/checkpoint_edges.rs"]
mod checkpoint_edges;
#[path = "../../crates/nsl-runtime/tests/suspensions.rs"]
mod suspensions;
#[path = "../../crates/nsl-runtime/tests/timeout_oracle.rs"]
mod timeout_oracle;
#[path = "../../crates/nsl-runtime/tests/tool_boundaries.rs"]
mod tool_boundaries;
#[path = "../../crates/nsl-runtime/tests/tool_oracle.rs"]
mod tool_oracle;
#[path = "release_support/typed_edges.rs"]
mod typed_edges;
#[path = "../../crates/nsl-integration/tests/wire_boundaries.rs"]
mod wire_boundaries;
#[path = "../../crates/nsl-integration/tests/wire_oracle.rs"]
mod wire_oracle;
#[path = "../../crates/nsl-integration/tests/wire_support/mod.rs"]
mod wire_support;
