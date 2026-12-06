use crate::*;
use std::collections::BTreeSet;

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ReplayDifference {
    pub path: String,
    pub original: ValueData,
    pub replayed: ValueData,
}
impl ReplayDifference {
    pub fn to_data(&self) -> ValueData {
        obj([
            ("path", self.path.as_str().into()),
            ("original", self.original.clone()),
            ("replayed", self.replayed.clone()),
        ])
    }
}
// Oracle's JSON semantic comparison retains Python bool/int equality.
fn equal(a: &ValueData, b: &ValueData) -> bool {
    match (a, b) {
        (ValueData::Bool(b), ValueData::Number(n)) | (ValueData::Number(n), ValueData::Bool(b)) => {
            n.as_str() == if *b { "1" } else { "0" }
        }
        _ => a == b,
    }
}
pub fn compare_replay_values(
    original: &ValueData,
    replayed: &ValueData,
    limits: ReplayLimits,
) -> ReplayResult<Vec<ReplayDifference>> {
    nsl_audit::value_hash(original, limits.json)
        .map_err(|_| error(ReplayErrorKind::Encoding, "$.original"))?;
    nsl_audit::value_hash(replayed, limits.json)
        .map_err(|_| error(ReplayErrorKind::Encoding, "$.replayed"))?;
    let mut differences = vec![];
    let mut pending = vec![(Some(original), Some(replayed), String::new())];
    let missing = obj([("$missing", ValueData::Bool(true))]);
    while let Some((a, b, path)) = pending.pop() {
        let (Some(a), Some(b)) = (a, b) else {
            differences.push(ReplayDifference {
                path,
                original: a.unwrap_or(&missing).clone(),
                replayed: b.unwrap_or(&missing).clone(),
            });
            continue;
        };
        let children: Vec<(String, Option<&ValueData>, Option<&ValueData>)> = match (a, b) {
            (ValueData::Object(a), ValueData::Object(b)) => a
                .keys()
                .chain(b.keys())
                .collect::<BTreeSet<_>>()
                .into_iter()
                .map(|k| {
                    (
                        format!("{path}/{}", k.replace('~', "~0").replace('/', "~1")),
                        a.get(k),
                        b.get(k),
                    )
                })
                .collect(),
            (ValueData::Array(a), ValueData::Array(b)) => (0..a.len().max(b.len()))
                .map(|i| (format!("{path}/{i}"), a.get(i), b.get(i)))
                .collect(),
            _ => {
                if !equal(a, b) {
                    differences.push(ReplayDifference {
                        path: if path.is_empty() { "/".into() } else { path },
                        original: a.clone(),
                        replayed: b.clone(),
                    });
                }
                continue;
            }
        };
        // Push leaf work too, so missing and nested differences share DFS order.
        for (path, a, b) in children.into_iter().rev() {
            pending.push((a, b, path));
        }
    }
    Ok(differences)
}
