#![allow(dead_code)]
use crate::support::*;
use nsl_cli::*;
use nsl_contract::*;
use nsl_core::*;
use nsl_integration::*;
use nsl_ir::NsoLimits;
use nsl_package::*;
pub fn rows() -> Vec<ValueData> {
    include_str!("../fixtures/worker/oracle.jsonl")
        .lines()
        .map(|s| json(s.as_bytes()))
        .collect()
}
pub fn catalog() -> ToolContractCatalog {
    ToolContractCatalog::new(vec![
        ToolContract::new(ToolContractSpec {
            tool_id: "TEST.READ".into(),
            version: "1.0.0".into(),
            capability: "READ".into(),
            input_types: vec![(
                "x".into(),
                TypeRef::new(TypeKind::Primitive("Int".into())).unwrap(),
            )],
            output_type: TypeRef::new(TypeKind::Primitive("Int".into())).unwrap(),
            required_scope: "read".into(),
            output_classification: DataClassification::Internal,
            options: ToolContractOptions::default(),
        })
        .unwrap(),
    ])
    .unwrap()
}
pub fn limits() -> NspCodecLimits {
    NspCodecLimits {
        archive: NspLimits {
            max_package_bytes: 8_388_608,
            max_members: 128,
            max_member_bytes: 8_388_608,
            max_total_uncompressed_bytes: 8_388_608,
        },
        manifest: runner_limits().json,
        nso: NsoLimits {
            max_bytes: 8_388_608,
            max_depth: 128,
            max_nodes: 100_000,
        },
    }
}
pub fn package(r: &ValueData) -> VerifiedNspPackage {
    NspVerifier::new(
        NspVerificationPolicy::new(NspEnvironment::Development, true).unwrap(),
        limits(),
        None,
    )
    .verify(&unhex(text(at(r, "package_hex"))))
    .unwrap()
}
pub fn sink() -> InMemoryProgressSink {
    InMemoryProgressSink::new(ProgressSinkLimits {
        max_events: 100,
        max_streams: 10,
        max_bytes: 100_000,
    })
}
