use nsl_core::*;
use std::{collections::BTreeMap, fmt};
pub const MAX_INTEGRATION_DOCUMENT_BYTES: usize = 8 * 1024 * 1024;
/// Host work budgets are explicit; the protocol's 8 MiB ceiling always applies.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct IntegrationLimits {
    pub json: JsonLimits,
    pub max_decimal_bytes: usize,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum IntegrationErrorKind {
    Schema,
    Canonical,
    Bytes,
    Depth,
    Nodes,
    Encoding,
    Credential,
    Identity,
    Policy,
    Provenance,
    Value,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct IntegrationError {
    pub kind: IntegrationErrorKind,
    pub path: String,
}
impl IntegrationError {
    pub fn code(&self) -> Option<&'static str> {
        None
    }
}
impl fmt::Display for IntegrationError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(
            f,
            "invalid integration contract at {}: {:?}",
            self.path, self.kind
        )
    }
}
impl std::error::Error for IntegrationError {}
pub(crate) type Result<T> = std::result::Result<T, IntegrationError>;
pub(crate) fn err(kind: IntegrationErrorKind, path: &str) -> IntegrationError {
    IntegrationError {
        kind,
        path: redact_text(path),
    }
}
pub(crate) fn key_path(path: &str, key: &str) -> String {
    format!("{path}.{}", redact_text(key))
}
pub(crate) fn obj<const N: usize>(fields: [(&str, ValueData); N]) -> ValueData {
    ValueData::Object(fields.into_iter().map(|(k, v)| (k.into(), v)).collect())
}
pub(crate) fn text(s: &str) -> ValueData {
    s.into()
}
pub(crate) fn opt(v: Option<&str>) -> ValueData {
    v.map_or(ValueData::Null, text)
}
pub(crate) fn blank(s: &str) -> bool {
    s.chars()
        .all(|c| c.is_whitespace() || matches!(c, '\u{1c}'..='\u{1f}'))
}
pub(crate) fn string<'a>(v: &'a ValueData, p: &str) -> Result<&'a str> {
    match v {
        ValueData::String(s) => Ok(s),
        _ => Err(err(IntegrationErrorKind::Schema, p)),
    }
}
pub(crate) fn required<'a>(v: &'a ValueData, p: &str) -> Result<&'a str> {
    let s = string(v, p)?;
    if blank(s) {
        return Err(err(IntegrationErrorKind::Identity, p));
    }
    Ok(s)
}
pub(crate) fn identifier(s: &str, p: &str) -> Result<()> {
    if blank(s) || !s.is_ascii() || s.len() > 256 {
        return Err(err(IntegrationErrorKind::Identity, p));
    }
    credentials(&text(s), p)
}
pub(crate) fn object<'a>(v: &'a ValueData, p: &str) -> Result<&'a BTreeMap<String, ValueData>> {
    match v {
        ValueData::Object(o) => Ok(o),
        _ => Err(err(IntegrationErrorKind::Schema, p)),
    }
}
pub(crate) fn exact<'a>(
    v: &'a ValueData,
    p: &str,
    keys: &[&str],
) -> Result<&'a BTreeMap<String, ValueData>> {
    let o = object(v, p)?;
    if o.len() != keys.len() || keys.iter().any(|k| !o.contains_key(*k)) {
        return Err(err(IntegrationErrorKind::Schema, p));
    }
    Ok(o)
}
pub(crate) fn expect(v: &ValueData, want: &str, p: &str) -> Result<()> {
    if v != &text(want) {
        return Err(err(IntegrationErrorKind::Schema, p));
    }
    Ok(())
}
fn quoted_len(s: &str) -> usize {
    s.chars().fold(2usize, |n, c| {
        n.saturating_add(match c {
            '"' | '\\' | '\u{8}' | '\u{c}' | '\n' | '\r' | '\t' => 2,
            '\0'..='\u{1f}' => 6,
            _ => c.len_utf8(),
        })
    })
}
/// Count the exact canonical byte length without allocating a document buffer.
pub(crate) fn bounded(v: &ValueData, l: IntegrationLimits, p: &str) -> Result<()> {
    let mut pending = vec![(v, 0usize, p.to_string())];
    let (mut nodes, mut bytes) = (0usize, 0usize);
    while let Some((v, d, path)) = pending.pop() {
        if d > l.json.max_depth {
            return Err(err(IntegrationErrorKind::Depth, &path));
        }
        nodes = nodes.saturating_add(1);
        if nodes > l.json.max_nodes {
            return Err(err(IntegrationErrorKind::Nodes, &path));
        }
        let n = match v {
            ValueData::Null => 4,
            ValueData::Bool(b) => {
                if *b {
                    4
                } else {
                    5
                }
            }
            ValueData::Number(n) => {
                if n.as_str().trim_start_matches('-').len() > MAX_JSON_INTEGER_DIGITS {
                    return Err(err(IntegrationErrorKind::Encoding, &path));
                }
                n.as_str().len()
            }
            ValueData::String(s) => {
                if s.len()
                    > l.json
                        .max_bytes
                        .min(MAX_INTEGRATION_DOCUMENT_BYTES)
                        .saturating_sub(bytes)
                {
                    return Err(err(IntegrationErrorKind::Bytes, &path));
                }
                quoted_len(s)
            }
            ValueData::Array(a) => {
                if a.len() > l.json.max_nodes.saturating_sub(nodes) {
                    return Err(err(IntegrationErrorKind::Nodes, &path));
                }
                pending.extend(
                    a.iter()
                        .enumerate()
                        .rev()
                        .map(|(i, v)| (v, d + 1, format!("{path}[{i}]"))),
                );
                2usize.saturating_add(a.len().saturating_sub(1))
            }
            ValueData::Object(o) => {
                if o.len() > l.json.max_nodes.saturating_sub(nodes) {
                    return Err(err(IntegrationErrorKind::Nodes, &path));
                }
                let key_bytes = o.keys().fold(0usize, |n, k| n.saturating_add(k.len()));
                if key_bytes
                    > l.json
                        .max_bytes
                        .min(MAX_INTEGRATION_DOCUMENT_BYTES)
                        .saturating_sub(bytes)
                {
                    return Err(err(IntegrationErrorKind::Bytes, &path));
                }
                pending.extend(o.iter().rev().map(|(k, v)| (v, d + 1, key_path(&path, k))));
                o.keys()
                    .fold(2usize.saturating_add(o.len().saturating_sub(1)), |n, k| {
                        n.saturating_add(quoted_len(k)).saturating_add(1)
                    })
            }
        };
        bytes = bytes.saturating_add(n);
        if bytes > l.json.max_bytes.min(MAX_INTEGRATION_DOCUMENT_BYTES) {
            return Err(err(IntegrationErrorKind::Bytes, &path));
        }
    }
    Ok(())
}
/// Locate with the existing Core detector; values never appear in errors.
pub(crate) fn credentials(v: &ValueData, path: &str) -> Result<()> {
    let mut pending = vec![(v, path.to_string())];
    while let Some((v, p)) = pending.pop() {
        match v {
            ValueData::String(_) => {
                ensure_no_credential_material(v)
                    .map_err(|_| err(IntegrationErrorKind::Credential, &p))?;
            }
            ValueData::Array(a) => pending.extend(
                a.iter()
                    .enumerate()
                    .rev()
                    .map(|(i, v)| (v, format!("{p}[{i}]"))),
            ),
            ValueData::Object(o) => {
                for (k, v) in o.iter().rev() {
                    let at = key_path(&p, k);
                    credential_key(
                        k,
                        matches!(v, ValueData::Null)
                            || matches!(v,ValueData::String(s) if s.is_empty()),
                        &at,
                    )?;
                    pending.push((v, at));
                }
            }
            _ => {}
        }
    }
    Ok(())
}
pub(crate) fn credential_key(k: &str, empty: bool, p: &str) -> Result<()> {
    ensure_no_credential_material(&obj([(
        k,
        if empty {
            ValueData::Null
        } else {
            ValueData::Bool(true)
        },
    )]))
    .map_err(|_| err(IntegrationErrorKind::Credential, p))
}
pub(crate) fn parse(b: &[u8], l: IntegrationLimits) -> Result<ValueData> {
    let mut json = l.json;
    json.max_bytes = json.max_bytes.min(MAX_INTEGRATION_DOCUMENT_BYTES);
    parse_json_with_limits(b, json).map_err(|e| match e {
        JsonDecodeError::Limit(k) => err(
            match k {
                JsonLimit::Bytes => IntegrationErrorKind::Bytes,
                JsonLimit::Depth => IntegrationErrorKind::Depth,
                JsonLimit::Nodes => IntegrationErrorKind::Nodes,
            },
            "$",
        ),
        JsonDecodeError::Json { path, .. } => err(IntegrationErrorKind::Schema, &path),
    })
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub(crate) struct Frame {
    data: ValueData,
    bytes: Vec<u8>,
}
impl Frame {
    pub fn new(data: ValueData, l: IntegrationLimits) -> Result<Self> {
        bounded(&data, l, "$")?;
        credentials(&data, "$")?;
        let bytes = canonical_json(&data).map_err(|_| err(IntegrationErrorKind::Encoding, "$"))?;
        Ok(Self { data, bytes })
    }
    pub fn data(&self) -> ValueData {
        self.data.clone()
    }
    pub fn bytes(&self) -> Vec<u8> {
        self.bytes.clone()
    }
    pub fn canonical(&self, bytes: &[u8]) -> Result<()> {
        if bytes != self.bytes {
            return Err(err(IntegrationErrorKind::Canonical, "$"));
        }
        Ok(())
    }
}
