use super::*;
use nsl_audit::{SnapshotOperation, SnapshotPrincipal, SnapshotRef, SnapshotResult};
use nsl_core::{ApprovalDecision, CommitState};
use nsl_runtime::{ApprovalEvidence, ExecutionPrincipal};
use nsl_write::{VerificationResult, WriteAttemptRecord, WriteOutcomeIdentity, WriteOutcomeRecord};

/// Native models remain separate from any external serialization format.
#[derive(Clone, Eq, PartialEq)]
pub enum WriteReplayValue {
    Approval(ApprovalEvidence),
    WriteRequest(WriteAttemptRecord),
    CommitOutcome(WriteOutcomeRecord),
    VerificationOutcome(VerificationResult),
}
impl WriteReplayValue {
    pub fn kind(&self) -> WriteReplayEvidenceKind {
        match self {
            Self::Approval(_) => WriteReplayEvidenceKind::Approval,
            Self::WriteRequest(_) => WriteReplayEvidenceKind::WriteRequest,
            Self::CommitOutcome(_) => WriteReplayEvidenceKind::CommitOutcome,
            Self::VerificationOutcome(_) => WriteReplayEvidenceKind::VerificationOutcome,
        }
    }
    /// Python Audit hashes dataclasses after asdict; native datetime fields use
    /// DateTime tags, not the plain ISO strings of the existing journal codec.
    pub fn snapshot_data(&self) -> ValueData {
        let (data, times): (ValueData, &[&str]) = match self {
            Self::Approval(v) => (v.to_data(), &["decided_at", "expires_at"]),
            Self::WriteRequest(v) => (v.to_data(), &["requested_at"]),
            Self::CommitOutcome(v) => (v.to_data(), &["recorded_at"]),
            Self::VerificationOutcome(v) => (v.to_data(), &["observed_at"]),
        };
        let ValueData::Object(mut fields) = data else {
            unreachable!()
        };
        for key in times {
            if let Some(value @ ValueData::String(_)) = fields.get_mut(*key) {
                *value = obj([("$type", "DateTime".into()), ("value", value.clone())]);
            }
        }
        ValueData::Object(fields)
    }
    pub fn snapshot_hash(&self, limits: ReplayLimits) -> ReplayResult<String> {
        nsl_audit::value_hash(&self.snapshot_data(), limits.json)
            .map_err(|_| error(ReplayErrorKind::Encoding, "$.evidence"))
    }
}
impl std::fmt::Debug for WriteReplayValue {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("WriteReplayValue { .. }")
    }
}

