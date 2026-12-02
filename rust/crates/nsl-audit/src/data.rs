use crate::*;
use nsl_core::{MAX_JSON_INTEGER_DIGITS, canonical_json, redact_text};
use sha2::{Digest, Sha256};

pub(crate) fn error(kind: AuditErrorKind, path: &str) -> AuditError {
    AuditError {
        kind,
        path: redact_text(path),
    }
}
pub(crate) fn positive(value: &Integer) -> bool {
    value.as_str() != "0" && !value.as_str().starts_with('-')
}
pub(crate) fn object(
    fields: impl IntoIterator<Item = (impl Into<String>, ValueData)>,
) -> ValueData {
    ValueData::Object(fields.into_iter().map(|(k, v)| (k.into(), v)).collect())
}
pub(crate) fn optional(value: &Option<String>) -> ValueData {
    value
        .as_ref()
        .map_or(ValueData::Null, |s| ValueData::String(s.clone()))
}
pub(crate) fn check_metadata(text: &str, path: &str) -> Result<()> {
    // Already masked principal references remain admissible. An identity must
    // never be silently changed while constructing its hash material.
    // Oracle masking is not idempotent for assignment values ending in ']'.
    // Compare with an absent, credential-safe stand-in for complete mask tokens;
    // partial masks still fail. No raw credential can equal the absent stand-in.
    let mut stand_in = "NSL_MASKED_REFERENCE".to_string();
    while text.contains(&stand_in) {
        stand_in.push('_');
    }
    let normalized = text.replace(nsl_core::REDACTED, &stand_in);
    if redact_text(&normalized).replace(nsl_core::REDACTED, &stand_in) != normalized {
        return Err(error(AuditErrorKind::Credential, path));
    }
    Ok(())
}
pub(crate) fn quote_len(s: &str) -> usize {
    s.chars().fold(2usize, |n, c| {
        n.saturating_add(match c {
            '"' | '\\' | '\u{8}' | '\u{c}' | '\n' | '\r' | '\t' => 2,
            '\0'..='\u{1f}' => 6,
            _ => c.len_utf8(),
        })
    })
}
/// Check exact output bytes, nodes and depth before recursive cloning/encoding.
pub(crate) fn checked_json(data: &ValueData, l: JsonLimits) -> Result<Vec<u8>> {
    let mut pending = vec![(data, "$".to_string(), 0usize)];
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
                    return Err(error(AuditErrorKind::IntegerRequired, &path));
                }
                n.as_str().len()
            }
            ValueData::String(s) => quote_len(s),
            ValueData::Array(a) => {
                pending.extend(
                    a.iter()
                        .enumerate()
                        .rev()
                        .map(|(i, v)| (v, format!("{path}[{i}]"), depth + 1)),
                );
                2usize.saturating_add(a.len().saturating_sub(1))
            }
            ValueData::Object(o) => {
                pending.extend(
                    o.iter()
                        .rev()
                        .map(|(k, v)| (v, format!("{path}.{k}"), depth + 1)),
                );
                o.keys()
                    .fold(2usize.saturating_add(o.len().saturating_sub(1)), |n, k| {
                        n.saturating_add(quote_len(k)).saturating_add(1)
                    })
            }
        };
        bytes = bytes.saturating_add(n);
        if bytes > l.max_bytes {
            return Err(error(AuditErrorKind::Bytes, &path));
        }
    }
    canonical_json(data).map_err(|_| error(AuditErrorKind::IntegerRequired, "$"))
}
/// Hash encoded NSL values. This does not redact or assert authorization.
pub fn value_hash(data: &ValueData, limits: JsonLimits) -> Result<String> {
    let digest = Sha256::digest(checked_json(data, limits)?);
    Ok(format!(
        "sha256:{}",
        digest
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect::<String>()
    ))
}
/// Python value_hash applies dataclasses.asdict to a top-level Money before
/// encode_value. Nested Money values retain their normal tagged representation.
pub fn nsl_value_hash(value: &nsl_core::Value, limits: JsonLimits) -> Result<String> {
    use nsl_core::Value;
    let mut remaining = limits;
    let data = if let Value::Money(m) = value {
        typed_data(
            &Value::Record(std::collections::BTreeMap::from([
                ("amount".into(), Value::Decimal(m.amount().clone())),
                (
                    "currency".into(),
                    Value::String(m.currency().as_str().into()),
                ),
            ])),
            limits.max_depth,
            &mut remaining,
        )?
    } else {
        typed_data(value, limits.max_depth, &mut remaining)?
    };
    value_hash(&data, limits)
}
fn typed_data(
    value: &nsl_core::Value,
    depth: usize,
    remaining: &mut JsonLimits,
) -> Result<ValueData> {
    use nsl_core::Value;
    let (len, keys) = match value {
        Value::List(a) => (a.len(), 0usize),
        Value::Record(o) => (
            o.len(),
            o.keys().fold(0usize, |n, k| {
                n.saturating_add(quote_len(k)).saturating_add(1)
            }),
        ),
        _ => {
            let data = value
                .to_data(remaining.max_bytes)
                .map_err(|_| error(AuditErrorKind::Bytes, "$"))?;
            let mut l = *remaining;
            l.max_depth = depth;
            let bytes = checked_json(&data, l)?.len();
            let mut pending = vec![&data];
            let mut nodes = 0;
            while let Some(v) = pending.pop() {
                nodes += 1;
                match v {
                    ValueData::Object(o) => pending.extend(o.values()),
                    ValueData::Array(a) => pending.extend(a),
                    _ => {}
                }
            }
            remaining.max_bytes -= bytes;
            remaining.max_nodes -= nodes;
            return Ok(data);
        }
    };
    let bytes = 2usize
        .saturating_add(len.saturating_sub(1))
        .saturating_add(keys);
    if bytes > remaining.max_bytes {
        return Err(error(AuditErrorKind::Bytes, "$"));
    }
    if remaining.max_nodes == 0 || len > remaining.max_nodes - 1 {
        return Err(error(AuditErrorKind::Nodes, "$"));
    }
    if len > 0 && depth == 0 {
        return Err(error(AuditErrorKind::Depth, "$"));
    }
    remaining.max_bytes -= bytes;
    remaining.max_nodes -= 1;
    let child_depth = depth.saturating_sub(1);
    match value {
        Value::List(a) => Ok(ValueData::Array(
            a.iter()
                .map(|v| typed_data(v, child_depth, remaining))
                .collect::<Result<_>>()?,
        )),
        Value::Record(o) => Ok(ValueData::Object(
            o.iter()
                .map(|(k, v)| Ok((k.clone(), typed_data(v, child_depth, remaining)?)))
                .collect::<Result<_>>()?,
        )),
        _ => unreachable!(),
    }
}
pub(crate) fn increment(value: &Integer) -> Integer {
    let mut bytes = value.as_str().as_bytes().to_vec();
    let mut carry = true;
    for b in bytes.iter_mut().rev() {
        if *b == b'9' {
            *b = b'0';
        } else {
            *b += 1;
            carry = false;
            break;
        }
    }
    if carry {
        bytes.insert(0, b'1');
    }
    String::from_utf8(bytes)
        .expect("integer digits")
        .parse()
        .expect("canonical integer")
}
