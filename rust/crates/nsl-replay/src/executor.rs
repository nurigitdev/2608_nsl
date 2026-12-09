use crate::*;
use nsl_audit::{SnapshotRef, SnapshotStore, nsl_value_hash};
use nsl_contract::{ToolCapability, ToolContractCatalog};
use nsl_core::Value;
use nsl_runtime::*;
use std::sync::Mutex;

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct RecordedToolCall {
    pub tool_id: String,
    pub tool_version: String,
    pub argument_hash: String,
    pub result_ref: SnapshotRef,
}
impl RecordedToolCall {
    pub fn to_data(&self) -> ValueData {
        obj([
            ("tool_id", self.tool_id.as_str().into()),
            ("tool_version", self.tool_version.as_str().into()),
            ("argument_hash", self.argument_hash.as_str().into()),
            ("result_ref", self.result_ref.to_data()),
        ])
    }
}
pub fn argument_hash(request: &ToolCallRequest, l: ReplayLimits) -> ReplayResult<String> {
    // Validate borrowed values before cloning into an aggregate.
    for e in request.arguments.values() {
        nsl_value_hash(e.value(), l.json)
            .map_err(|_| error(ReplayErrorKind::Encoding, "$.arguments"))?;
    }
    nsl_value_hash(
        &Value::Record(
            request
                .arguments
                .iter()
                .map(|(k, v)| (k.clone(), v.value().clone()))
                .collect(),
        ),
        l.json,
    )
    .map_err(|_| error(ReplayErrorKind::Encoding, "$.arguments"))
}
fn port_error(e: ReplayError) -> ToolCallError {
    ToolCallError::Provider(e.to_string())
}

