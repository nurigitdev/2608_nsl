use nsl_core::*;
use nsl_integration::*;
use nsl_runtime::*;
use nsl_write::RiskAcceptancePolicy;
use std::collections::BTreeMap;

#[test]
fn every_native_wire_value_roundtrips_and_invalid_temporal_values_fail() {
    let limits = crate::wire_support::limits();
    let values = [
        Value::Null,
        Value::Bool(false),
        Value::Bool(true),
        Value::Int((-123).into()),
        Value::String("한글😀".into()),
        Value::Date("2026-12-09".into()),
        Value::DateTime("2026-12-09T01:02:03+00:00".into()),
        Value::Decimal("1.2500".parse().unwrap()),
        Value::Money(Money::new("12.50".parse().unwrap(), "KRW".parse().unwrap())),
        Value::List(vec![Value::Null, Value::Bool(false)]),
        Value::Record(BTreeMap::new()),
    ];
    for value in values {
        let fields = BTreeMap::from([("value".into(), value.clone())]);
        let input = StructuredInputs::new(fields.clone(), limits).unwrap();
        assert_eq!(
            StructuredInputs::from_data(&input.to_data(), limits)
                .unwrap()
                .to_data(),
            input.to_data()
        );
        assert_eq!(
            StructuredRuntimeContext::new(fields, limits)
                .unwrap()
                .to_data(),
            input.to_data()
        );
        let mut result = crate::wire_support::base_result();
        result.outputs = vec![
            EmitRecord::new(vec![(
                "value".into(),
                ValueEnvelope::complete(
                    value,
                    TypeRef::new(TypeKind::Primitive("String".into())).unwrap(),
                    DataClassification::Public,
                ),
            )])
            .unwrap(),
        ];
        let envelope = RuntimeResultEnvelope::new(&result, limits).unwrap();
        assert_eq!(
            parse_json_with_limits(&envelope.to_bytes(), limits.json).unwrap(),
            envelope.to_data()
        );
        assert_eq!(
            canonical_json(&envelope.to_data()).unwrap(),
            envelope.to_bytes()
        );
    }
    for value in [Value::Date("bad".into()), Value::DateTime("bad".into())] {
        let error =
            StructuredInputs::new(BTreeMap::from([("value".into(), value)]), limits).unwrap_err();
        assert_eq!(error.kind, IntegrationErrorKind::Value);
        assert_eq!(error.code(), None);
    }
}

#[test]
fn structured_node_depth_string_and_decimal_budgets_are_inclusive() {
    let base = crate::wire_support::limits();
    let values = BTreeMap::from([("values".into(), Value::List(vec![Value::Null; 16]))]);
    for max_nodes in [0, 1, 16, 17, 18, 19] {
        let mut l = base;
        l.json.max_nodes = max_nodes;
        assert_eq!(
            StructuredInputs::new(values.clone(), l).is_ok(),
            max_nodes >= 18
        );
    }
    for max_depth in [0, 1, 2, 3] {
        let mut l = base;
        l.json.max_depth = max_depth;
        assert_eq!(
            StructuredInputs::new(values.clone(), l).is_ok(),
            max_depth >= 2
        );
    }
    for length in [0, 1, 1_048_575, 1_048_576, 1_048_577] {
        let value = Value::String("x".repeat(length));
        assert_eq!(
            StructuredInputs::new(BTreeMap::from([("value".into(), value)]), base).is_ok(),
            length <= 1_048_576
        );
    }
    for value in [
        Value::Decimal("1e30".parse().unwrap()),
        Value::Money(Money::new("1e30".parse().unwrap(), "KRW".parse().unwrap())),
    ] {
        let fields = BTreeMap::from([("value".into(), value)]);
        for size in [0, 1, 30, 31, 32] {
            let mut l = base;
            l.max_decimal_bytes = size;
            assert_eq!(StructuredInputs::new(fields.clone(), l).is_ok(), size >= 31);
        }
    }
    let mut l = base;
    l.json.max_bytes = 8;
    for values in [
        BTreeMap::from([("long-key-that-exceeds-limit".into(), Value::Null)]),
        BTreeMap::from([("s".into(), Value::String("x".repeat(9)))]),
        BTreeMap::from([("v".into(), Value::List(vec![Value::Null; 9]))]),
    ] {
        assert!(StructuredInputs::new(values, l).is_err());
    }
    assert!(StructuredInputs::new(BTreeMap::from([("".into(), Value::Null)]), base).is_err());
    for count in [9997, 9998, 9999] {
        let fields = BTreeMap::from([("v".into(), Value::List(vec![Value::Null; count]))]);
        assert_eq!(StructuredInputs::new(fields, base).is_ok(), count <= 9998);
    }
    for depth in [30, 31, 32] {
        let mut v = Value::Null;
        for _ in 0..depth {
            v = Value::List(vec![v]);
        }
        assert_eq!(
            StructuredInputs::new(BTreeMap::from([("v".into(), v)]), base).is_ok(),
            depth <= 31
        );
    }
    for digits in [4299, 4300, 4301] {
        let n = "9".repeat(digits).parse().unwrap();
        assert_eq!(
            StructuredInputs::new(BTreeMap::from([("v".into(), Value::Int(n))]), base).is_ok(),
            digits <= 4300
        );
    }
}

#[test]
fn risk_policy_empty_duplicate_and_complete_levels_are_checked() {
    assert!(RiskAcceptancePolicy::new([]).is_err());
    let levels = [
        RiskLevel::R0,
        RiskLevel::R1,
        RiskLevel::R2,
        RiskLevel::R3,
        RiskLevel::R4,
        RiskLevel::R5,
    ];
    let policy = RiskAcceptancePolicy::new(levels.into_iter().chain(levels).rev()).unwrap();
    assert_eq!(policy.accepted_levels().len(), 6);
    for level in levels {
        assert!(policy.accepts(level));
    }
    assert_eq!(
        RiskAcceptancePolicy::new([RiskLevel::R3; 7])
            .unwrap()
            .accepted_levels(),
        &[RiskLevel::R3]
    );
}

#[test]
fn constructor_invalid_names_are_distinct_from_recursive_optional_encoding_errors() {
    let int = TypeRef::new(TypeKind::Primitive("Int".into())).unwrap();
    assert_eq!(
        TypeRef::new(TypeKind::Primitive("".into())),
        Err(TypeError::EmptyTypeName)
    );
    assert_eq!(
        TypeRef::new(TypeKind::Domain("".into())),
        Err(TypeError::EmptyTypeName)
    );
    assert_eq!(
        TypeRef::new(TypeKind::Record {
            name: "R".into(),
            fields: vec![("".into(), int.clone())]
        }),
        Err(TypeError::EmptyFieldName)
    );
    assert_eq!(
        TypeRef::new(TypeKind::Enum {
            name: "E".into(),
            values: vec!["".into()]
        }),
        Err(TypeError::EmptyEnumValue)
    );
    for child in [
        int,
        TypeRef::new(TypeKind::Money("KRW".parse().unwrap())).unwrap(),
    ] {
        let optional = TypeRef::new(TypeKind::Optional(Box::new(child))).unwrap();
        assert!(optional.accepts(&Value::Null));
        assert_eq!(optional.to_data(), Err(TypeError::InternalOptional));
    }
}
