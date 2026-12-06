mod wire_support;
use nsl_core::*;
use nsl_integration::*;
use nsl_runtime::*;
use std::{collections::BTreeMap, error::Error};
use wire_support::*;
fn fields(v: Value) -> BTreeMap<String, Value> {
    BTreeMap::from([("v".into(), v)])
}
#[test]
fn native_construction_detached_values_and_security_policy_preserve_contracts() {
    let v = Value::Record(fields(Value::Decimal("-0.00".parse().unwrap())));
    let input = StructuredInputs::new(fields(v.clone()), limits()).unwrap();
    let context = StructuredRuntimeContext::new(fields(v), limits()).unwrap();
    assert_eq!(context.to_runtime(), input.to_runtime());
    let mut detached = input.to_runtime();
    detached.clear();
    assert!(!input.values().is_empty());
    let m = SkillExecutionJob::from_data(&base_job(), limits()).unwrap();
    let spec = m.spec();
    let principal = VerifiedPrincipalContext::new(spec.principal.principal().clone()).unwrap();
    let policy = ExplicitDataHandlingPolicy::new(spec.data_policy.policy().clone());
    let rebuilt = SkillExecutionJob::new(
        SkillExecutionJobSpec {
            execution_id: spec.execution_id.clone(),
            skill_id: spec.skill_id.clone(),
            skill_version: spec.skill_version.clone(),
            expected_semantic_hash: spec.expected_semantic_hash.clone(),
            inputs: spec.inputs.clone(),
            runtime_context: spec.runtime_context.clone(),
            input_provenance: InputProvenance::new(spec.input_provenance.sources().clone())
                .unwrap(),
            principal,
            data_policy: policy,
        },
        limits(),
    )
    .unwrap();
    assert_eq!(rebuilt.to_bytes(), m.to_bytes());
    let mut unverified = spec.principal.principal().clone();
    unverified.verification = PrincipalVerification::Unverified;
    assert!(VerifiedPrincipalContext::new(unverified).is_err());
    let mut native = fields(Value::String("Bearer SYNTHETIC_TEST_ONLY".into()));
    for _ in 0..2 {
        let e = StructuredInputs::new(native.clone(), limits()).unwrap_err();
        assert_eq!(e.code(), None);
        assert!(e.source().is_none());
        assert!(!format!("{e:?} {e}").contains("SYNTHETIC_TEST_ONLY"));
        native = fields(Value::Record(native));
    }
    for v in [
        Value::Date("2026-02-29".into()),
        Value::DateTime("invalid".into()),
    ] {
        assert_eq!(
            StructuredRuntimeContext::new(fields(v), limits())
                .unwrap_err()
                .kind,
            IntegrationErrorKind::Value
        );
    }
}
#[test]
fn explicit_zero_one_and_exact_host_budgets_do_not_relax_protocol_limits() {
    let value = object([("v", ValueData::Number(1.into()))]);
    for (l, kind) in [
        (
            IntegrationLimits {
                json: JsonLimits {
                    max_bytes: 0,
                    ..limits().json
                },
                ..limits()
            },
            IntegrationErrorKind::Bytes,
        ),
        (
            IntegrationLimits {
                json: JsonLimits {
                    max_nodes: 0,
                    ..limits().json
                },
                ..limits()
            },
            IntegrationErrorKind::Nodes,
        ),
        (
            IntegrationLimits {
                json: JsonLimits {
                    max_nodes: 1,
                    ..limits().json
                },
                ..limits()
            },
            IntegrationErrorKind::Nodes,
        ),
        (
            IntegrationLimits {
                json: JsonLimits {
                    max_depth: 0,
                    ..limits().json
                },
                ..limits()
            },
            IntegrationErrorKind::Depth,
        ),
    ] {
        assert_eq!(
            StructuredInputs::from_data(&value, l).unwrap_err().kind,
            kind
        );
    }
    let mut l = limits();
    l.json.max_nodes = 2;
    l.json.max_depth = 1;
    l.json.max_bytes = 7;
    StructuredInputs::from_data(&value, l).unwrap();
    l.json.max_bytes = 6;
    assert_eq!(
        StructuredInputs::from_data(&value, l).unwrap_err().kind,
        IntegrationErrorKind::Bytes
    );
    let m = SkillExecutionJob::from_data(&base_job(), limits()).unwrap();
    let bytes = m.to_bytes();
    l = limits();
    l.json.max_bytes = bytes.len();
    SkillExecutionJob::from_bytes(&bytes, l).unwrap();
    l.json.max_bytes -= 1;
    assert_eq!(
        SkillExecutionJob::from_bytes(&bytes, l).unwrap_err().kind,
        IntegrationErrorKind::Bytes
    );
    let mut budget = limits();
    budget.json.max_bytes = usize::MAX;
    assert_eq!(
        SkillExecutionJob::from_bytes(&vec![b' '; MAX_INTEGRATION_DOCUMENT_BYTES + 1], budget)
            .unwrap_err()
            .kind,
        IntegrationErrorKind::Bytes
    );
}
#[test]
fn decimal_expansion_and_cumulative_payload_are_bounded_before_result_encoding() {
    let mut l = limits();
    l.max_decimal_bytes = 3;
    let v = object([(
        "v",
        object([("$type", "Decimal".into()), ("value", "1E+6".into())]),
    )]);
    assert_eq!(
        StructuredInputs::from_data(&v, l).unwrap_err().kind,
        IntegrationErrorKind::Encoding
    );
    assert_eq!(
        StructuredInputs::new(
            fields(Value::Money(Money::new(
                "12345".parse().unwrap(),
                "USD".parse().unwrap()
            ))),
            l
        )
        .unwrap_err()
        .kind,
        IntegrationErrorKind::Encoding
    );
    let mut r = base_result();
    let decimal = TypeRef::new(TypeKind::Primitive("Decimal".into())).unwrap();
    r.outputs = vec![
        EmitRecord::new(vec![(
            "v".into(),
            ValueEnvelope::complete(
                Value::Decimal("1E+6".parse().unwrap()),
                decimal,
                DataClassification::Public,
            ),
        )])
        .unwrap(),
    ];
    assert_eq!(
        RuntimeResultEnvelope::new(&r, l).unwrap_err().kind,
        IntegrationErrorKind::Encoding
    );
    let t = TypeRef::new(TypeKind::Primitive("String".into())).unwrap();
    r.outputs = vec![
        EmitRecord::new(
            (0..2)
                .map(|i| {
                    (
                        format!("v{i}"),
                        ValueEnvelope::complete(
                            Value::String("x".repeat(100)),
                            t.clone(),
                            DataClassification::Public,
                        ),
                    )
                })
                .collect(),
        )
        .unwrap(),
    ];
    l = limits();
    l.json.max_bytes = 150;
    assert_eq!(
        RuntimeResultEnvelope::new(&r, l).unwrap_err().kind,
        IntegrationErrorKind::Bytes
    );
}
#[test]
fn borrowed_result_values_and_types_reject_deep_or_large_trees_on_small_stack() {
    let mut r = base_result();
    let mut v = Value::Null;
    for _ in 0..65 {
        v = Value::List(vec![v]);
    }
    let t = TypeRef::new(TypeKind::Primitive("String".into())).unwrap();
    r.outputs = vec![
        EmitRecord::new(vec![(
            "v".into(),
            ValueEnvelope::complete(v, t.clone(), DataClassification::Public),
        )])
        .unwrap(),
    ];
    let l = IntegrationLimits {
        json: JsonLimits {
            max_depth: 64,
            ..limits().json
        },
        ..limits()
    };
    std::thread::Builder::new()
        .stack_size(256 * 1024)
        .spawn(move || {
            assert_eq!(
                RuntimeResultEnvelope::new(&r, l).unwrap_err().kind,
                IntegrationErrorKind::Depth
            )
        })
        .unwrap()
        .join()
        .unwrap();
    let mut ty = t;
    for _ in 0..65 {
        ty = TypeRef::new(TypeKind::List(Box::new(ty))).unwrap();
    }
    let mut r = base_result();
    r.outputs = vec![
        EmitRecord::new(vec![(
            "v".into(),
            ValueEnvelope::complete(Value::Null, ty, DataClassification::Public),
        )])
        .unwrap(),
    ];
    assert_eq!(
        RuntimeResultEnvelope::new(&r, l).unwrap_err().kind,
        IntegrationErrorKind::Depth
    );
    let mut l = limits();
    l.json.max_nodes = 0;
    assert_eq!(
        RuntimeResultEnvelope::new(&base_result(), l)
            .unwrap_err()
            .kind,
        IntegrationErrorKind::Nodes
    );
    let mut r = base_result();
    r.outputs = vec![
        EmitRecord::new(vec![(
            "v".into(),
            ValueEnvelope::complete(
                Value::Null,
                TypeRef::new(TypeKind::Optional(Box::new(
                    TypeRef::new(TypeKind::Primitive("String".into())).unwrap(),
                )))
                .unwrap(),
                DataClassification::Public,
            ),
        )])
        .unwrap(),
    ];
    assert_eq!(
        RuntimeResultEnvelope::new(&r, limits()).unwrap_err().kind,
        IntegrationErrorKind::Encoding
    );
}
#[test]
fn immutable_result_snapshot_has_no_post_validation_mutation_or_alias() {
    let mut r = base_result();
    let envelope = RuntimeResultEnvelope::new(&r, limits()).unwrap();
    let original = envelope.to_bytes();
    r.execution_id = "Bearer SYNTHETIC_TEST_ONLY".into();
    assert_eq!(envelope.to_bytes(), original);
    assert_eq!(
        RuntimeResultEnvelope::new(&r, limits()).unwrap_err().path,
        "$.runtime_result.execution_id"
    );
    let mut detached = envelope.to_data();
    let ValueData::Object(ref mut o) = detached else {
        unreachable!()
    };
    o.insert("format".into(), "OTHER".into());
    assert_ne!(detached, envelope.to_data());
    for n in [0, 1, 31, 32, 33] {
        let mut v = Value::Null;
        for _ in 1..n {
            v = Value::List(vec![v]);
        }
        let got = StructuredInputs::new(fields(v), limits());
        assert_eq!(got.is_ok(), n <= 32);
    }
}

