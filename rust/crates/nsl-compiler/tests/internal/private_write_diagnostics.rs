use super::*;

#[test]
fn every_write_safety_code_and_message_matches_the_fixed_oracle_table() {
    // Oracle 28a949e, nsl/compiler.py:253-317. Earlier Rust constructor guards
    // make some cases unreachable through the public compilation pipeline;
    // their stable diagnostic mapping is still a compatibility contract.
    for (kind, code, message) in [
        (
            WriteSafetyDiagnosticKind::TooManyWrites,
            "NSL-E5202",
            "only one WRITE is allowed per skill in NSL-0.2-STRICT",
        ),
        (
            WriteSafetyDiagnosticKind::WriteInForeach,
            "NSL-E5201",
            "WRITE is not allowed inside FOREACH in NSL-0.2-STRICT",
        ),
        (
            WriteSafetyDiagnosticKind::UndeclaredTool,
            "NSL-E2201",
            "tool not declared in requires: TEST.WRITE",
        ),
        (
            WriteSafetyDiagnosticKind::WriteCapability,
            "NSL-E5401",
            "WRITE requires a WRITE tool contract: TEST.WRITE",
        ),
        (
            WriteSafetyDiagnosticKind::UnsupportedOperation,
            "NSL-E5404",
            "unsupported WRITE operation: TEST.WRITE",
        ),
        (
            WriteSafetyDiagnosticKind::AtomicityRequired,
            "NSL-E5402",
            "WRITE tool must be ATOMIC: TEST.WRITE",
        ),
        (
            WriteSafetyDiagnosticKind::IdempotencyRequired,
            "NSL-E5403",
            "WRITE tool must require idempotency: TEST.WRITE",
        ),
        (
            WriteSafetyDiagnosticKind::RiskMetadataRequired,
            "NSL-E5405",
            "WRITE tool risk metadata is invalid: TEST.WRITE",
        ),
    ] {
        let kind = std::hint::black_box(kind);
        assert_eq!(kind.code(), code);
        assert_eq!(kind.message("TEST.WRITE"), message);
    }
}