/// READ recording wrapper. The delegate and store are host-injected boundaries.
/// A result is validated against the actual registered contract BEFORE storage.
pub struct RecordingToolExecutor<'a> {
    delegate: &'a dyn ToolExecutionPort,
    catalog: &'a ToolContractCatalog,
    pub(crate) snapshots: &'a dyn SnapshotStore,
    pub(crate) policy: DataHandlingPolicy,
    limits: ReplayLimits,
    calls: Mutex<Vec<RecordedToolCall>>,
}
impl<'a> RecordingToolExecutor<'a> {
    pub fn new(
        delegate: &'a dyn ToolExecutionPort,
        catalog: &'a ToolContractCatalog,
        snapshots: &'a dyn SnapshotStore,
        policy: DataHandlingPolicy,
        limits: ReplayLimits,
    ) -> Self {
        Self {
            delegate,
            catalog,
            snapshots,
            policy,
            limits,
            calls: Mutex::new(vec![]),
        }
    }
    pub fn recorded_calls(&self) -> ReplayResult<Vec<RecordedToolCall>> {
        self.calls
            .lock()
            .map(|c| c.clone())
            .map_err(|_| error(ReplayErrorKind::State, "$.calls"))
    }
}
impl ToolExecutionPort for RecordingToolExecutor<'_> {
    fn execute<'a>(
        &'a self,
        request: &'a ToolCallRequest,
        cancellation: CancellationSignal,
    ) -> ToolExecutionFuture<'a> {
        Box::pin(async move {
            let contract = self
                .catalog
                .resolve(&request.tool_id, &request.tool_version)
                .map_err(|_| ToolCallError::Provider("unknown READ contract".into()))?;
            if contract.capability().known() != Some(ToolCapability::Read) {
                return Err(ToolCallError::Provider(
                    "recording requires a READ contract".into(),
                ));
            }
            ToolContractValidator.validate_request(request, contract)?;
            let argument_hash = argument_hash(request, self.limits).map_err(port_error)?;
            let mut result = self.delegate.execute(request, cancellation).await?;
            ToolContractValidator.validate_result_structure(Some(&result), request)?;
            ToolContractValidator.validate_result(&result, contract)?;
            nsl_value_hash(&result.value, self.limits.json)
                .map_err(|_| port_error(error(ReplayErrorKind::Encoding, "$.result.value")))?;
            ToolContractValidator.validate_result_hash(&result, self.limits.max_decimal_bytes)?;
            let value = crate::envelope::encode(&result, self.limits).map_err(port_error)?;
            let hash_material = obj([
                ("tool_id", result.tool_id.as_str().into()),
                ("tool_version", result.tool_version.as_str().into()),
                (
                    "value",
                    result
                        .value
                        .to_data(self.limits.max_decimal_bytes)
                        .map_err(ResultEncodingError::from)?,
                ),
                ("presence", result.presence.as_str().into()),
                ("completeness", result.completeness.as_str().into()),
                ("result_hash", result.result_hash.as_str().into()),
            ]);
            let reference = self
                .snapshots
                .put(
                    &request.principal.tenant_id,
                    &value,
                    result.classification,
                    self.policy.snapshot_retention_days(),
                    Some(&SnapshotValue::Encoded(hash_material)),
                )
                .map_err(|e| port_error(e.into()))?;
            self.calls
                .lock()
                .map_err(|_| port_error(error(ReplayErrorKind::State, "$.calls")))?
                .push(RecordedToolCall {
                    tool_id: request.tool_id.clone(),
                    tool_version: request.tool_version.clone(),
                    argument_hash,
                    result_ref: reference.clone(),
                });
            result.snapshot_ref = Some(reference.snapshot_id);
            Ok(result)
        })
    }
}
struct ReplayState {
    index: usize,
    call_count: usize,
    last_error: Option<ReplayError>,
}
/// No live provider is accepted or retained by this executor.
pub struct ReplayToolExecutor<'a> {
    calls: &'a [RecordedToolCall],
    snapshots: &'a dyn SnapshotStore,
    catalog: Option<&'a ToolContractCatalog>,
    limits: ReplayLimits,
    state: Mutex<ReplayState>,
}
impl<'a> ReplayToolExecutor<'a> {
    pub fn new(
        calls: &'a [RecordedToolCall],
        snapshots: &'a dyn SnapshotStore,
        limits: ReplayLimits,
    ) -> Self {
        Self {
            calls,
            snapshots,
            catalog: None,
            limits,
            state: Mutex::new(ReplayState {
                index: 0,
                call_count: 0,
                last_error: None,
            }),
        }
    }
    /// The Runtime facade supplies its actual registered contracts. Standalone
    /// callers still get identity, structured-value and result-hash validation.
    pub fn with_catalog(mut self, catalog: &'a ToolContractCatalog) -> Self {
        self.catalog = Some(catalog);
        self
    }
    pub fn call_count(&self) -> ReplayResult<usize> {
        self.state
            .lock()
            .map(|s| s.call_count)
            .map_err(|_| error(ReplayErrorKind::State, "$.calls"))
    }
    pub fn assert_consumed(&self) -> ReplayResult<()> {
        let s = self
            .state
            .lock()
            .map_err(|_| error(ReplayErrorKind::State, "$.calls"))?;
        if let Some(first) = &s.last_error {
            return Err(first.clone());
        }
        if s.index != self.calls.len() {
            return Err(error(ReplayErrorKind::Unconsumed, "$.calls"));
        }
        Ok(())
    }
    /// First protocol failure, shared by direct and ToolExecutionPort entry
    /// points. A later success/error can never erase or replace it.
    pub fn last_error(&self) -> ReplayResult<Option<ReplayError>> {
        self.state
            .lock()
            .map(|s| s.last_error.clone())
            .map_err(|_| error(ReplayErrorKind::State, "$.calls"))
    }
    fn complete(
        &self,
        result: ReplayResult<ToolResultEnvelope>,
    ) -> ReplayResult<ToolResultEnvelope> {
        let mut s = self
            .state
            .lock()
            .map_err(|_| error(ReplayErrorKind::State, "$.calls"))?;
        // A concurrent call can fail while this call is inside a foreign store.
        if let Some(first) = &s.last_error {
            return Err(first.clone());
        }
        if let Err(e) = &result {
            s.last_error = Some(e.clone());
        }
        result
    }
    fn locate(index: usize, section: &str, e: ReplayError) -> ReplayError {
        error(
            e.kind,
            &format!(
                "$.calls[{index}]{section}{}",
                e.path.trim_start_matches('$')
            ),
        )
    }
    fn restore(
        &self,
        index: usize,
        expected: &RecordedToolCall,
        request: &ToolCallRequest,
    ) -> ReplayResult<ToolResultEnvelope> {
        let at = |field: &str| {
            error(
                ReplayErrorKind::Invocation,
                &format!("$.calls[{index}].{field}"),
            )
        };
        if expected.tool_id != request.tool_id {
            return Err(at("tool_id"));
        }
        if expected.tool_version != request.tool_version {
            return Err(at("tool_version"));
        }
        let hash = argument_hash(request, self.limits).map_err(|e| Self::locate(index, "", e))?;
        if expected.argument_hash != hash {
            return Err(at("arguments"));
        }
        let contract = self
            .catalog
            .map(|c| {
                c.resolve(&request.tool_id, &request.tool_version)
                    .map_err(|_| at("contract"))
            })
            .transpose()?;
        if let Some(c) = contract {
            if c.capability().known() != Some(ToolCapability::Read) {
                return Err(at("contract.capability"));
            }
            ToolContractValidator
                .validate_request(request, c)
                .map_err(|_| at("request"))?;
        }
        let stored = self
            .snapshots
            .get(&expected.result_ref, &request.principal)
            .map_err(|e| Self::locate(index, ".snapshot", e.into()))?;
        let mut result =
            crate::envelope::decode(stored, self.limits).map_err(|e| Self::locate(index, "", e))?;
        if result.tool_id != expected.tool_id {
            return Err(at("result.tool_id"));
        }
        if result.tool_version != expected.tool_version {
            return Err(at("result.tool_version"));
        }
        result.invocation_id = request.invocation_id.clone();
        ToolContractValidator
            .validate_result_structure(Some(&result), request)
            .map_err(|_| at("result"))?;
        if !tool_value_conforms_to_type(&result.value, &result.type_info) {
            return Err(at("result.value"));
        }
        ToolContractValidator
            .validate_result_hash(&result, self.limits.max_decimal_bytes)
            .map_err(|_| at("result.result_hash"))?;
        if let Some(c) = contract {
            ToolContractValidator
                .validate_result(&result, c)
                .map_err(|_| at("result.contract"))?;
        }
        result.snapshot_ref = Some(expected.result_ref.snapshot_id.clone());
        Ok(result)
    }
    pub fn replay(&self, request: &ToolCallRequest) -> ReplayResult<ToolResultEnvelope> {
        let index = {
            let mut s = self
                .state
                .lock()
                .map_err(|_| error(ReplayErrorKind::State, "$.calls"))?;
            // Attempts remain telemetry even after failure; no later cursor
            // movement or snapshot access is permitted in a failed session.
            s.call_count = s.call_count.saturating_add(1);
            if let Some(first) = &s.last_error {
                return Err(first.clone());
            }
            let index = s.index;
            if index >= self.calls.len() {
                let e = error(ReplayErrorKind::ExtraCall, &format!("$.calls[{index}]"));
                s.last_error = Some(e.clone());
                return Err(e);
            }
            // Preserve the Oracle's initial reservation/cursor order. Validity
            // is now a separate invariant from exhaustion.
            s.index += 1;
            index
        };
        self.complete(self.restore(index, &self.calls[index], request))
    }
}
impl ToolExecutionPort for ReplayToolExecutor<'_> {
    fn execute<'a>(
        &'a self,
        request: &'a ToolCallRequest,
        _: CancellationSignal,
    ) -> ToolExecutionFuture<'a> {
        Box::pin(async move { self.replay(request).map_err(port_error) })
    }
}

