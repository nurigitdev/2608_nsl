#[path = "../../../crates/nsl-runtime/tests/checkpoint_support/mod.rs"]
mod h;
use nsl_core::*;
use nsl_runtime::*;
use std::collections::BTreeMap;

#[test]
fn checkpoint_metadata_constructor_enforces_its_own_byte_and_version_bounds() {
    let checkpoint = h::base();
    let mut limits = h::limits();
    limits.outer.max_bytes = 1;
    assert_eq!(
        ExecutionCheckpoint::create(checkpoint.metadata().clone(), limits)
            .unwrap_err()
            .kind,
        CheckpointErrorKind::Limit(JsonLimit::Bytes)
    );
    let mut spec = checkpoint.metadata().clone();
    spec.checkpoint_version = 0.into();
    let error = ExecutionCheckpoint::create(spec, h::limits()).unwrap_err();
    assert_eq!(error.kind, CheckpointErrorKind::Invalid);
    assert_eq!(error.path, "$.checkpoint_version");
    assert!(ExecutionCheckpoint::create(checkpoint.metadata().clone(), h::limits()).is_ok());
}

#[test]
fn capture_value_type_and_journal_budget_edges_are_codeless_and_atomic() {
    for value in [
        Value::Decimal("1.2500".parse().unwrap()),
        Value::Money(Money::new(
            "12.500".parse().unwrap(),
            "KRW".parse().unwrap(),
        )),
        Value::Record(BTreeMap::from([("field".into(), Value::Int(123.into()))])),
    ] {
        let mut ctx = h::context("1-1", "empty", "0");
        let ty = match value {
            Value::Decimal(_) => h::ty("Decimal"),
            Value::Money(_) => TypeRef::new(TypeKind::Money("KRW".parse().unwrap())).unwrap(),
            _ => TypeRef::new(TypeKind::Record {
                name: "R".into(),
                fields: vec![("field".into(), h::ty("Int"))],
            })
            .unwrap(),
        };
        ctx.bind(
            BindingNamespace::Variable,
            "sym-value".into(),
            ValueEnvelope::complete(value, ty, DataClassification::Public),
        )
        .unwrap();
        let cp = CheckpointCoordinator::for_oracle(h::limits())
            .capture(&mut ctx)
            .unwrap();
        assert_eq!(ctx.checkpoint.checkpoint_version, 1.into());
        assert_eq!(format!("{:?}", cp.metadata()), "CheckpointSpec { .. }");
        for bytes in [0, 1, 2, 3, 4] {
            let mut limits = h::limits();
            limits.max_decimal_bytes = bytes;
            let version = ctx.checkpoint.checkpoint_version.clone();
            let result = CheckpointCoordinator::for_oracle(limits).capture(&mut ctx);
            if result.is_err() {
                assert_eq!(ctx.checkpoint.checkpoint_version, version);
            }
        }
        let mut limits = h::limits();
        limits.state.max_bytes = cp.state_payload().len() - 1;
        assert!(ExecutionCheckpoint::create(cp.metadata().clone(), limits).is_err());
    }
    // Opaque journal values participate in all three budgets before cloning.
    for payload in [
        ValueData::Number(123.into()),
        ValueData::String("x".repeat(4096)),
        ValueData::Array(vec![ValueData::Null; 128]),
    ] {
        let mut ctx = h::context("1-1", "empty", "0");
        ctx.writes.entries.push(payload);
        for max_nodes in [1, 2, 3, 4, 8, 16, 32] {
            let mut limits = h::limits();
            limits.state.max_nodes = max_nodes;
            let version = ctx.checkpoint.checkpoint_version.clone();
            let result = CheckpointCoordinator::for_oracle(limits).capture(&mut ctx);
            if result.is_err() {
                assert_eq!(ctx.checkpoint.checkpoint_version, version);
            }
        }
    }
}

#[test]
fn escaped_checkpoint_metadata_roundtrip_retains_integrity_and_outer_limits() {
    let mut ctx = h::context("1-1", "empty", "0");
    let cp = CheckpointCoordinator::for_oracle(h::limits())
        .capture(&mut ctx)
        .unwrap();
    for text in [
        "quote\"",
        "slash\\",
        "line\n\r\t",
        "back\u{8}\u{c}",
        "nul\0\u{1f}",
    ] {
        let mut spec = cp.metadata().clone();
        spec.execution_id = text.into();
        let value = ExecutionCheckpoint::create(spec, h::limits()).unwrap();
        let bytes = value.to_bytes(h::limits()).unwrap();
        assert_eq!(
            ExecutionCheckpoint::from_bytes(&bytes, h::limits()).unwrap(),
            value
        );
        for size in [bytes.len() - 1, bytes.len(), bytes.len() + 1] {
            let mut limits = h::limits();
            limits.outer.max_bytes = size;
            assert_eq!(value.to_bytes(limits).is_ok(), size >= bytes.len());
        }
    }
}

#[test]
fn borrowed_work_queues_are_bounded_before_state_cloning() {
    for journal in [false, true] {
        let mut ctx = h::context("1-1", "empty", "0");
        for index in 0..32 {
            if journal {
                ctx.writes.entries.push(ValueData::Null);
            } else {
                ctx.bind(
                    BindingNamespace::Variable,
                    format!("sym-{index}"),
                    ValueEnvelope::complete(
                        Value::Int(1.into()),
                        h::ty("Int"),
                        DataClassification::Public,
                    ),
                )
                .unwrap();
            }
        }
        let mut limits = h::limits();
        limits.state.max_nodes = 16;
        let before = ctx.checkpoint.checkpoint_version.clone();
        let error = CheckpointCoordinator::for_oracle(limits)
            .capture(&mut ctx)
            .unwrap_err();
        assert_eq!(error.kind, CheckpointErrorKind::Limit(JsonLimit::Nodes));
        assert_eq!(ctx.checkpoint.checkpoint_version, before);
    }
}

#[test]
fn resigned_decimal_expansion_and_invalid_money_journals_fail_before_restore() {
    let cp = h::base();
    for (tag, field, value, currency, kind) in [
        (
            "Decimal",
            "value",
            "1E+30",
            None,
            CheckpointErrorKind::Encoding,
        ),
        (
            "Money",
            "amount",
            "1",
            Some("usd"),
            CheckpointErrorKind::Invalid,
        ),
    ] {
        let mut state = h::raw_state(&cp);
        let mut encoded = BTreeMap::from([
            ("$type".into(), ValueData::from(tag)),
            (field.into(), ValueData::from(value)),
        ]);
        if let Some(code) = currency {
            encoded.insert("currency".into(), ValueData::from(code));
        }
        let mut row = ValueData::Object(encoded);
        // A nested journal exercises recursive decoding, not just top-level tags.
        row = ValueData::Object(BTreeMap::from([("nested".into(), row)]));
        *h::at(&mut state, &["writes"]) = ValueData::Array(vec![row]);
        let checkpoint = h::resign(&cp, state);
        let mut limits = h::limits();
        limits.max_decimal_bytes = 8;
        let clock = h::Clock::default();
        let error = CheckpointCoordinator::for_oracle(limits)
            .restore(&checkpoint, h::skill("1-1"), h::request(), clock.clone())
            .err()
            .expect("invalid journal must fail");
        assert_eq!(error.kind, kind);
        assert!(error.path.starts_with("$.writes"));
        assert_eq!(clock.calls(), 0);
    }
}
