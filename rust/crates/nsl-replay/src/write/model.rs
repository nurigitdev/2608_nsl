use super::*;
use nsl_audit::SnapshotRef;
use nsl_core::IdempotencyKey;
use std::collections::BTreeMap;

#[derive(Clone, Eq, PartialEq)]
pub struct WriteReplayIdentitySpec {
    pub tenant_id: String,
    pub execution_id: String,
    pub business_operation_id: String,
    pub skill_semantic_hash: String,
    pub node_id: String,
    pub approval_request_id: String,
    pub payload_hash: String,
    pub write_intent_hash: String,
    pub idempotency_key: Option<String>,
}
#[derive(Clone, Eq, PartialEq)]
pub struct WriteReplayIdentity(WriteReplayIdentitySpec);
impl WriteReplayIdentity {
    pub fn new(s: WriteReplayIdentitySpec) -> ReplayResult<Self> {
        for (key, value) in [
            ("tenant_id", &s.tenant_id),
            ("execution_id", &s.execution_id),
            ("business_operation_id", &s.business_operation_id),
            ("node_id", &s.node_id),
            ("approval_request_id", &s.approval_request_id),
        ] {
            required(value, &format!("$.identity.{key}"))?;
        }
        for (key, value) in [
            ("skill_semantic_hash", &s.skill_semantic_hash),
            ("payload_hash", &s.payload_hash),
            ("write_intent_hash", &s.write_intent_hash),
        ] {
            hash_text(value, &format!("$.identity.{key}"))?;
        }
        if let Some(key) = &s.idempotency_key {
            required(key, "$.identity.idempotency_key")?;
            key.parse::<IdempotencyKey>()
                .map_err(|_| error(ReplayErrorKind::Identity, "$.identity.idempotency_key"))?;
        }
        Ok(Self(s))
    }
    pub fn metadata(&self) -> &WriteReplayIdentitySpec {
        &self.0
    }
    pub fn to_data(&self) -> ValueData {
        let s = &self.0;
        obj([
            ("tenant_id", s.tenant_id.as_str().into()),
            ("execution_id", s.execution_id.as_str().into()),
            (
                "business_operation_id",
                s.business_operation_id.as_str().into(),
            ),
            ("skill_semantic_hash", s.skill_semantic_hash.as_str().into()),
            ("node_id", s.node_id.as_str().into()),
            ("approval_request_id", s.approval_request_id.as_str().into()),
            ("payload_hash", s.payload_hash.as_str().into()),
            ("write_intent_hash", s.write_intent_hash.as_str().into()),
            (
                "idempotency_key",
                s.idempotency_key
                    .as_deref()
                    .map_or(ValueData::Null, Into::into),
            ),
        ])
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq, Ord, PartialOrd)]
pub enum WriteReplayEvidenceKind {
    Approval,
    WriteRequest,
    CommitOutcome,
    VerificationOutcome,
}
impl WriteReplayEvidenceKind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Approval => "APPROVAL",
            Self::WriteRequest => "WRITE_REQUEST",
            Self::CommitOutcome => "COMMIT_OUTCOME",
            Self::VerificationOutcome => "VERIFICATION_OUTCOME",
        }
    }
}
#[derive(Clone, Eq, PartialEq)]
pub struct WriteReplaySnapshotRecord {
    sequence: Integer,
    kind: WriteReplayEvidenceKind,
    identity: WriteReplayIdentity,
    reference: SnapshotRef,
    hash: String,
}
impl WriteReplaySnapshotRecord {
    pub fn create(
        sequence: Integer,
        kind: WriteReplayEvidenceKind,
        identity: WriteReplayIdentity,
        reference: SnapshotRef,
        limits: ReplayLimits,
    ) -> ReplayResult<Self> {
        if !positive(&sequence) {
            return Err(error(ReplayErrorKind::Identity, "$.record.sequence"));
        }
        binding(
            reference.tenant_id == identity.0.tenant_id,
            "$.record.snapshot_ref.tenant_id",
        )?;
        if !protected(reference.classification) {
            return Err(error(
                ReplayErrorKind::Protection,
                "$.record.snapshot_ref.classification",
            ));
        }
        hash_text(&reference.value_hash, "$.record.snapshot_ref.value_hash")?;
        let material = ValueData::Object(Self::material(&sequence, kind, &identity, &reference));
        let hash = digest(b"NSL-WRITE-REPLAY-RECORD-V1\0", &material, limits)?;
        Ok(Self {
            sequence,
            kind,
            identity,
            reference,
            hash,
        })
    }
    pub fn from_parts(
        sequence: Integer,
        kind: WriteReplayEvidenceKind,
        identity: WriteReplayIdentity,
        reference: SnapshotRef,
        record_hash: &str,
        limits: ReplayLimits,
    ) -> ReplayResult<Self> {
        let value = Self::create(sequence, kind, identity, reference, limits)?;
        binding(value.hash == record_hash, "$.record.record_hash")?;
        Ok(value)
    }
    fn material(
        sequence: &Integer,
        kind: WriteReplayEvidenceKind,
        identity: &WriteReplayIdentity,
        reference: &SnapshotRef,
    ) -> BTreeMap<String, ValueData> {
        [
            ("sequence", ValueData::Number(sequence.clone())),
            ("kind", kind.as_str().into()),
            ("identity", identity.to_data()),
            ("snapshot_ref", reference.to_data()),
        ]
        .into_iter()
        .map(|(k, v)| (k.into(), v))
        .collect()
    }
    pub fn to_data(&self) -> ValueData {
        let mut fields = Self::material(&self.sequence, self.kind, &self.identity, &self.reference);
        fields.insert("record_hash".into(), self.hash.as_str().into());
        ValueData::Object(fields)
    }
    pub fn kind(&self) -> WriteReplayEvidenceKind {
        self.kind
    }
    pub fn sequence(&self) -> &Integer {
        &self.sequence
    }
    pub fn identity(&self) -> &WriteReplayIdentity {
        &self.identity
    }
    pub fn snapshot_ref(&self) -> &SnapshotRef {
        &self.reference
    }
    pub fn record_hash(&self) -> &str {
        &self.hash
    }
}
#[derive(Clone, Eq, PartialEq)]
pub struct ProtectedWriteReplayBundle {
    identity: WriteReplayIdentity,
    records: Vec<WriteReplaySnapshotRecord>,
    hash: String,
}
impl ProtectedWriteReplayBundle {
    pub fn create(
        identity: WriteReplayIdentity,
        records: Vec<WriteReplaySnapshotRecord>,
        limits: ReplayLimits,
    ) -> ReplayResult<Self> {
        if records.is_empty() || records.len() > MAX_WRITE_REPLAY_RECORDS {
            return Err(error(ReplayErrorKind::Limit, "$.records"));
        }
        for (i, record) in records.iter().enumerate() {
            binding(
                record.sequence.as_str() == (i + 1).to_string(),
                &format!("$.records[{i}].sequence"),
            )?;
            binding(
                record.identity == identity,
                &format!("$.records[{i}].identity"),
            )?;
        }
        let kinds: Vec<_> = records.iter().map(|r| r.kind).collect();
        use WriteReplayEvidenceKind::*;
        if !matches!(
            kinds.as_slice(),
            [Approval]
                | [Approval, WriteRequest, CommitOutcome]
                | [Approval, WriteRequest, CommitOutcome, VerificationOutcome]
        ) {
            return Err(error(ReplayErrorKind::Binding, "$.records.kinds"));
        }
        let hash = digest(
            b"NSL-WRITE-REPLAY-BUNDLE-V1\0",
            &ValueData::Object(Self::material(&identity, &records)),
            limits,
        )?;
        Ok(Self {
            identity,
            records,
            hash,
        })
    }
    pub fn from_parts(
        schema: &str,
        identity: WriteReplayIdentity,
        records: Vec<WriteReplaySnapshotRecord>,
        manifest_hash: &str,
        limits: ReplayLimits,
    ) -> ReplayResult<Self> {
        binding(schema == WRITE_REPLAY_SCHEMA_VERSION, "$.schema_version")?;
        let value = Self::create(identity, records, limits)?;
        binding(value.hash == manifest_hash, "$.manifest_hash")?;
        Ok(value)
    }
    fn material(
        identity: &WriteReplayIdentity,
        records: &[WriteReplaySnapshotRecord],
    ) -> BTreeMap<String, ValueData> {
        [
            ("schema_version", WRITE_REPLAY_SCHEMA_VERSION.into()),
            ("source_identity", identity.to_data()),
            (
                "records",
                ValueData::Array(
                    records
                        .iter()
                        .map(WriteReplaySnapshotRecord::to_data)
                        .collect(),
                ),
            ),
        ]
        .into_iter()
        .map(|(k, v)| (k.into(), v))
        .collect()
    }
    pub fn to_data(&self) -> ValueData {
        let mut fields = Self::material(&self.identity, &self.records);
        fields.insert("manifest_hash".into(), self.hash.as_str().into());
        ValueData::Object(fields)
    }
    pub fn source_identity(&self) -> &WriteReplayIdentity {
        &self.identity
    }
    pub fn records(&self) -> &[WriteReplaySnapshotRecord] {
        &self.records
    }
    pub fn manifest_hash(&self) -> &str {
        &self.hash
    }
}
macro_rules! safe_debug {($($ty:ty),*)=>{$(impl std::fmt::Debug for $ty {fn fmt(&self,f:&mut std::fmt::Formatter<'_>)->std::fmt::Result {f.write_str(concat!(stringify!($ty)," { .. }"))}})*};}
safe_debug!(
    WriteReplayIdentitySpec,
    WriteReplayIdentity,
    WriteReplaySnapshotRecord,
    ProtectedWriteReplayBundle
);
