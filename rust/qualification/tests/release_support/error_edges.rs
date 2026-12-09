use nsl_compiler::bounds::{BoundDiagnostic, BoundDiagnosticKind, BoundError};
use nsl_compiler::includes::IncludeError;
use nsl_compiler::types::TypeCheckError;
use nsl_compiler::write_safety::WriteSafetyError;
use nsl_compiler::{CompileError, CompilerDiagnostic, CompilerOutputLimit};
use nsl_contract::ContractEncodingError;
use nsl_core::TypeError;
use nsl_ir::{NsoCodecError, NsoLimit};
use nsl_source::{SourceFile, SourcePosition, SourceSpan};
use std::error::Error;

#[test]
fn public_compile_error_chains_preserve_typed_causes_and_codeless_boundaries() {
    let source = SourceFile::from_text("error.ns", "x", None).unwrap();
    let span = SourceSpan::new(
        source.source_id().clone(),
        SourcePosition::new(0, 1, 1).unwrap(),
        SourcePosition::new(1, 1, 2).unwrap(),
    )
    .unwrap();
    let errors = [
        CompileError::Type(TypeCheckError::InvalidResolution),
        CompileError::Safety(WriteSafetyError::InvalidApprovalAnalysis),
        CompileError::Contract(ContractEncodingError::Type(TypeError::InternalOptional)),
        CompileError::Codec(NsoCodecError::SourceManifestMismatch),
        CompileError::Include(IncludeError::Manifest(
            NsoCodecError::SourceManifestMismatch,
        )),
        CompileError::Bounds(BoundError::Diagnostic(Box::new(BoundDiagnostic {
            kind: BoundDiagnosticKind::ToolCalls,
            message: "tool budget exceeded".into(),
            span: span.clone(),
            logical_path: Some("error.ns".into()),
            snippet: Some("x".into()),
        }))),
        CompileError::OutputLimit(CompilerOutputLimit {
            limit: NsoLimit::Bytes,
            span: span.clone(),
        }),
        CompileError::Diagnostic(Box::new(CompilerDiagnostic {
            code: "NSL-E6101",
            phase: "BOUNDS",
            message: "tool budget exceeded".into(),
            span,
            logical_path: Some("error.ns".into()),
            snippet: Some("x".into()),
        })),
        CompileError::InvalidModel("invalid model"),
    ];
    for error in errors {
        let text = error.to_string();
        assert!(!text.is_empty());
        assert_eq!(
            error.source().is_none(),
            matches!(error, CompileError::InvalidModel(_))
        );
        let mut depth = 0;
        let mut cause = error.source();
        while let Some(next) = cause {
            assert!(!next.to_string().is_empty());
            depth += 1;
            assert!(depth < 8);
            cause = next.source();
        }
        if matches!(
            error,
            CompileError::OutputLimit(_) | CompileError::InvalidModel(_)
        ) {
            assert!(error.diagnostic().is_none());
        }
    }
}
