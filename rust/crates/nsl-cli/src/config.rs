use crate::protocol::*;
use nsl_contract::*;
use nsl_core::*;
use nsl_integration::StructuredInputs;
use nsl_package::Ed25519TrustStore;
use nsl_runtime::{
    FixtureHandler, MockToolResult, ToolCallError, ToolExecutionError, tool_result_hash,
};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};
pub(crate) fn bad() -> RunnerError {
    RunnerError(RunnerErrorKind::Configuration)
}
pub(crate) fn json(bytes: &[u8], max: usize) -> Result<ValueData> {
    if bytes.len() > max {
        return Err(bad());
    }
    let data = parse_json_with_limits(
        bytes,
        JsonLimits {
            max_bytes: max,
            max_depth: 128,
            max_nodes: 100_000,
        },
    )
    .map_err(|_| bad())?;
    ensure_no_credential_material(&data).map_err(|_| bad())?;
    Ok(data)
}
pub(crate) fn object(v: &ValueData) -> Result<&BTreeMap<String, ValueData>> {
    if let ValueData::Object(o) = v {
        Ok(o)
    } else {
        Err(bad())
    }
}
pub(crate) fn exact<'a>(
    v: &'a ValueData,
    required: &[&str],
    optional: &[&str],
) -> Result<&'a BTreeMap<String, ValueData>> {
    let o = object(v)?;
    if required.iter().any(|k| !o.contains_key(*k))
        || o.keys()
            .any(|k| !required.contains(&k.as_str()) && !optional.contains(&k.as_str()))
    {
        return Err(bad());
    }
    Ok(o)
}
pub(crate) fn string(v: &ValueData) -> Result<&str> {
    if let ValueData::String(s) = v {
        Ok(s)
    } else {
        Err(bad())
    }
}
pub(crate) fn array(v: &ValueData) -> Result<&[ValueData]> {
    if let ValueData::Array(a) = v {
        Ok(a)
    } else {
        Err(bad())
    }
}
pub(crate) fn boolean(v: &ValueData) -> Result<bool> {
    if let ValueData::Bool(b) = v {
        Ok(*b)
    } else {
        Err(bad())
    }
}
pub(crate) fn tag<'a>(v: &'a ValueData, format: &str) -> Result<&'a BTreeMap<String, ValueData>> {
    let o = object(v)?;
    if o.get("format") != Some(&ValueData::from(format))
        || o.get("schema_version") != Some(&ValueData::from("1.0"))
    {
        return Err(bad());
    }
    Ok(o)
}
fn values(v: &ValueData, remaining: &mut usize) -> Result<BTreeMap<String, Value>> {
    let mut limits = runner_limits();
    limits.json.max_bytes = *remaining;
    let model = StructuredInputs::from_data(v, limits).map_err(|_| bad())?;
    let size = canonical_json(&model.to_data()).map_err(|_| bad())?.len();
    *remaining = remaining.checked_sub(size).ok_or_else(bad)?;
    Ok(model.to_runtime())
}
fn typed(v: &ValueData, remaining: &mut usize) -> Result<Value> {
    let data = ValueData::Object(BTreeMap::from([("value".into(), v.clone())]));
    Ok(values(&data, remaining)?
        .remove("value")
        .expect("validated wrapper"))
}
pub(crate) fn catalog(v: &ValueData) -> Result<ToolContractCatalog> {
    let o = exact(v, &["tools"], &[])?;
    let mut contracts = vec![];
    for v in array(&o["tools"])? {
        let o = exact(
            v,
            &[
                "tool_id",
                "version",
                "capability",
                "inputs",
                "output",
                "required_scope",
                "output_classification",
            ],
            &["timeout_ms", "risk", "empty_is_valid"],
        )?;
        // Initial bootstrap catalogs expose READ ports only. A WRITE skill is denied
        // before Runtime because this mode has no WRITE authority/evidence services.
        if string(&o["capability"])? != "READ" {
            return Err(bad());
        }
        let inputs = array(&o["inputs"])?
            .iter()
            .map(|v| {
                let o = exact(v, &["name", "type"], &[])?;
                Ok((
                    string(&o["name"])?.into(),
                    TypeRef::from_data(&o["type"]).map_err(|_| bad())?,
                ))
            })
            .collect::<Result<_>>()?;
        let c = ToolContract::new(ToolContractSpec {
            tool_id: string(&o["tool_id"])?.into(),
            version: string(&o["version"])?.into(),
            capability: "READ".into(),
            input_types: inputs,
            output_type: TypeRef::from_data(&o["output"]).map_err(|_| bad())?,
            required_scope: string(&o["required_scope"])?.into(),
            output_classification: string(&o["output_classification"])?
                .parse()
                .map_err(|_| bad())?,
            options: ToolContractOptions {
                timeout_ms: match o.get("timeout_ms") {
                    None => 30_000,
                    Some(ValueData::Number(n)) => n.as_str().parse().map_err(|_| bad())?,
                    _ => return Err(bad()),
                },
                risk: match o.get("risk") {
                    Some(v) => string(v)?.into(),
                    None => "READ_ONLY".into(),
                },
                empty_is_valid: o
                    .get("empty_is_valid")
                    .map(boolean)
                    .transpose()?
                    .unwrap_or(true),
                ..ToolContractOptions::default()
            },
        })
        .map_err(|_| bad())?;
        c.canonical_bytes().map_err(|_| bad())?;
        contracts.push(c);
    }
    ToolContractCatalog::new(contracts).map_err(|_| bad())
}
/// Private mock profile matches type/scale-preserving canonical argument hashes,
/// the same identity used by the READ replay contract. It is not CLI fixture
/// Python dict equality and confers no provider authority.
pub(crate) fn fixtures(
    v: &ValueData,
    catalog: &ToolContractCatalog,
) -> Result<BTreeMap<String, FixtureHandler>> {
    let o = exact(v, &["format", "schema_version", "tools"], &[])?;
    tag(v, "NEX-NSL-RUNNER-MOCK")?;
    let mut handlers = BTreeMap::new();
    let mut remaining = nsl_integration::MAX_INTEGRATION_DOCUMENT_BYTES;
    for v in array(&o["tools"])? {
        let o = exact(v, &["tool_id", "version", "cases"], &[])?;
        let id = string(&o["tool_id"])?;
        catalog
            .resolve(id, string(&o["version"])?)
            .map_err(|_| bad())?;
        let mut cases = BTreeMap::new();
        for v in array(&o["cases"])? {
            let o = exact(v, &["arguments", "result"], &["completeness"])?;
            let args = values(&o["arguments"], &mut remaining)?;
            let hash = tool_result_hash(&Value::Record(args), runner_limits().max_decimal_bytes)
                .map_err(|_| bad())?
                .to_string();
            let result = MockToolResult {
                value: typed(&o["result"], &mut remaining)?,
                completeness: o
                    .get("completeness")
                    .map(|v| string(v)?.parse().map_err(|_| bad()))
                    .transpose()?
                    .unwrap_or(Completeness::Complete),
            };
            if cases.insert(hash, result).is_some() {
                return Err(bad());
            }
        }
        if cases.is_empty() {
            return Err(bad());
        }
        let id_owned = id.to_owned();
        let handler: FixtureHandler = Arc::new(move |args| {
            let hash = tool_result_hash(
                &Value::Record(args.clone()),
                runner_limits().max_decimal_bytes,
            )?
            .to_string();
            cases.get(&hash).cloned().ok_or_else(|| {
                ToolCallError::Execution(ToolExecutionError::new(
                    "MOCK_FIXTURE_NOT_FOUND",
                    format!("no matching fixture case for {id_owned}"),
                ))
            })
        });
        if handlers.insert(id.to_owned(), handler).is_some() {
            return Err(bad());
        }
    }
    Ok(handlers)
}
pub(crate) fn trust(v: &ValueData) -> Result<(bool, Ed25519TrustStore)> {
    let o = exact(
        v,
        &[
            "format",
            "schema_version",
            "environment",
            "allow_unsigned_development",
            "verification_keys",
        ],
        &[],
    )?;
    tag(v, "NEX-NSL-RUNNER-TRUST")?;
    if string(&o["environment"])? != "DEVELOPMENT" {
        return Err(bad());
    }
    let mut keys = BTreeMap::new();
    let mut ids = BTreeSet::new();
    for v in array(&o["verification_keys"])? {
        let o = exact(v, &["key_id", "public_key_hex"], &[])?;
        let id = string(&o["key_id"])?;
        if !ids.insert(id.to_owned()) {
            return Err(bad());
        }
        let s = string(&o["public_key_hex"])?;
        if s.len() != 64 || !s.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(bad());
        }
        let bytes = s
            .as_bytes()
            .as_chunks::<2>()
            .0
            .iter()
            .map(|p| {
                u8::from_str_radix(std::str::from_utf8(p).map_err(|_| bad())?, 16)
                    .map_err(|_| bad())
            })
            .collect::<Result<Vec<_>>>()?;
        keys.insert(id.to_owned(), bytes);
    }
    Ok((
        boolean(&o["allow_unsigned_development"])?,
        Ed25519TrustStore::new(keys).map_err(|_| bad())?,
    ))
}
