use nsl_audit::*;
use nsl_core::*;
use nsl_ir::*;

#[test]
fn risk_policy_runtime_collections_cover_empty_and_all_six_levels() {
    let all = [
        RiskLevel::R0,
        RiskLevel::R1,
        RiskLevel::R2,
        RiskLevel::R3,
        RiskLevel::R4,
        RiskLevel::R5,
    ];
    for count in [0, 1, 5, 6, 7, 10_000] {
        let levels = (0..count).map(|i| all[i % all.len()]).collect::<Vec<_>>();
        let result = nsl_write::RiskAcceptancePolicy::new(levels);
        if count == 0 {
            assert!(result.is_err());
        } else {
            let policy = result.unwrap();
            assert_eq!(policy.accepted_levels().len(), count.min(6));
            for level in &all[..count.min(6)] {
                assert!(policy.accepts(*level));
            }
        }
    }
}

#[test]
fn every_named_type_constructor_rejects_empty_names() {
    for kind in [
        TypeKind::Primitive(String::new()),
        TypeKind::Domain(String::new()),
        TypeKind::Record {
            name: String::new(),
            fields: vec![],
        },
        TypeKind::Enum {
            name: String::new(),
            values: vec![],
        },
    ] {
        assert_eq!(TypeRef::new(kind), Err(TypeError::EmptyTypeName));
    }
}

#[test]
fn high_classification_audit_metadata_requires_an_object_and_preserves_state() {
    let sink = InMemoryAuditSink::default();
    let mut recorder = AuditRecorder::new(
        &sink,
        AuditPolicy::default(),
        AuditCorrelation::default(),
        JsonLimits {
            max_bytes: 100_000,
            max_depth: 64,
            max_nodes: 10_000,
        },
    )
    .unwrap();
    for metadata in [
        AuditInput::Bool(false),
        AuditInput::Text("synthetic".into()),
        AuditInput::Array(vec![]),
    ] {
        let error = recorder
            .emit(
                "TEST",
                &AuditInput::Object(vec![]),
                DataClassification::Confidential,
                None,
                Some(&metadata),
            )
            .unwrap_err();
        assert_eq!(error.kind, AuditErrorKind::Schema);
        assert_eq!(recorder.sequence().as_str(), "0");
        assert!(recorder.previous_event_hash().is_none());
        assert!(sink.events().unwrap().is_empty());
    }
    recorder
        .emit(
            "TEST",
            &AuditInput::Object(vec![]),
            DataClassification::Confidential,
            None,
            Some(&AuditInput::Object(vec![])),
        )
        .unwrap();
    assert_eq!(recorder.sequence().as_str(), "1");
}

#[test]
fn borrowed_nso_string_budget_rejects_before_projection() {
    let limits = NsoLimits {
        max_bytes: 100_000,
        max_depth: 64,
        max_nodes: 10_000,
    };
    let mut model = NsoCodec::decode(
        include_bytes!("../../../../compatibility/v0_2_1/nso/ir-1-0-canonical/expected.nso"),
        limits,
    )
    .unwrap();
    for (limit, expected) in [
        (
            NsoLimits {
                max_bytes: 0,
                ..limits
            },
            NsoLimit::Bytes,
        ),
        (
            NsoLimits {
                max_nodes: 0,
                ..limits
            },
            NsoLimit::Nodes,
        ),
        (
            NsoLimits {
                max_depth: 3,
                ..limits
            },
            NsoLimit::Depth,
        ),
        (
            NsoLimits {
                max_nodes: 1,
                ..limits
            },
            NsoLimit::Nodes,
        ),
        (
            NsoLimits {
                max_nodes: 2,
                ..limits
            },
            NsoLimit::Nodes,
        ),
        (
            NsoLimits {
                max_depth: 4,
                ..limits
            },
            NsoLimit::Depth,
        ),
    ] {
        assert_eq!(
            NsoCodec::encode_with_limits(&model, limit),
            Err(NsoCodecError::Limit(expected))
        );
    }
    let mut wide = model.clone();
    wide.limits.tool_calls = "9".repeat(4300).parse().unwrap();
    assert!(NsoCodec::encode_with_limits(&wide, limits).is_ok());
    wide.limits.tool_calls = "9".repeat(4301).parse().unwrap();
    assert_eq!(
        NsoCodec::encode_with_limits(&wide, limits),
        Err(NsoCodecError::IntegerTooWide)
    );
    let StatementKind::Let { value, .. } = &mut model.body[0].kind else {
        panic!("fixture LET")
    };
    value.kind = ExpressionKind::Literal(LiteralValue::String("x".repeat(65)));
    value.type_info = TypeRef::new(TypeKind::Primitive("String".into())).unwrap();
    assert!(NsoCodec::encode_with_limits(&model, limits).is_ok());
    assert_eq!(
        NsoCodec::encode_with_limits(
            &model,
            NsoLimits {
                max_bytes: 64,
                ..limits
            }
        ),
        Err(NsoCodecError::Limit(NsoLimit::Bytes))
    );
}