/// Trusted HOST protection port, not a label or an authorization capability.
/// Implementers must seal CONFIDENTIAL/RESTRICTED values, preserve exact reference
/// and independent plaintext integrity, enforce TTL and current verified
/// principal/scope/tenant on every get. No default or development implementation
/// is supplied. This trait does not assert durability or secure erasure.
/// ```compile_fail
/// fn plaintext_is_not_protected(s: &nsl_audit::DevelopmentInMemorySnapshotStore) {
///     let _: &dyn nsl_replay::ProtectedWriteReplayStore = s;
/// }
/// ```
pub trait ProtectedWriteReplayStore: Send + Sync {
    fn put_protected(
        &self,
        tenant_id: &str,
        value: &WriteReplayValue,
        classification: DataClassification,
        retention_days: &Integer,
    ) -> SnapshotResult<SnapshotRef>;
    fn get_protected(
        &self,
        reference: &SnapshotRef,
        principal: &nsl_runtime::ExecutionPrincipal,
    ) -> SnapshotResult<WriteReplayValue>;
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct WriteReplayEvidenceSpec {
    pub identity: WriteReplayIdentity,
    pub approval: ApprovalEvidence,
    pub write_request: Option<WriteAttemptRecord>,
    pub commit_outcome: Option<WriteOutcomeRecord>,
    pub verification_outcome: Option<VerificationResult>,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct RehydratedWriteReplayEvidence {
    spec: WriteReplayEvidenceSpec,
}
fn identity_pairs(i: &nsl_write::WriteOutcomeIdentitySpec) -> [(&'static str, &str); 9] {
    [
        ("tenant_id", &i.tenant_id),
        ("business_operation_id", &i.business_operation_id),
        ("invocation_id", &i.invocation_id),
        ("node_id", &i.node_id),
        ("tool_id", &i.tool_id),
        ("idempotency_key", &i.idempotency_key),
        ("payload_hash", &i.payload_hash),
        ("approval_request_id", &i.approval_request_id),
        ("write_intent_hash", &i.write_intent_hash),
    ]
}
pub(super) fn full_identity(
    actual: &WriteOutcomeIdentity,
    expected: &WriteOutcomeIdentity,
    path: &str,
) -> ReplayResult<()> {
    for ((key, a), (_, b)) in identity_pairs(actual.metadata())
        .into_iter()
        .zip(identity_pairs(expected.metadata()))
    {
        binding(a == b, &format!("{path}.{key}"))?;
    }
    Ok(())
}
pub(super) fn request_outcome(
    request: &WriteAttemptRecord,
    outcome: &WriteOutcomeRecord,
) -> ReplayResult<()> {
    let r = request.metadata();
    let o = outcome.metadata();
    let i = o.identity.metadata();
    binding(
        o.requested_record_hash == request.record_hash().as_str(),
        "$.commit_outcome.requested_record_hash",
    )?;
    for (key, a, b) in [
        ("tenant_id", &i.tenant_id, &r.tenant_id),
        (
            "business_operation_id",
            &i.business_operation_id,
            &r.business_operation_id,
        ),
        ("invocation_id", &i.invocation_id, &r.invocation_id),
        ("node_id", &i.node_id, &r.node_id),
        ("tool_id", &i.tool_id, &r.tool_id),
        ("idempotency_key", &i.idempotency_key, &r.idempotency_key),
        ("payload_hash", &i.payload_hash, &r.payload_hash),
        (
            "approval_request_id",
            &i.approval_request_id,
            &r.approval_request_id,
        ),
        (
            "write_intent_hash",
            &i.write_intent_hash,
            &r.write_intent_hash,
        ),
    ] {
        binding(a == b, &format!("$.commit_outcome.identity.{key}"))?;
    }
    Ok(())
}
impl RehydratedWriteReplayEvidence {
    pub fn new(spec: &WriteReplayEvidenceSpec, limits: ReplayLimits) -> ReplayResult<Self> {
        validate(spec)?;
        for value in values(spec) {
            value.snapshot_hash(limits)?;
        }
        Ok(Self { spec: spec.clone() })
    }
    pub fn metadata(&self) -> &WriteReplayEvidenceSpec {
        &self.spec
    }
}
fn validate(s: &WriteReplayEvidenceSpec) -> ReplayResult<()> {
    let i = s.identity.metadata();
    let a = &s.approval.metadata().bindings;
    for (key, left, right) in [
        ("tenant_id", &a.tenant_id, &i.tenant_id),
        ("execution_id", &a.execution_id, &i.execution_id),
        (
            "business_operation_id",
            &a.business_operation_id,
            &i.business_operation_id,
        ),
        (
            "skill_semantic_hash",
            &a.skill_semantic_hash,
            &i.skill_semantic_hash,
        ),
        (
            "approval_request_id",
            &a.approval_request_id,
            &i.approval_request_id,
        ),
        ("payload_hash", &a.payload_hash, &i.payload_hash),
        (
            "write_intent_hash",
            &a.write_intent_hash,
            &i.write_intent_hash,
        ),
    ] {
        binding(left == right, &format!("$.approval.{key}"))?;
    }
    if s.approval.metadata().decision == ApprovalDecision::Rejected {
        binding(
            s.write_request.is_none()
                && s.commit_outcome.is_none()
                && s.verification_outcome.is_none(),
            "$.approval.decision",
        )?;
        return Ok(());
    }
    let request = s
        .write_request
        .as_ref()
        .ok_or_else(|| error(ReplayErrorKind::Binding, "$.write_request"))?;
    let outcome = s
        .commit_outcome
        .as_ref()
        .ok_or_else(|| error(ReplayErrorKind::Binding, "$.commit_outcome"))?;
    let r = request.metadata();
    for (key, left, right) in [
        ("tenant_id", &r.tenant_id, &i.tenant_id),
        ("execution_id", &r.execution_id, &i.execution_id),
        (
            "business_operation_id",
            &r.business_operation_id,
            &i.business_operation_id,
        ),
        ("node_id", &r.node_id, &i.node_id),
        (
            "approval_request_id",
            &r.approval_request_id,
            &i.approval_request_id,
        ),
        ("payload_hash", &r.payload_hash, &i.payload_hash),
        (
            "write_intent_hash",
            &r.write_intent_hash,
            &i.write_intent_hash,
        ),
    ] {
        binding(left == right, &format!("$.write_request.{key}"))?;
    }
    binding(
        i.idempotency_key.as_deref() == Some(r.idempotency_key.as_str()),
        "$.write_request.idempotency_key",
    )?;
    request_outcome(request, outcome)?;
    if outcome.metadata().commit_state == CommitState::Committed {
        let v = s
            .verification_outcome
            .as_ref()
            .ok_or_else(|| error(ReplayErrorKind::Binding, "$.verification_outcome"))?
            .metadata();
        full_identity(
            &v.identity,
            &outcome.metadata().identity,
            "$.verification_outcome.identity",
        )?;
        binding(
            outcome.metadata().business_reference.as_deref() == Some(v.business_reference.as_str()),
            "$.verification_outcome.business_reference",
        )?;
    } else {
        binding(s.verification_outcome.is_none(), "$.verification_outcome")?;
    }
    Ok(())
}
fn values(s: &WriteReplayEvidenceSpec) -> Vec<WriteReplayValue> {
    let mut values = vec![WriteReplayValue::Approval(s.approval.clone())];
    values.extend(s.write_request.clone().map(WriteReplayValue::WriteRequest));
    values.extend(
        s.commit_outcome
            .clone()
            .map(WriteReplayValue::CommitOutcome),
    );
    values.extend(
        s.verification_outcome
            .clone()
            .map(WriteReplayValue::VerificationOutcome),
    );
    values
}
/// Validates the complete input graph and prepares all value hashes before the
/// first store call. Adapter failures may still leave a partial persisted prefix,
/// matching Oracle behavior; no rollback/durability claim is invented.
pub struct WriteReplayEvidenceComposer<'a> {
    store: &'a dyn ProtectedWriteReplayStore,
    retention: Integer,
    class: DataClassification,
    limits: ReplayLimits,
}
impl<'a> WriteReplayEvidenceComposer<'a> {
    pub fn new(
        store: &'a dyn ProtectedWriteReplayStore,
        retention_days: Integer,
        classification: DataClassification,
        limits: ReplayLimits,
    ) -> ReplayResult<Self> {
        if !positive(&retention_days) {
            return Err(error(ReplayErrorKind::Identity, "$.retention_days"));
        }
        if !protected(classification) {
            return Err(error(ReplayErrorKind::Protection, "$.classification"));
        }
        Ok(Self {
            store,
            retention: retention_days,
            class: classification,
            limits,
        })
    }
    pub fn compose(
        &self,
        spec: &WriteReplayEvidenceSpec,
    ) -> ReplayResult<ProtectedWriteReplayBundle> {
        validate(spec)?;
        let values = values(spec);
        let hashes = values
            .iter()
            .map(|v| v.snapshot_hash(self.limits))
            .collect::<ReplayResult<Vec<_>>>()?;
        // Also bound identity/record metadata before persistence.
        nsl_audit::value_hash(&spec.identity.to_data(), self.limits.json)
            .map_err(|_| error(ReplayErrorKind::Encoding, "$.identity"))?;
        let mut records = vec![];
        for (index, (value, hash)) in values.iter().zip(hashes).enumerate() {
            let reference = self.store.put_protected(
                &spec.identity.metadata().tenant_id,
                value,
                self.class,
                &self.retention,
            )?;
            binding(reference.value_hash == hash, "$.snapshot_ref.value_hash")?;
            binding(
                reference.classification == self.class,
                "$.snapshot_ref.classification",
            )?;
            records.push(WriteReplaySnapshotRecord::create(
                ((index + 1) as i64).into(),
                value.kind(),
                spec.identity.clone(),
                reference,
                self.limits,
            )?);
        }
        ProtectedWriteReplayBundle::create(spec.identity.clone(), records, self.limits)
    }
}
pub struct WriteReplayEvidenceLoader<'a> {
    store: &'a dyn ProtectedWriteReplayStore,
    limits: ReplayLimits,
}
impl<'a> WriteReplayEvidenceLoader<'a> {
    pub fn new(store: &'a dyn ProtectedWriteReplayStore, limits: ReplayLimits) -> Self {
        Self { store, limits }
    }
    pub fn load(
        &self,
        bundle: &ProtectedWriteReplayBundle,
        principal: &ExecutionPrincipal,
    ) -> ReplayResult<RehydratedWriteReplayEvidence> {
        let tenant = principal.authorize_snapshot(SnapshotOperation::Read)?;
        binding(
            tenant == bundle.source_identity().metadata().tenant_id,
            "$.principal.tenant_id",
        )?;
        let mut approval = None;
        let mut request = None;
        let mut outcome = None;
        let mut verification = None;
        for record in bundle.records() {
            let value = self.store.get_protected(record.snapshot_ref(), principal)?;
            binding(value.kind() == record.kind(), "$.snapshot.kind")?;
            binding(
                value.snapshot_hash(self.limits)? == record.snapshot_ref().value_hash,
                "$.snapshot.value_hash",
            )?;
            match value {
                WriteReplayValue::Approval(v) => approval = Some(v),
                WriteReplayValue::WriteRequest(v) => request = Some(v),
                WriteReplayValue::CommitOutcome(v) => outcome = Some(v),
                WriteReplayValue::VerificationOutcome(v) => verification = Some(v),
            }
        }
        let spec = WriteReplayEvidenceSpec {
            identity: bundle.source_identity().clone(),
            approval: approval.expect("bundle ordering includes approval"),
            write_request: request,
            commit_outcome: outcome,
            verification_outcome: verification,
        };
        RehydratedWriteReplayEvidence::new(&spec, self.limits)
    }
}
