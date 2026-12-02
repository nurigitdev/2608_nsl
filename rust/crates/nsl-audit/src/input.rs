use crate::{data::*, *};
use nsl_core::{MAX_JSON_INTEGER_DIGITS, REDACTED, is_credential_key, redact_text};
use std::collections::BTreeSet;

/// JSON-shaped host metadata. Objects retain insertion order to preserve the
/// Oracle's last-write rule when distinct keys redact to the same safe key.
/// Object keys must be unique, as in an already constructed Python dict.
#[derive(Clone, Eq, PartialEq)]
pub enum AuditInput {
    Null,
    Bool(bool),
    Number(String),
    Text(String),
    Array(Vec<Self>),
    Object(Vec<(String, Self)>),
}
impl std::fmt::Debug for AuditInput {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("AuditInput { .. }")
    }
}
impl From<&ValueData> for AuditInput {
    fn from(v: &ValueData) -> Self {
        match v {
            ValueData::Null => Self::Null,
            ValueData::Bool(b) => Self::Bool(*b),
            ValueData::Number(n) => Self::Number(n.as_str().into()),
            ValueData::String(s) => Self::Text(s.clone()),
            ValueData::Array(a) => Self::Array(a.iter().map(Self::from).collect()),
            ValueData::Object(o) => {
                Self::Object(o.iter().map(|(k, v)| (k.clone(), Self::from(v))).collect())
            }
        }
    }
}
impl AuditInput {
    pub(crate) fn validate(&self, l: JsonLimits, root: &str) -> Result<()> {
        let mut pending = vec![(self, root.to_string(), 0usize)];
        let (mut nodes, mut bytes) = (0usize, 0usize);
        while let Some((v, path, depth)) = pending.pop() {
            if depth > l.max_depth {
                return Err(error(AuditErrorKind::Depth, &path));
            }
            nodes = nodes.saturating_add(1);
            if nodes > l.max_nodes {
                return Err(error(AuditErrorKind::Nodes, &path));
            }
            let n = match v {
                Self::Null => 4,
                Self::Bool(b) => {
                    if *b {
                        4
                    } else {
                        5
                    }
                }
                Self::Number(s) => {
                    if s.trim_start_matches('-').len() > MAX_JSON_INTEGER_DIGITS
                        || s.parse::<Integer>().is_err()
                    {
                        return Err(error(AuditErrorKind::IntegerRequired, &path));
                    }
                    s.len()
                }
                Self::Text(s) => quote_len(s),
                Self::Array(a) => {
                    pending.extend(
                        a.iter()
                            .enumerate()
                            .rev()
                            .map(|(i, v)| (v, format!("{path}[{i}]"), depth + 1)),
                    );
                    2usize.saturating_add(a.len().saturating_sub(1))
                }
                Self::Object(o) => {
                    let mut seen = BTreeSet::new();
                    for (k, _) in o {
                        if !seen.insert(k) {
                            return Err(error(AuditErrorKind::Schema, &path));
                        }
                    }
                    pending.extend(
                        o.iter()
                            .rev()
                            .map(|(k, v)| (v, format!("{path}.{k}"), depth + 1)),
                    );
                    o.iter().fold(
                        2usize.saturating_add(o.len().saturating_sub(1)),
                        |n, (k, _)| n.saturating_add(quote_len(k)).saturating_add(1),
                    )
                }
            };
            bytes = bytes.saturating_add(n);
            if bytes > l.max_bytes {
                return Err(error(AuditErrorKind::Bytes, &path));
            }
        }
        Ok(())
    }
    pub(crate) fn data(&self, redact: bool) -> ValueData {
        match self {
            Self::Null => ValueData::Null,
            Self::Bool(b) => ValueData::Bool(*b),
            Self::Number(n) => ValueData::Number(n.parse().expect("validated integer")),
            Self::Text(s) => ValueData::String(if redact { redact_text(s) } else { s.clone() }),
            Self::Array(a) => ValueData::Array(a.iter().map(|v| v.data(redact)).collect()),
            Self::Object(o) => ValueData::Object(
                o.iter()
                    .map(|(k, v)| {
                        let key = if redact { redact_text(k) } else { k.clone() };
                        let value = if redact && is_credential_key(k) {
                            ValueData::String(REDACTED.into())
                        } else {
                            v.data(redact)
                        };
                        (key, value)
                    })
                    .collect(),
            ),
        }
    }
}
/// Redact after validating every nested number, including under credential keys.
pub fn redact_data(input: &AuditInput, limits: JsonLimits) -> Result<ValueData> {
    input.validate(limits, "$")?;
    let data = input.data(true);
    checked_json(&data, limits)?;
    Ok(data)
}
