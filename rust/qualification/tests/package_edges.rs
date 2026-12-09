use nsl_core::{DataClassification, JsonLimits, TypeKind, TypeRef};
use nsl_ir::{
    Expression, ExpressionKind, LiteralValue, NsoCodec, NsoLimits, Statement, StatementKind,
    StaticAnalysis, SymbolSpec, artifact_sha256,
};
use nsl_package::*;
use std::io::{Cursor, Write};
use zip::{CompressionMethod, ZipWriter, write::SimpleFileOptions};
fn limits() -> NspCodecLimits {
    NspCodecLimits {
        archive: NspLimits {
            max_package_bytes: 65536,
            max_members: 8,
            max_member_bytes: 49152,
            max_total_uncompressed_bytes: 65536,
        },
        manifest: JsonLimits {
            max_bytes: 49152,
            max_depth: 64,
            max_nodes: 10000,
        },
        nso: NsoLimits {
            max_bytes: 49152,
            max_depth: 64,
            max_nodes: 10000,
        },
    }
}
fn expanding_artifact() -> (Vec<u8>, Vec<u8>) {
    let mut skill = NsoCodec::decode(
        include_bytes!("../../../compatibility/v0_2_1/nso/ir-1-0-canonical/expected.nso"),
        limits().nso,
    )
    .unwrap();
    skill.skill_id = "EXPANSION".into();
    skill.inputs.clear();
    skill.contexts.clear();
    skill.required_tools.clear();
    skill.outputs.clear();
    skill.features = ["LET".into(), "LIMITS".into()].into_iter().collect();
    let ty = TypeRef::new(TypeKind::Primitive("Decimal".into())).unwrap();
    skill.symbols = vec![SymbolSpec {
        symbol_id: "s0001".into(),
        name: "amount".into(),
        category: "VARIABLE".into(),
        type_info: ty.clone(),
        classification: DataClassification::Public,
    }];
    skill.body = vec![Statement {
        node_id: "stmt0001".into(),
        kind: StatementKind::Let {
            target_symbol_id: "s0001".into(),
            value: Expression {
                node_id: "expr0001".into(),
                type_info: ty,
                kind: ExpressionKind::Literal(LiteralValue::Decimal("1e30".parse().unwrap())),
            },
        },
    }];
    skill.analysis = StaticAnalysis {
        max_tool_calls: 0.into(),
        max_loop_iterations: 0.into(),
        max_emit_records: 0.into(),
        bounded: true,
    };
    skill.semantic_hash = skill
        .compute_semantic_sha256_with_limits(limits().nso)
        .unwrap();
    let canonical = NsoCodec::encode_with_limits(&skill, limits().nso).unwrap();
    let raw = String::from_utf8(canonical.clone())
        .unwrap()
        .replace(&format!("\"1{}\"", "0".repeat(30)), "\"1E+30\"")
        .into_bytes();
    assert!(raw.len() < canonical.len());
    assert_eq!(NsoCodec::decode(&raw, limits().nso).unwrap(), skill);
    (canonical, raw)
}
fn archive(members: &[(&str, &[u8])]) -> Vec<u8> {
    let mut writer = ZipWriter::new(Cursor::new(vec![]));
    for (name, bytes) in members {
        writer
            .start_file(
                *name,
                SimpleFileOptions::default()
                    .compression_method(CompressionMethod::Stored)
                    .last_modified_time(zip::DateTime::default())
                    .system(zip::System::Unix)
                    .unix_permissions(0o100644),
            )
            .unwrap();
        writer.write_all(bytes).unwrap();
    }
    writer.finish().unwrap().into_inner()
}
#[test]
fn nso_normalization_cannot_expand_past_builder_decoder_or_member_budgets() {
    let (canonical, raw) = expanding_artifact();
    let good = NspBuilder::build(&[&canonical], limits()).unwrap();
    let mut entry = good.manifest().skills()[0].clone();
    entry.artifact_sha256 = artifact_sha256(&raw).to_string();
    entry.size_bytes = (raw.len() as i64).into();
    let manifest = NspManifest::create(vec![entry.clone()], limits().manifest)
        .unwrap()
        .encode(limits().manifest)
        .unwrap();
    let bytes = archive(&[("manifest.json", &manifest), (&entry.path, &raw)]);
    let mut tight = limits();
    tight.nso.max_bytes = raw.len();
    let built = NspBuilder::build(&[&raw], tight).unwrap_err();
    assert_eq!(built.kind, NspErrorKind::NsoLimit);
    assert_eq!(built.path, "$.artifact");
    let decoded = NspCodec::decode(&bytes, tight).unwrap_err();
    assert_eq!(decoded.kind, NspErrorKind::NsoLimit);
    assert_eq!(decoded.path, "$.artifact");
    let mut tight = limits();
    tight.archive.max_member_bytes = raw.len();
    let error = NspBuilder::build(&[&raw], tight).unwrap_err();
    assert_eq!(error.kind, NspErrorKind::PackageLimit);
    assert_eq!(error.path, "$.artifact");
    assert!(NspCodec::decode(&bytes, limits()).is_err());
}
#[test]
fn signed_content_reencoding_preserves_exact_container_and_authenticates_separately() {
    let (canonical, _) = expanding_artifact();
    let signer = Ed25519PackageSigner::new("synthetic-release-key".into(), &[0x13; 32]).unwrap();
    let unsigned = NspBuilder::build(&[&canonical], limits()).unwrap();
    let signature =
        NspSignatureMetadata::create(unsigned.package_hash(), &signer, limits().manifest).unwrap();
    let signed =
        NspBuilder::build_with_signature(&[&canonical], Some(&signature), limits()).unwrap();
    let decoded = NspCodec::decode(signed.data(), limits()).unwrap();
    assert_eq!(
        NspCodec::encode(&decoded, limits()).unwrap().data(),
        signed.data()
    );
    let keys = Ed25519TrustStore::new(
        [(
            signer.key_id().to_string(),
            signer.public_key_bytes().to_vec(),
        )]
        .into(),
    )
    .unwrap();
    assert!(
        NspVerifier::new(NspVerificationPolicy::production(), limits(), Some(&keys))
            .verify(signed.data())
            .is_ok()
    );
    assert!(
        NspVerifier::new(NspVerificationPolicy::production(), limits(), None)
            .verify(signed.data())
            .is_err()
    );
}
