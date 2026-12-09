use super::*;
use nsl_core::TypeKind;
#[path = "../checkpoint_support/mod.rs"]
mod h;

#[test]
fn private_envelope_projection_rejects_unserializable_values_and_internal_types() {
    let e = ValueEnvelope::complete(
        Value::Decimal("1E100".parse().unwrap()),
        h::ty("Decimal"),
        DataClassification::Public,
    );
    let mut limits = h::limits();
    limits.max_decimal_bytes = 8;
    let error = envelope_data(&e, limits).unwrap_err();
    assert_eq!(error.kind, CheckpointErrorKind::Encoding);
    assert_eq!(error.path, "$.state_payload");
    let e = ValueEnvelope::complete(
        Value::Null,
        TypeRef::new(TypeKind::Optional(Box::new(h::ty("Int")))).unwrap(),
        DataClassification::Public,
    );
    assert!(envelope_data(&e, h::limits()).is_err());
}

#[test]
fn borrowed_state_work_queues_obey_every_inclusive_resource_dimension() {
    let mut context = h::context("1-1", "safe-values", "0");
    for (name, value, ty) in [
        (
            "list",
            Value::List(vec![Value::Null; 64]),
            TypeRef::new(TypeKind::List(Box::new(h::ty("Int")))).unwrap(),
        ),
        (
            "record",
            Value::Record(
                (0..64)
                    .map(|n| (format!("field-{n}"), Value::Int(n.into())))
                    .collect(),
            ),
            TypeRef::new(TypeKind::Record {
                name: "Wide".into(),
                fields: (0..64)
                    .map(|n| (format!("field-{n}"), h::ty("Int")))
                    .collect(),
            })
            .unwrap(),
        ),
    ] {
        context
            .bind(
                crate::BindingNamespace::Variable,
                name.into(),
                ValueEnvelope::complete(value, ty, DataClassification::Public),
            )
            .unwrap();
    }
    context
        .writes
        .entries
        .push(ValueData::Array(vec![ValueData::Null; 64]));
    context.writes.entries.push(ValueData::Object(
        (0..64)
            .map(|n| (format!("journal-{n}"), ValueData::Null))
            .collect(),
    ));
    context.writes.entries.push(ValueData::Number(12345.into()));
    context
        .bind(
            crate::BindingNamespace::Variable,
            "enum-value".into(),
            ValueEnvelope::complete(
                Value::String("A".into()),
                TypeRef::new(TypeKind::Enum {
                    name: "Choice".into(),
                    values: vec!["A".into(), "B".into()],
                })
                .unwrap(),
                DataClassification::Public,
            ),
        )
        .unwrap();
    let limits = h::limits();
    assert!(preflight(&context, limits).is_ok());
    for nodes in 0..=400 {
        let mut limits = limits;
        limits.state.max_nodes = nodes;
        if let Err(e) = preflight(&context, limits) {
            assert_eq!(e.path, "$.state_payload");
        }
    }
    for depth in 0..=8 {
        let mut limits = limits;
        limits.state.max_depth = depth;
        if let Err(e) = preflight(&context, limits) {
            assert_eq!(e.path, "$.state_payload");
        }
    }
    for bytes in [0, 1, 63, 64, 65, 127, 128, 129, 1024, 4096] {
        let mut limits = limits;
        limits.state.max_bytes = bytes;
        if let Err(e) = preflight(&context, limits) {
            assert_eq!(e.path, "$.state_payload");
        }
    }
    for value in [
        Value::Decimal("1E10001".parse().unwrap()),
        Value::Money(Money::new(
            "1E10001".parse().unwrap(),
            "USD".parse().unwrap(),
        )),
    ] {
        let mut context = h::context("1-1", "empty", "0");
        context
            .bind(
                crate::BindingNamespace::Variable,
                "large-decimal".into(),
                ValueEnvelope::complete(value, h::ty("Decimal"), DataClassification::Public),
            )
            .unwrap();
        let mut limits = limits;
        limits.max_decimal_bytes = 8;
        assert_eq!(
            preflight(&context, limits).unwrap_err().kind,
            CheckpointErrorKind::Encoding
        );
    }
    let mut one = h::context("1-1", "empty", "0");
    one.bind(
        crate::BindingNamespace::Variable,
        "one".into(),
        ValueEnvelope::complete(Value::Bool(true), h::ty("Bool"), DataClassification::Public),
    )
    .unwrap();
    let mut exact = limits;
    exact.state.max_nodes = 5;
    assert_eq!(
        preflight(&one, exact).unwrap_err().kind,
        CheckpointErrorKind::Limit(JsonLimit::Nodes)
    );
}
