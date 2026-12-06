use crate::wire::*;
use nsl_core::*;
use std::collections::BTreeMap;
pub const MAX_INTEGRATION_VALUE_DEPTH: usize = 32;
pub const MAX_INTEGRATION_VALUE_NODES: usize = 10_000;
pub const MAX_INTEGRATION_STRING_BYTES: usize = 1_048_576;
fn typed_depth(v: &ValueData, p: &str, d: usize) -> Result<()> {
    if d > MAX_INTEGRATION_VALUE_DEPTH {
        return Err(err(IntegrationErrorKind::Depth, p));
    }
    match v {
        ValueData::Object(o) => {
            if let Some(tag) = o.get("$type").filter(|t| **t != ValueData::Null) {
                let t = string(tag, p)?;
                let fields: &[&str] = match t {
                    "Decimal" | "Date" | "DateTime" => &["$type", "value"],
                    "Money" => &["$type", "amount", "currency"],
                    _ => return Err(err(IntegrationErrorKind::Value, p)),
                };
                exact(v, p, fields)?;
                return Ok(());
            }
            for (k, v) in o {
                typed_depth(v, &key_path(p, k), d + 1)?;
            }
        }
        ValueData::Array(a) => {
            for (i, v) in a.iter().enumerate() {
                typed_depth(v, &format!("{p}[{i}]"), d + 1)?;
            }
        }
        _ => {}
    }
    Ok(())
}
fn decimal(v: &ValueData, p: &str, l: IntegrationLimits, budget: &mut usize) -> Result<NslDecimal> {
    let n = string(v, p)?
        .parse::<NslDecimal>()
        .map_err(|_| err(IntegrationErrorKind::Value, p))?;
    let rendered = n
        .to_fixed_point(l.max_decimal_bytes.min(*budget))
        .map_err(|_| err(IntegrationErrorKind::Encoding, p))?;
    *budget = budget.saturating_sub(rendered.len());
    Ok(n)
}
fn decode(v: &ValueData, p: &str, l: IntegrationLimits, budget: &mut usize) -> Result<Value> {
    Ok(match v {
        ValueData::Null => Value::Null,
        ValueData::Bool(b) => Value::Bool(*b),
        ValueData::Number(n) => Value::Int(n.clone()),
        ValueData::String(s) => Value::String(s.clone()),
        ValueData::Array(a) => Value::List(
            a.iter()
                .enumerate()
                .map(|(i, v)| decode(v, &format!("{p}[{i}]"), l, budget))
                .collect::<Result<_>>()?,
        ),
        ValueData::Object(o) => match o.get("$type") {
            Some(ValueData::String(t)) if t == "Decimal" => {
                Value::Decimal(decimal(&o["value"], p, l, budget)?)
            }
            Some(ValueData::String(t)) if t == "Money" => Value::Money(Money::new(
                decimal(&o["amount"], p, l, budget)?,
                string(&o["currency"], p)?
                    .parse()
                    .map_err(|_| err(IntegrationErrorKind::Value, p))?,
            )),
            Some(ValueData::String(t)) if t == "Date" => Value::Date(
                normalize_date(string(&o["value"], p)?)
                    .ok_or_else(|| err(IntegrationErrorKind::Value, p))?,
            ),
            Some(ValueData::String(t)) if t == "DateTime" => {
                let s = string(&o["value"], p)?;
                Value::DateTime(
                    normalize_datetime(s)
                        .or_else(|| normalize_date(s).map(|s| format!("{s}T00:00:00")))
                        .ok_or_else(|| err(IntegrationErrorKind::Value, p))?,
                )
            }
            _ => Value::Record(
                o.iter()
                    .map(|(k, v)| Ok((k.clone(), decode(v, &key_path(p, k), l, budget)?)))
                    .collect::<Result<_>>()?,
            ),
        },
    })
}
/// Bound native trees before cloning or any recursive Value/TypeRef serializer.
/// Result callers use host work budgets; structured inputs also impose protocol
/// depth/node/string limits after decoding tagged scalars, just like Python.
pub(crate) fn native_guard(
    v: &Value,
    p: &str,
    l: IntegrationLimits,
    structured: bool,
) -> Result<(usize, usize)> {
    let mut pending = vec![(v, 0usize, p.to_string())];
    let (mut nodes, mut bytes) = (0usize, 0usize);
    while let Some((v, d, p)) = pending.pop() {
        let depth = if structured {
            l.json.max_depth.min(MAX_INTEGRATION_VALUE_DEPTH)
        } else {
            l.json.max_depth
        };
        if d > depth {
            return Err(err(IntegrationErrorKind::Depth, &p));
        }
        nodes += 1;
        if nodes
            > if structured {
                l.json.max_nodes.min(MAX_INTEGRATION_VALUE_NODES)
            } else {
                l.json.max_nodes
            }
        {
            return Err(err(IntegrationErrorKind::Nodes, &p));
        }
        let n = match v {
            Value::Null => 4,
            Value::Bool(_) => 5,
            Value::Int(n) => n.as_str().len(),
            Value::String(s) => {
                if structured && s.len() > MAX_INTEGRATION_STRING_BYTES {
                    return Err(err(IntegrationErrorKind::Value, &p));
                }
                if s.len()
                    > l.json
                        .max_bytes
                        .min(MAX_INTEGRATION_DOCUMENT_BYTES)
                        .saturating_sub(bytes)
                {
                    return Err(err(IntegrationErrorKind::Bytes, &p));
                }
                credentials(&text(s), &p)?;
                s.len()
            }
            Value::Date(s) => {
                if normalize_date(s).is_none() {
                    return Err(err(IntegrationErrorKind::Value, &p));
                }
                s.len()
            }
            Value::DateTime(s) => {
                if canonical_datetime(s).is_none() {
                    return Err(err(IntegrationErrorKind::Value, &p));
                }
                s.len()
            }
            Value::Decimal(n) => n
                .to_fixed_point(
                    l.max_decimal_bytes.min(
                        l.json
                            .max_bytes
                            .min(MAX_INTEGRATION_DOCUMENT_BYTES)
                            .saturating_sub(bytes),
                    ),
                )
                .map_err(|_| err(IntegrationErrorKind::Encoding, &p))?
                .len(),
            Value::Money(n) => {
                n.amount()
                    .to_fixed_point(
                        l.max_decimal_bytes.min(
                            l.json
                                .max_bytes
                                .min(MAX_INTEGRATION_DOCUMENT_BYTES)
                                .saturating_sub(bytes),
                        ),
                    )
                    .map_err(|_| err(IntegrationErrorKind::Encoding, &p))?
                    .len()
                    + 3
            }
            Value::List(a) => {
                if a.len() > l.json.max_nodes.saturating_sub(nodes) {
                    return Err(err(IntegrationErrorKind::Nodes, &p));
                }
                pending.extend(
                    a.iter()
                        .enumerate()
                        .rev()
                        .map(|(i, v)| (v, d + 1, format!("{p}[{i}]"))),
                );
                a.len()
            }
            Value::Record(o) => {
                if o.len() > l.json.max_nodes.saturating_sub(nodes) {
                    return Err(err(IntegrationErrorKind::Nodes, &p));
                }
                let key_bytes = o.keys().fold(0usize, |n, k| n.saturating_add(k.len()));
                if key_bytes
                    > l.json
                        .max_bytes
                        .min(MAX_INTEGRATION_DOCUMENT_BYTES)
                        .saturating_sub(bytes)
                {
                    return Err(err(IntegrationErrorKind::Bytes, &p));
                }
                for (k, v) in o.iter().rev() {
                    let path = key_path(&p, k);
                    if structured && k.is_empty() {
                        return Err(err(IntegrationErrorKind::Value, &path));
                    }
                    credential_key(
                        k,
                        matches!(v, Value::Null) || matches!(v,Value::String(s)if s.is_empty()),
                        &path,
                    )?;
                    pending.push((v, d + 1, path));
                }
                key_bytes
            }
        };
        bytes = bytes.saturating_add(n);
        if bytes > l.json.max_bytes.min(MAX_INTEGRATION_DOCUMENT_BYTES) {
            return Err(err(IntegrationErrorKind::Bytes, &p));
        }
    }
    Ok((nodes, bytes))
}
fn normalize(v: &Value) -> Value {
    match v {
        Value::Date(s) => Value::Date(normalize_date(s).expect("guarded date")),
        Value::DateTime(s) => Value::DateTime(canonical_datetime(s).expect("guarded datetime")),
        Value::List(a) => Value::List(a.iter().map(normalize).collect()),
        Value::Record(o) => {
            Value::Record(o.iter().map(|(k, v)| (k.clone(), normalize(v))).collect())
        }
        v => v.clone(),
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
struct Structured {
    values: BTreeMap<String, Value>,
    data: ValueData,
}
impl Structured {
    fn new(values: BTreeMap<String, Value>, l: IntegrationLimits, p: &str) -> Result<Self> {
        let v = Value::Record(values);
        native_guard(&v, p, l, true)?;
        let Value::Record(values) = normalize(&v) else {
            unreachable!()
        };
        let data = Value::Record(values.clone())
            .to_data(l.max_decimal_bytes.min(MAX_INTEGRATION_DOCUMENT_BYTES))
            .map_err(|_| err(IntegrationErrorKind::Encoding, p))?;
        bounded(&data, l, p)?;
        Ok(Self { values, data })
    }
    fn from_data(v: &ValueData, l: IntegrationLimits, p: &str) -> Result<Self> {
        bounded(v, l, p)?;
        object(v, p)?;
        typed_depth(v, p, 0)?;
        let decoded = decode(
            v,
            p,
            l,
            &mut l.json.max_bytes.min(MAX_INTEGRATION_DOCUMENT_BYTES),
        )?;
        let Value::Record(values) = decoded else {
            return Err(err(IntegrationErrorKind::Value, p));
        };
        Self::new(values, l, p)
    }
}
macro_rules! structured {
    ($name:ident,$path:literal) => {
        #[derive(Clone, Debug, Eq, PartialEq)]
        pub struct $name(Structured);
        impl $name {
            pub fn new(values: BTreeMap<String, Value>, limits: IntegrationLimits) -> Result<Self> {
                Ok(Self(Structured::new(values, limits, $path)?))
            }
            pub fn from_data(value: &ValueData, limits: IntegrationLimits) -> Result<Self> {
                Ok(Self(Structured::from_data(value, limits, $path)?))
            }
            pub fn to_data(&self) -> ValueData {
                self.0.data.clone()
            }
            pub fn values(&self) -> &BTreeMap<String, Value> {
                &self.0.values
            }
            pub fn to_runtime(&self) -> BTreeMap<String, Value> {
                self.0.values.clone()
            }
        }
    };
}
structured!(StructuredInputs, "$.inputs");
structured!(StructuredRuntimeContext, "$.runtime_context");
