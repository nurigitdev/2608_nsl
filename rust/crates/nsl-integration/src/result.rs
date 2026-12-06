use crate::{structured::native_guard, wire::*};
use nsl_core::*;
use nsl_runtime::ExecutionResult;
pub const NEX_RUNTIME_RESULT_FORMAT: &str = "NEX-NSL-RUNTIME-RESULT";
pub const NEX_RUNTIME_RESULT_SCHEMA_VERSION: &str = "1.0";
/// Validated detached wire data. No unchecked constructor or mutable result
/// access can introduce credential material after admission.
/// ```compile_fail
/// fn mutate(e: &mut nsl_integration::RuntimeResultEnvelope) { e.frame = todo!(); }
/// ```
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct RuntimeResultEnvelope(Frame);
fn type_guard(ty: &TypeRef, l: IntegrationLimits, p: &str) -> Result<()> {
    let mut pending = vec![(ty, 0usize)];
    let mut nodes = 0usize;
    while let Some((ty, d)) = pending.pop() {
        if d > l.json.max_depth {
            return Err(err(IntegrationErrorKind::Depth, p));
        }
        nodes += 1;
        if nodes > l.json.max_nodes {
            return Err(err(IntegrationErrorKind::Nodes, p));
        }
        match ty.kind() {
            TypeKind::List(t) | TypeKind::Optional(t) => pending.push((t, d + 1)),
            TypeKind::Record { fields, .. } => {
                if fields.len() > l.json.max_nodes.saturating_sub(nodes) {
                    return Err(err(IntegrationErrorKind::Nodes, p));
                }
                pending.extend(fields.iter().map(|(_, t)| (t, d + 1)));
            }
            _ => {}
        }
    }
    Ok(())
}
impl RuntimeResultEnvelope {
    pub fn new(result: &ExecutionResult, l: IntegrationLimits) -> Result<Self> {
        // Bound borrowed output trees before the existing recursive result serializer.
        if result.outputs.len().saturating_add(result.checks.len()) > l.json.max_nodes {
            return Err(err(IntegrationErrorKind::Nodes, "$.runtime_result"));
        }
        let mut budget = l;
        budget.json.max_bytes = budget.json.max_bytes.min(MAX_INTEGRATION_DOCUMENT_BYTES);
        for (i, r) in result.outputs.iter().enumerate() {
            let p = format!("$.runtime_result.outputs[{i}].fields");
            if r.fields().len() > l.json.max_nodes {
                return Err(err(IntegrationErrorKind::Nodes, &p));
            }
            for (j, (name, v)) in r.fields().iter().enumerate() {
                let p = format!("{p}[{j}]");
                credential_key(
                    name,
                    matches!(v.value(), Value::Null)
                        || matches!(v.value(),Value::String(s)if s.is_empty()),
                    &format!("{p}.name"),
                )?;
                let (nodes, bytes) = native_guard(v.value(), &format!("{p}.value"), budget, false)?;
                budget.json.max_nodes = budget.json.max_nodes.saturating_sub(nodes);
                budget.json.max_bytes = budget.json.max_bytes.saturating_sub(bytes);
                type_guard(v.type_ref(), l, &format!("{p}.type"))?;
            }
        }
        let data = result
            .to_data(l.max_decimal_bytes.min(MAX_INTEGRATION_DOCUMENT_BYTES))
            .map_err(|_| err(IntegrationErrorKind::Encoding, "$.runtime_result"))?;
        Ok(Self(Frame::new(
            obj([
                ("format", text(NEX_RUNTIME_RESULT_FORMAT)),
                ("schema_version", text(NEX_RUNTIME_RESULT_SCHEMA_VERSION)),
                ("runtime_result", data),
            ]),
            l,
        )?))
    }
    pub fn to_data(&self) -> ValueData {
        self.0.data()
    }
    pub fn to_bytes(&self) -> Vec<u8> {
        self.0.bytes()
    }
}
