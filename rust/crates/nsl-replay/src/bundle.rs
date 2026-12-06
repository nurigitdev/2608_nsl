use crate::*;
use nsl_audit::{RUNTIME_VERSION, SnapshotRef, SnapshotStore};
use nsl_contract::ToolContractCatalog;
use nsl_core::{DataClassification, Value};
use nsl_ir::SkillObject;
use nsl_runtime::*;
use std::{collections::BTreeMap, sync::Arc};

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ReplayBundle {
    pub semantic_hash: String,
    pub tenant_id: String,
    pub inputs_ref: SnapshotRef,
    pub context_ref: SnapshotRef,
    pub tool_calls: Vec<RecordedToolCall>,
    pub original_execution_id: String,
    pub runtime_version: String,
    pub original_result_ref: Option<SnapshotRef>,
}
impl ReplayBundle {
    pub fn validate(&self) -> ReplayResult<()> {
        // Preserve Oracle constructor's nonempty (not stripped) string rule.
        for (key, value) in [
            ("semantic_hash", &self.semantic_hash),
            ("tenant_id", &self.tenant_id),
            ("original_execution_id", &self.original_execution_id),
            ("runtime_version", &self.runtime_version),
        ] {
            if value.is_empty() {
                return Err(error(ReplayErrorKind::Identity, &format!("$.{key}")));
            }
        }
        for reference in [&self.inputs_ref, &self.context_ref]
            .into_iter()
            .chain(self.tool_calls.iter().map(|c| &c.result_ref))
            .chain(self.original_result_ref.iter())
        {
            if reference.tenant_id != self.tenant_id {
                return Err(error(ReplayErrorKind::CrossTenant, "$.references"));
            }
        }
        Ok(())
    }
    pub fn to_data(&self) -> ValueData {
        obj([
            ("semantic_hash", self.semantic_hash.as_str().into()),
            ("tenant_id", self.tenant_id.as_str().into()),
            ("inputs_ref", self.inputs_ref.to_data()),
            ("context_ref", self.context_ref.to_data()),
            (
                "tool_calls",
                ValueData::Array(
                    self.tool_calls
                        .iter()
                        .map(RecordedToolCall::to_data)
                        .collect(),
                ),
            ),
            (
                "original_execution_id",
                self.original_execution_id.as_str().into(),
            ),
            ("runtime_version", self.runtime_version.as_str().into()),
            (
                "original_result_ref",
                self.original_result_ref
                    .as_ref()
                    .map_or(ValueData::Null, SnapshotRef::to_data),
            ),
        ])
    }
}
fn highest(classes: impl IntoIterator<Item = DataClassification>) -> DataClassification {
    classes
        .into_iter()
        .max_by_key(|v| match v {
            DataClassification::Public => 0,
            DataClassification::Internal => 1,
            DataClassification::Confidential => 2,
            DataClassification::Restricted => 3,
        })
        .unwrap_or(DataClassification::Public)
}
#[allow(clippy::too_many_arguments)]
pub fn create_replay_bundle(
    skill: &SkillObject,
    request: &ExecutionRequest,
    original: &ExecutionResult,
    recorder: &RecordingToolExecutor<'_>,
    snapshots: &dyn SnapshotStore,
    runtime_version: &str,
    limits: ReplayLimits,
) -> ReplayResult<ReplayBundle> {
    if original.execution_id != request.identity().execution_id() {
        return Err(error(ReplayErrorKind::Binding, "$.original.execution_id"));
    }
    if original.semantic_hash != skill.semantic_hash.as_str() {
        return Err(error(ReplayErrorKind::Binding, "$.original.semantic_hash"));
    }
    if !std::ptr::addr_eq(recorder.snapshots, snapshots) {
        return Err(error(ReplayErrorKind::Binding, "$.snapshots"));
    }
    let security = request.security_context();
    if recorder.policy != security.data_policy {
        return Err(error(ReplayErrorKind::Binding, "$.policy"));
    }
    let inputs = skill
        .inputs
        .iter()
        .filter_map(|s| {
            request
                .inputs()
                .get(&s.name)
                .map(|v| (s.name.clone(), v.clone()))
        })
        .collect();
    let mut context = BTreeMap::new();
    for s in &skill.contexts {
        let mut current = request.runtime_context();
        let mut found = None;
        for (i, key) in s.path.iter().enumerate() {
            let Some(v) = current.get(key) else {
                break;
            };
            if i + 1 == s.path.len() {
                found = Some(v.clone());
            } else if let Value::Record(next) = v {
                current = next;
            } else {
                break;
            }
        }
        if let Some(value) = found {
            let mut target = &mut context;
            for key in &s.path[..s.path.len() - 1] {
                let Value::Record(next) = target
                    .entry(key.clone())
                    .or_insert_with(|| Value::Record(BTreeMap::new()))
                else {
                    return Err(error(ReplayErrorKind::Binding, "$.context"));
                };
                target = next;
            }
            target.insert(s.path.last().expect("found nonempty path").clone(), value);
        }
    }
    let tenant = &security.principal.tenant_id;
    let retention = security.data_policy.snapshot_retention_days();
    let inputs_ref = snapshots.put(
        tenant,
        &SnapshotValue::Nsl(Value::Record(inputs)),
        highest(skill.inputs.iter().map(|s| s.classification)),
        retention,
        None,
    )?;
    let context_ref = snapshots.put(
        tenant,
        &SnapshotValue::Nsl(Value::Record(context)),
        highest(skill.contexts.iter().map(|s| s.classification)),
        retention,
        None,
    )?;
    let original = SnapshotValue::Encoded(
        original
            .semantic_view(limits.max_decimal_bytes)
            .map_err(|_| error(ReplayErrorKind::Encoding, "$.original"))?,
    );
    bounded(&original, limits)?;
    let original_result_ref = snapshots.put(
        tenant,
        &original,
        highest(
            skill
                .inputs
                .iter()
                .map(|s| s.classification)
                .chain(skill.contexts.iter().map(|s| s.classification))
                .chain(skill.outputs.iter().map(|s| s.classification)),
        ),
        retention,
        None,
    )?;
    let bundle = ReplayBundle {
        semantic_hash: skill.semantic_hash.to_string(),
        tenant_id: tenant.clone(),
        inputs_ref,
        context_ref,
        tool_calls: recorder.recorded_calls()?,
        original_execution_id: request.identity().execution_id().into(),
        runtime_version: runtime_version.into(),
        original_result_ref: Some(original_result_ref),
    };
    bundle.validate()?;
    Ok(bundle)
}
pub type ReplayInputs = (BTreeMap<String, Value>, BTreeMap<String, Value>);
pub fn load_replay_inputs(
    bundle: &ReplayBundle,
    snapshots: &dyn SnapshotStore,
    principal: &ExecutionPrincipal,
    limits: ReplayLimits,
) -> ReplayResult<ReplayInputs> {
    bundle.validate()?;
    if bundle.tenant_id != principal.tenant_id {
        return Err(error(ReplayErrorKind::CrossTenant, "$.tenant_id"));
    }
    let load = |reference| {
        let value = snapshots.get(reference, principal)?;
        bounded(&value, limits)?;
        match value {
            SnapshotValue::Nsl(Value::Record(v)) => Ok(v),
            _ => Err(error(ReplayErrorKind::InvalidSnapshot, "$.inputs")),
        }
    };
    Ok((load(&bundle.inputs_ref)?, load(&bundle.context_ref)?))
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ReplayExecution {
    pub result: ExecutionResult,
    pub tool_call_count: usize,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ReplayReport {
    pub execution: ReplayExecution,
    pub matches: bool,
    pub differences: Vec<ReplayDifference>,
    pub original_runtime_version: String,
    pub replay_runtime_version: String,
    pub runtime_version_changed: bool,
}
/// Only replay snapshots supply tool results. Current authorization, limits,
/// production trust admission and measurements still belong to Runtime.
pub struct ReplayRuntime<'a> {
    pub catalog: &'a ToolContractCatalog,
    pub authorizer: &'a dyn ReadAuthorizationPort,
    pub measurements: &'a dyn ToolMeasurementSink,
    pub options: RuntimeOptions,
}
pub struct ReplayRequest<'a> {
    pub execution_id: &'a str,
    pub principal: ExecutionPrincipal,
    pub policy: DataHandlingPolicy,
}
pub async fn replay_previous_execution(
    bundle: &ReplayBundle,
    skill: Arc<SkillObject>,
    request: ReplayRequest<'_>,
    snapshots: &dyn SnapshotStore,
    runtime: &ReplayRuntime<'_>,
    limits: ReplayLimits,
) -> ReplayResult<ReplayExecution> {
    if request
        .execution_id
        .chars()
        .all(|ch| ch.is_whitespace() || matches!(ch, '\u{1c}'..='\u{1f}'))
    {
        return Err(error(ReplayErrorKind::Identity, "$.replay_execution_id"));
    }
    if bundle.semantic_hash != skill.semantic_hash.as_str() {
        return Err(error(ReplayErrorKind::Binding, "$.semantic_hash"));
    }
    let (inputs, context) = load_replay_inputs(bundle, snapshots, &request.principal, limits)?;
    let tools = ReplayToolExecutor::new(&bundle.tool_calls, snapshots, limits)
        .with_catalog(runtime.catalog);
    let request = ExecutionRequest::new(
        request.execution_id.into(),
        inputs,
        context,
        ExecutionSecurityContext {
            principal: request.principal,
            data_policy: request.policy,
        },
        None,
    )
    .map_err(|_| error(ReplayErrorKind::Identity, "$.request"))?;
    let result = RuntimeEngine::new(
        runtime.catalog,
        &tools,
        runtime.authorizer,
        runtime.measurements,
        runtime.options,
    )
    .execute(skill, request)
    .await;
    // Replay validity takes precedence over generic Runtime error projection.
    if let Some(first) = tools.last_error()? {
        return Err(first);
    }
    let result = result.map_err(|_| error(ReplayErrorKind::Runtime, "$.execution"))?;
    tools.assert_consumed()?;
    Ok(ReplayExecution {
        result,
        tool_call_count: tools.call_count()?,
    })
}
#[allow(clippy::too_many_arguments)]
pub async fn replay_and_compare(
    bundle: &ReplayBundle,
    skill: Arc<SkillObject>,
    request: ReplayRequest<'_>,
    snapshots: &dyn SnapshotStore,
    runtime: &ReplayRuntime<'_>,
    runtime_version: &str,
    limits: ReplayLimits,
) -> ReplayResult<ReplayReport> {
    if runtime_version.is_empty() {
        return Err(error(ReplayErrorKind::Identity, "$.runtime_version"));
    }
    let reference = bundle
        .original_result_ref
        .as_ref()
        .ok_or_else(|| error(ReplayErrorKind::Binding, "$.original_result_ref"))?;
    let original = snapshots.get(reference, &request.principal)?;
    bounded(&original, limits)?;
    let SnapshotValue::Encoded(original @ ValueData::Object(_)) = original else {
        return Err(error(ReplayErrorKind::InvalidSnapshot, "$.original"));
    };
    let execution =
        replay_previous_execution(bundle, skill, request, snapshots, runtime, limits).await?;
    let replayed = execution
        .result
        .semantic_view(limits.max_decimal_bytes)
        .map_err(|_| error(ReplayErrorKind::Encoding, "$.replayed"))?;
    let differences = compare_replay_values(&original, &replayed, limits)?;
    Ok(ReplayReport {
        execution,
        matches: differences.is_empty(),
        differences,
        original_runtime_version: bundle.runtime_version.clone(),
        replay_runtime_version: runtime_version.into(),
        runtime_version_changed: bundle.runtime_version != runtime_version,
    })
}
pub const REPLAY_RUNTIME_VERSION: &str = RUNTIME_VERSION;
