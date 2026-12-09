use super::*;
use crate::{NsoLimits, codec::json::parse};

fn document() -> ValueData {
    parse(
        include_bytes!("../../../../../compatibility/v0_2_1/nso/ir-1-0-canonical/expected.nso"),
        NsoLimits {
            max_bytes: 100_000,
            max_depth: 64,
            max_nodes: 10_000,
        },
    )
    .unwrap()
}

fn object(value: &mut ValueData) -> &mut BTreeMap<String, ValueData> {
    let ValueData::Object(fields) = value else {
        panic!("fixture object")
    };
    fields
}

#[test]
fn raw_model_projection_rejects_missing_required_fields() {
    let original = document();
    assert!(skill(&original).is_ok());
    let ValueData::Object(fields) = &original else {
        panic!("document")
    };
    for name in fields.keys() {
        // The format tag is owned by strict schema admission, not projection.
        if name == "format" {
            continue;
        }
        let mut changed = original.clone();
        object(&mut changed).remove(name);
        assert!(skill(&changed).is_err(), "missing root field {name}");
    }
    for section in ["language", "skill", "hashes", "build", "limits", "analysis"] {
        let ValueData::Object(fields) = &fields[section] else {
            panic!("section")
        };
        for name in fields.keys() {
            if section == "language" && name == "name" {
                continue;
            }
            let mut changed = original.clone();
            object(object(&mut changed).get_mut(section).unwrap()).remove(name);
            assert!(skill(&changed).is_err(), "missing {section}.{name}");
        }
    }
}

#[test]
fn raw_manifest_projection_checks_both_digest_bindings() {
    let mut changed = document();
    let digest = ValueData::String(format!("sha256:{}", "a".repeat(64)));
    object(object(&mut changed).get_mut("hashes").unwrap())
        .insert("source_bundle_sha256".into(), digest.clone());
    assert_eq!(
        skill(&changed),
        Err(NsoCodecError::InconsistentSourceBundle)
    );
    object(object(&mut changed).get_mut("build").unwrap())
        .insert("source_bundle_sha256".into(), digest);
    assert_eq!(skill(&changed), Err(NsoCodecError::SourceManifestMismatch));
}

#[test]
fn raw_scalar_and_type_projection_preserves_typed_errors() {
    let invalid = ValueData::String("not-an-enum-or-hash".into());
    let f = Field {
        value: &invalid,
        name: "classification",
    };
    assert_eq!(f.parse::<nsl_core::DataClassification>(), Err(f.error()));
    assert_eq!(f.parse::<PayloadHash>(), Err(f.error()));
    assert!(matches!(f.ty(), Err(NsoCodecError::Type(_))));
    for kind in ["Decimal", "Money"] {
        let value = ValueData::Object(BTreeMap::from([
            ("$type".into(), kind.into()),
            ("value".into(), "NaN".into()),
            ("amount".into(), "Infinity".into()),
            ("currency".into(), "usd".into()),
        ]));
        assert!(
            literal(Field {
                value: &value,
                name: "value"
            })
            .is_err()
        );
    }
}

#[test]
fn every_projected_nested_field_rejects_null_in_both_ir_versions() {
    fn mutations(value: &ValueData, path: &str) -> Vec<(String, ValueData)> {
        let mut result = vec![];
        match value {
            ValueData::Object(fields) => {
                for (key, child) in fields {
                    // Schema-owned tags/policy metadata are not projected fields.
                    if matches!(key.as_str(), "format" | "data_policy")
                        || (path == "language" && key == "name")
                    {
                        continue;
                    }
                    if path.ends_with(".policy") && key != "ttl_seconds" {
                        continue;
                    }
                    let next = if path.is_empty() {
                        key.clone()
                    } else {
                        format!("{path}.{key}")
                    };
                    let mut changes = mutations(child, &next);
                    if *child != ValueData::Null {
                        changes.push((next, ValueData::Null));
                    }
                    for (name, replacement) in changes {
                        let mut fields = fields.clone();
                        fields.insert(key.clone(), replacement);
                        result.push((name, ValueData::Object(fields)));
                    }
                }
            }
            ValueData::Array(items) => {
                for (index, child) in items.iter().enumerate() {
                    let next = format!("{path}[{index}]");
                    let mut changes = mutations(child, &next);
                    if *child != ValueData::Null {
                        changes.push((next, ValueData::Null));
                    }
                    for (name, replacement) in changes {
                        let mut items = items.clone();
                        items[index] = replacement;
                        result.push((name, ValueData::Array(items)));
                    }
                }
            }
            _ => {}
        }
        result
    }
    for bytes in [
        include_bytes!("../../../../../compatibility/v0_2_1/nso/ir-1-0-canonical/expected.nso")
            .as_slice(),
        include_bytes!("../../../../../compatibility/v0_2_1/nso/ir-1-1-canonical/expected.nso")
            .as_slice(),
    ] {
        let original = parse(
            bytes,
            NsoLimits {
                max_bytes: 100_000,
                max_depth: 64,
                max_nodes: 10_000,
            },
        )
        .unwrap();
        assert!(skill(&original).is_ok());
        let cases = mutations(&original, "");
        assert!(cases.len() > 100);
        for (path, changed) in cases {
            if skill(&original).unwrap().ir_version == IrVersion::V1_0
                && path.starts_with("requires[")
                && (path.ends_with(".capability") || path.ends_with(".risk_level"))
            {
                continue;
            }
            assert!(skill(&changed).is_err(), "null admitted at {path}");
        }
    }
}
