//! Original public Core/front-end/IR assertions share one library instantiation.
#![expect(
    clippy::duplicate_mod,
    reason = "Frozen fixture helpers retain their original per-suite nominal types"
)]
#[path = "../../crates/nsl-audit/tests/audit_oracle.rs"]
mod audit_oracle;
#[path = "../../crates/nsl-compiler/tests/approval_boundaries.rs"]
mod compiler_approval_boundaries;
#[path = "../../crates/nsl-compiler/tests/approval_oracle.rs"]
mod compiler_approval_oracle;
#[path = "../../crates/nsl-compiler/tests/bound_boundaries.rs"]
mod compiler_bound_boundaries;
#[path = "../../crates/nsl-compiler/tests/bound_oracle.rs"]
mod compiler_bound_oracle;
#[path = "../../crates/nsl-compiler/tests/compiler_boundaries.rs"]
mod compiler_compiler_boundaries;
#[path = "../../crates/nsl-compiler/tests/compiler_full_gate.rs"]
mod compiler_compiler_full_gate;
#[path = "../../crates/nsl-compiler/tests/compiler_oracle.rs"]
mod compiler_compiler_oracle;
#[path = "../../crates/nsl-compiler/tests/include_boundaries.rs"]
mod compiler_include_boundaries;
#[path = "../../crates/nsl-compiler/tests/include_oracle.rs"]
mod compiler_include_oracle;
#[path = "../../crates/nsl-compiler/tests/r4_include_gate.rs"]
mod compiler_r4_include_gate;
#[path = "../../crates/nsl-compiler/tests/symbol_boundaries.rs"]
mod compiler_symbol_boundaries;
#[path = "../../crates/nsl-compiler/tests/symbol_oracle.rs"]
mod compiler_symbol_oracle;
#[path = "../../crates/nsl-compiler/tests/type_boundaries.rs"]
mod compiler_type_boundaries;
#[path = "../../crates/nsl-compiler/tests/type_oracle.rs"]
mod compiler_type_oracle;
#[path = "../../crates/nsl-compiler/tests/write_safety_boundaries.rs"]
mod compiler_write_safety_boundaries;
#[path = "../../crates/nsl-compiler/tests/write_safety_oracle.rs"]
mod compiler_write_safety_oracle;
#[path = "../../crates/nsl-contract/tests/identity_oracle.rs"]
mod contract_identity_oracle;
#[path = "../../crates/nsl-contract/tests/model_oracle.rs"]
mod contract_model_oracle;
#[path = "../../crates/nsl-core/tests/core_gate.rs"]
mod core_core_gate;
#[path = "../../crates/nsl-core/tests/decimal_money.rs"]
mod core_decimal_money;
#[path = "../../crates/nsl-core/tests/identity.rs"]
mod core_identity;
#[path = "../../crates/nsl-core/tests/json_decode.rs"]
mod core_json_decode;
#[path = "../../crates/nsl-core/tests/redaction_oracle.rs"]
mod core_redaction_oracle;
#[path = "../../crates/nsl-core/tests/status_oracle.rs"]
mod core_status_oracle;
#[path = "../../crates/nsl-core/tests/utc_instant.rs"]
mod core_utc_instant;
#[path = "../../crates/nsl-core/tests/value_model.rs"]
mod core_value_model;
#[path = "release_support/error_edges.rs"]
mod error_edges;
#[path = "../../crates/nsl-ir/tests/oracle_model.rs"]
mod ir_oracle_model;
#[path = "release_support/release_edges.rs"]
mod release_edges;
#[path = "../../crates/nsl-source/tests/lexer_oracle.rs"]
mod source_lexer_oracle;
#[path = "../../crates/nsl-source/tests/parser_boundaries.rs"]
mod source_parser_boundaries;
#[path = "../../crates/nsl-source/tests/parser_oracle.rs"]
mod source_parser_oracle;
#[path = "../../crates/nsl-source/tests/r4_fuzz.rs"]
mod source_r4_fuzz;
#[path = "../../crates/nsl-source/tests/r4_source_boundaries.rs"]
mod source_r4_source_boundaries;
#[path = "../../crates/nsl-source/tests/source_oracle.rs"]
mod source_source_oracle;
// The original roundtrip inventory uses its package's compile-time manifest
// directory and remains in the complete, unchanged workspace test execution.