#[test]
fn oversized_names_and_escaped_strings_fail_with_structural_paths_before_copying() {
    let mut l = limits();
    l.json.max_bytes = 64;
    let key = "x".repeat(65);
    let map = BTreeMap::from([(key.clone(), Value::Null)]);
    assert_eq!(
        StructuredInputs::new(map, l).unwrap_err().kind,
        IntegrationErrorKind::Bytes
    );
    let data = ValueData::Object(BTreeMap::from([(key, ValueData::Null)]));
    assert_eq!(
        StructuredInputs::from_data(&data, l).unwrap_err().kind,
        IntegrationErrorKind::Bytes
    );
    let data = object([("v", ValueData::String("x".repeat(65)))]);
    assert_eq!(
        StructuredInputs::from_data(&data, l).unwrap_err().kind,
        IntegrationErrorKind::Bytes
    );
    let data = object([("v", ValueData::String("\n\r\t\u{8}\u{c}\0\"\\".into()))]);
    StructuredInputs::from_data(&data, limits()).unwrap();
    let data = object([(
        "v",
        ValueData::Number(("1".to_string() + &"0".repeat(4300)).parse().unwrap()),
    )]);
    assert_eq!(
        StructuredInputs::from_data(&data, limits())
            .unwrap_err()
            .kind,
        IntegrationErrorKind::Encoding
    );
}

