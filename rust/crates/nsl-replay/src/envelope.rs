use crate::*;
use nsl_core::{TypeKind, TypeRef, Value};
use nsl_runtime::ToolResultEnvelope;
use std::collections::BTreeMap;

// SnapshotStore carries native host values, not an untrusted wire codec.
// Preserve typed Money/Decimal/temporal values rather than guessing from tags.
fn snapshot_type(ty: &TypeRef) -> ReplayResult<Value> {
    // A single pass preserves native host metadata, including empty types.
    // Strict NSO decoding and canonical Tool Contract encoding are unchanged.
    let string = |s: &str| Value::String(s.into());
    let (kind, fields) = match ty.kind() {
        TypeKind::Primitive(name) => ("primitive", vec![("name", string(name))]),
        TypeKind::Domain(name) => ("domain", vec![("name", string(name))]),
        TypeKind::Money(currency) => ("money", vec![("currency", string(currency.as_str()))]),
        TypeKind::List(item) => ("list", vec![("item", snapshot_type(item)?)]),
        TypeKind::Record { name, fields } => (
            "record",
            vec![
                ("name", string(name)),
                (
                    "fields",
                    Value::List(
                        fields
                            .iter()
                            .map(|(name, ty)| {
                                Ok(Value::Record(BTreeMap::from([
                                    ("name".into(), string(name)),
                                    ("type".into(), snapshot_type(ty)?),
                                ])))
                            })
                            .collect::<ReplayResult<_>>()?,
                    ),
                ),
            ],
        ),
        TypeKind::Enum { name, values } => (
            "enum",
            vec![
                ("name", string(name)),
                (
                    "values",
                    Value::List(values.iter().map(|s| string(s)).collect()),
                ),
            ],
        ),
        TypeKind::Optional(_) => {
            return Err(error(ReplayErrorKind::Encoding, "$.result.type_info"));
        }
    };
    let mut data = BTreeMap::from([("kind".into(), string(kind))]);
    data.extend(fields.into_iter().map(|(k, v)| (k.into(), v)));
    Ok(Value::Record(data))
}
pub(crate) fn encode(result: &ToolResultEnvelope, l: ReplayLimits) -> ReplayResult<SnapshotValue> {
    nsl_audit::nsl_value_hash(&result.value, l.json)
        .map_err(|_| error(ReplayErrorKind::Encoding, "$.result.value"))?;
    let ty = snapshot_type(&result.type_info)?;
    let value = SnapshotValue::Nsl(Value::Record(BTreeMap::from([
        (
            "invocation_id".into(),
            Value::String(result.invocation_id.clone()),
        ),
        ("tool_id".into(), Value::String(result.tool_id.clone())),
        (
            "tool_version".into(),
            Value::String(result.tool_version.clone()),
        ),
        ("value".into(), result.value.clone()),
        ("type_info".into(), ty),
        (
            "presence".into(),
            Value::String(result.presence.as_str().into()),
        ),
        (
            "completeness".into(),
            Value::String(result.completeness.as_str().into()),
        ),
        (
            "classification".into(),
            Value::String(result.classification.as_str().into()),
        ),
        (
            "result_hash".into(),
            Value::String(result.result_hash.clone()),
        ),
        (
            "snapshot_ref".into(),
            result
                .snapshot_ref
                .as_ref()
                .map_or(Value::Null, |s| Value::String(s.clone())),
        ),
    ])));
    bounded(&value, l)?;
    Ok(value)
}
pub(crate) fn decode(value: SnapshotValue, l: ReplayLimits) -> ReplayResult<ToolResultEnvelope> {
    bounded(&value, l)?;
    let invalid = || error(ReplayErrorKind::InvalidSnapshot, "$.result");
    let SnapshotValue::Nsl(Value::Record(mut fields)) = value else {
        return Err(invalid());
    };
    if fields.len() != 10 {
        return Err(invalid());
    }
    let value = fields.remove("value").ok_or_else(invalid)?;
    let type_info = fields
        .remove("type_info")
        .ok_or_else(invalid)?
        .to_data(l.max_decimal_bytes)
        .map_err(|_| invalid())?;
    let type_info = TypeRef::from_data(&type_info).map_err(|_| invalid())?;
    let snapshot_ref = match fields.remove("snapshot_ref") {
        Some(Value::Null) => None,
        Some(Value::String(s)) => Some(s),
        _ => return Err(invalid()),
    };
    let mut text = |k| match fields.remove(k) {
        Some(Value::String(s)) => Ok(s),
        _ => Err(invalid()),
    };
    Ok(ToolResultEnvelope {
        invocation_id: text("invocation_id")?,
        tool_id: text("tool_id")?,
        tool_version: text("tool_version")?,
        value,
        type_info,
        presence: text("presence")?.parse().map_err(|_| invalid())?,
        completeness: text("completeness")?.parse().map_err(|_| invalid())?,
        classification: text("classification")?.parse().map_err(|_| invalid())?,
        result_hash: text("result_hash")?,
        snapshot_ref,
    })
}