#[cfg(test)]
mod state_failure_tests {
    use super::*;
    use nsl_audit::{DevelopmentInMemorySnapshotStore, SnapshotTime};
    use std::{
        panic::{AssertUnwindSafe, catch_unwind},
        sync::Arc,
    };
    #[test]
    fn poisoned_executor_state_returns_safe_failures_instead_of_panicking() {
        let limits = ReplayLimits {
            json: nsl_core::JsonLimits {
                max_bytes: 1000,
                max_depth: 10,
                max_nodes: 100,
            },
            max_decimal_bytes: 1000,
        };
        let store = DevelopmentInMemorySnapshotStore::new(
            Arc::new("2026-01-01T00:00:00Z".parse::<SnapshotTime>().unwrap()),
            limits.json,
        );
        let exe = ReplayToolExecutor::new(&[], &store, limits);
        let _ = catch_unwind(AssertUnwindSafe(|| {
            let _guard = exe.state.lock().unwrap();
            panic!("synthetic interrupted state update");
        }));
        assert_eq!(exe.call_count().unwrap_err().kind, ReplayErrorKind::State);
        assert_eq!(exe.last_error().unwrap_err().kind, ReplayErrorKind::State);
        assert_eq!(
            exe.assert_consumed().unwrap_err().kind,
            ReplayErrorKind::State
        );
        let request = ToolCallRequest {
            execution_id: "exec-a".into(),
            invocation_id: "inv-a".into(),
            node_id: "read0001".into(),
            tool_id: "TEST.READ".into(),
            tool_version: "1.0.0".into(),
            contract_hash: "unused".into(),
            arguments: Default::default(),
            principal: ExecutionPrincipal {
                tenant_id: "tenant-a".into(),
                subject_id: "subject-a".into(),
                actor_type: "USER".into(),
                roles: Default::default(),
                scopes: Default::default(),
                auth_context_ref: "auth:reference".into(),
                verification: PrincipalVerification::Verified,
                on_behalf_of: None,
            },
            authorization_decision_ref: "authz:a".into(),
        };
        let rt = tokio::runtime::Builder::new_current_thread()
            .build()
            .unwrap();
        let e = rt
            .block_on(exe.execute(&request, CancellationSignal::default()))
            .unwrap_err();
        assert!(matches!(e, ToolCallError::Provider(_)));
        assert!(!e.to_string().contains("synthetic"));
        assert!(std::error::Error::source(&e).is_none());
    }
}

#[cfg(test)]
#[path = "../tests/internal/private_executor.rs"]
mod r13_s04_tests;