#[test]
fn schema_substitution_decoder_work_budgets_and_invalid_nested_tags_fail_closed() {
    let mut job = base_job();
    let ValueData::Object(ref mut o) = job else {
        unreachable!()
    };
    let v = o.remove("inputs").unwrap();
    o.insert("unknown".into(), v);
    assert_eq!(
        SkillExecutionJob::from_data(&job, limits())
            .unwrap_err()
            .kind,
        IntegrationErrorKind::Schema
    );
    let mut job = base_job();
    let ValueData::Object(ref mut o) = job else {
        unreachable!()
    };
    o.insert(
        "expected_semantic_hash".into(),
        ("SHA256:".to_owned() + &"1".repeat(64)).as_str().into(),
    );
    assert_eq!(
        SkillExecutionJob::from_data(&job, limits())
            .unwrap_err()
            .kind,
        IntegrationErrorKind::Identity
    );
    let bytes = SkillExecutionJob::from_data(&base_job(), limits())
        .unwrap()
        .to_bytes();
    for (l, kind) in [
        (
            IntegrationLimits {
                json: JsonLimits {
                    max_depth: 0,
                    ..limits().json
                },
                ..limits()
            },
            IntegrationErrorKind::Depth,
        ),
        (
            IntegrationLimits {
                json: JsonLimits {
                    max_nodes: 1,
                    ..limits().json
                },
                ..limits()
            },
            IntegrationErrorKind::Nodes,
        ),
    ] {
        assert_eq!(
            SkillExecutionJob::from_bytes(&bytes, l).unwrap_err().kind,
            kind
        );
    }
    let data = object([(
        "v",
        ValueData::Array(vec![object([
            ("$type", "DateTime".into()),
            ("value", "not-a-date".into()),
        ])]),
    )]);
    assert_eq!(
        StructuredRuntimeContext::from_data(&data, limits())
            .unwrap_err()
            .kind,
        IntegrationErrorKind::Value
    );
}
#[test]
fn native_collection_and_result_type_node_limits_stop_before_serialization() {
    let mut l = limits();
    l.json.max_nodes = 3;
    assert_eq!(
        StructuredInputs::new(fields(Value::List(vec![Value::Null; 3])), l)
            .unwrap_err()
            .kind,
        IntegrationErrorKind::Nodes
    );
    let map = (0..3).map(|i| (format!("k{i}"), Value::Null)).collect();
    l.json.max_nodes = 2;
    assert_eq!(
        StructuredInputs::new(map, l).unwrap_err().kind,
        IntegrationErrorKind::Nodes
    );
    let data = object([("v", ValueData::Array(vec![ValueData::Null; 3]))]);
    l.json.max_nodes = 3;
    assert_eq!(
        StructuredInputs::from_data(&data, l).unwrap_err().kind,
        IntegrationErrorKind::Nodes
    );
    l = limits();
    l.json.max_bytes = 2;
    assert_eq!(
        StructuredInputs::new(fields(Value::Null), l)
            .unwrap_err()
            .kind,
        IntegrationErrorKind::Bytes
    );
    let scalar = TypeRef::new(TypeKind::Primitive("String".into())).unwrap();
    let mut r = base_result();
    r.outputs = vec![
        EmitRecord::new(vec![(
            "v".into(),
            ValueEnvelope::complete(Value::Null, scalar.clone(), DataClassification::Public),
        )])
        .unwrap(),
    ];
    l = limits();
    l.json.max_nodes = 0;
    assert_eq!(
        RuntimeResultEnvelope::new(&r, l).unwrap_err().path,
        "$.runtime_result"
    );
    r.outputs = vec![
        EmitRecord::new(
            (0..2)
                .map(|i| {
                    (
                        format!("v{i}"),
                        ValueEnvelope::complete(
                            Value::Null,
                            scalar.clone(),
                            DataClassification::Public,
                        ),
                    )
                })
                .collect(),
        )
        .unwrap(),
    ];
    l.json.max_nodes = 1;
    assert_eq!(
        RuntimeResultEnvelope::new(&r, l).unwrap_err().path,
        "$.runtime_result.outputs[0].fields"
    );
    let record = TypeRef::new(TypeKind::Record {
        name: "R".into(),
        fields: vec![("a".into(), scalar.clone()), ("b".into(), scalar.clone())],
    })
    .unwrap();
    let inner = TypeRef::new(TypeKind::List(Box::new(scalar))).unwrap();
    let list = TypeRef::new(TypeKind::List(Box::new(inner))).unwrap();
    for ty in [record, list] {
        r.outputs = vec![
            EmitRecord::new(vec![(
                "v".into(),
                ValueEnvelope::complete(Value::Null, ty, DataClassification::Public),
            )])
            .unwrap(),
        ];
        l.json.max_nodes = 2;
        let e = RuntimeResultEnvelope::new(&r, l).unwrap_err();
        assert_eq!(e.kind, IntegrationErrorKind::Nodes);
        assert_eq!(e.path, "$.runtime_result.outputs[0].fields[0].type");
    }
}
