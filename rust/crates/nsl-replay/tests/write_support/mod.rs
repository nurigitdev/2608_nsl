#![allow(dead_code)]
use crate::support::*;
use nsl_audit::*;
use nsl_core::*;
use nsl_replay::*;
use nsl_runtime::*;
use nsl_write::*;
use std::{
    collections::BTreeMap,
    sync::{
        Mutex,
        atomic::{AtomicUsize, Ordering},
    },
};
pub fn get(v: &ValueData, key: &str) -> String {
    text(at(v, key)).into()
}
pub fn opt(v: &ValueData, key: &str) -> Option<String> {
    match at(v, key) {
        ValueData::Null => None,
        v => Some(text(v).into()),
    }
}
pub fn time(v: &ValueData) -> UtcInstant {
    match v {
        ValueData::String(s) => s.parse().unwrap(),
        _ => text(at(v, "value")).parse().unwrap(),
    }
}
pub fn optional_time(v: &ValueData, key: &str) -> Option<UtcInstant> {
    match at(v, key) {
        ValueData::Null => None,
        v => Some(time(v)),
    }
}
pub fn identity(v: &ValueData) -> WriteReplayIdentity {
    WriteReplayIdentity::new(WriteReplayIdentitySpec {
        tenant_id: get(v, "tenant_id"),
        execution_id: get(v, "execution_id"),
        business_operation_id: get(v, "business_operation_id"),
        skill_semantic_hash: get(v, "skill_semantic_hash"),
        node_id: get(v, "node_id"),
        approval_request_id: get(v, "approval_request_id"),
        payload_hash: get(v, "payload_hash"),
        write_intent_hash: get(v, "write_intent_hash"),
        idempotency_key: opt(v, "idempotency_key"),
    })
    .unwrap()
}
pub fn approval(v: &ValueData) -> ApprovalEvidence {
    ApprovalEvidence::new(ApprovalEvidenceSpec {
        bindings: ApprovalBindingsSpec {
            tenant_id: get(v, "tenant_id"),
            execution_id: get(v, "execution_id"),
            business_operation_id: get(v, "business_operation_id"),
            approval_id: get(v, "approval_id"),
            approval_request_id: get(v, "approval_request_id"),
            skill_semantic_hash: get(v, "skill_semantic_hash"),
            payload_hash: get(v, "payload_hash"),
            write_intent_hash: get(v, "write_intent_hash"),
        },
        decision: get(v, "decision").parse().unwrap(),
        approver_id: get(v, "approver_id"),
        decided_at: time(at(v, "decided_at")),
        expires_at: optional_time(v, "expires_at"),
        evidence_integrity: get(v, "evidence_integrity"),
    })
    .unwrap()
}
pub fn attempt(v: &ValueData) -> WriteAttemptRecord {
    WriteAttemptRecord::new(WriteAttemptRecordSpec {
        tenant_id: get(v, "tenant_id"),
        execution_id: get(v, "execution_id"),
        business_operation_id: get(v, "business_operation_id"),
        invocation_id: get(v, "invocation_id"),
        node_id: get(v, "node_id"),
        tool_id: get(v, "tool_id"),
        contract_hash: get(v, "contract_hash"),
        approval_request_id: get(v, "approval_request_id"),
        idempotency_key: get(v, "idempotency_key"),
        payload_hash: get(v, "payload_hash"),
        write_intent_hash: get(v, "write_intent_hash"),
        precondition_evidence_id: get(v, "precondition_evidence_id"),
        requested_at: time(at(v, "requested_at")),
    })
    .unwrap()
}
pub fn outcome_identity(v: &ValueData) -> WriteOutcomeIdentity {
    WriteOutcomeIdentity::new(WriteOutcomeIdentitySpec {
        tenant_id: get(v, "tenant_id"),
        business_operation_id: get(v, "business_operation_id"),
        invocation_id: get(v, "invocation_id"),
        node_id: get(v, "node_id"),
        tool_id: get(v, "tool_id"),
        idempotency_key: get(v, "idempotency_key"),
        payload_hash: get(v, "payload_hash"),
        approval_request_id: get(v, "approval_request_id"),
        write_intent_hash: get(v, "write_intent_hash"),
    })
    .unwrap()
}
pub fn strings(v: &ValueData) -> Vec<String> {
    let ValueData::Array(a) = v else {
        panic!("array")
    };
    a.iter().map(|v| text(v).into()).collect()
}
pub fn outcome(v: &ValueData) -> WriteOutcomeRecord {
    WriteOutcomeRecord::new(WriteOutcomeRecordSpec {
        requested_record_hash: get(v, "requested_record_hash"),
        identity: outcome_identity(at(v, "identity")),
        commit_state: get(v, "commit_state").parse().unwrap(),
        reason_code: opt(v, "reason_code"),
        provider_transaction_id: opt(v, "provider_transaction_id"),
        business_reference: opt(v, "business_reference"),
        evidence_refs: strings(at(v, "evidence_refs")),
        recorded_at: time(at(v, "recorded_at")),
    })
    .unwrap()
}
pub fn verification(v: &ValueData) -> VerificationResult {
    VerificationResult::new(VerificationResultSpec {
        identity: outcome_identity(at(v, "identity")),
        commit_state: get(v, "commit_state").parse().unwrap(),
        status: get(v, "status").parse().unwrap(),
        business_reference: get(v, "business_reference"),
        verification_tool_id: opt(v, "verification_tool_id"),
        reason_code: opt(v, "reason_code"),
        evidence_ref: opt(v, "evidence_ref"),
        observed_at: optional_time(v, "observed_at"),
    })
    .unwrap()
}
pub fn spec(v: &ValueData) -> WriteReplayEvidenceSpec {
    WriteReplayEvidenceSpec {
        identity: identity(at(v, "identity")),
        approval: approval(at(v, "approval")),
        write_request: if *at(v, "write_request") == ValueData::Null {
            None
        } else {
            Some(attempt(at(v, "write_request")))
        },
        commit_outcome: if *at(v, "commit_outcome") == ValueData::Null {
            None
        } else {
            Some(outcome(at(v, "commit_outcome")))
        },
        verification_outcome: if *at(v, "verification_outcome") == ValueData::Null {
            None
        } else {
            Some(verification(at(v, "verification_outcome")))
        },
    }
}
pub fn limits_write() -> WriteSnapshotLimits {
    WriteSnapshotLimits {
        canonical: WriteLimits {
            canonical: limits().json,
            max_decimal_bytes: 100_000,
        },
        metadata: SnapshotMetadataLimits {
            max_depth: 64,
            max_nodes: 10_000,
            max_text_bytes: 100_000,
        },
    }
}
pub fn call(v: &ValueData) -> WriteCallRequest {
    let p = at(v, "business_preconditions");
    let pre = BusinessPreconditionEvidence::new(BusinessPreconditionEvidenceSpec {
        evidence_id: get(p, "evidence_id"),
        tenant_id: get(p, "tenant_id"),
        business_operation_id: get(p, "business_operation_id"),
        write_node_id: get(p, "write_node_id"),
        tool_id: get(p, "tool_id"),
        contract_hash: get(p, "contract_hash"),
        payload_hash: get(p, "payload_hash"),
        write_intent_hash: get(p, "write_intent_hash"),
        mechanism: BusinessPreconditionMechanism::Etag,
        evidence_ref: get(p, "evidence_ref"),
        observed_at: time(at(p, "observed_at")),
        expires_at: time(at(p, "expires_at")),
        provider_atomic_enforcement: boolean(at(p, "provider_atomic_enforcement")),
    })
    .unwrap();
    let ValueData::Object(args) = at(v, "arguments") else {
        panic!("arguments")
    };
    let args = args
        .iter()
        .map(|(k, v)| {
            (
                k.clone(),
                ValueEnvelope::new(
                    value(at(v, "value")),
                    TypeRef::from_data(at(v, "type")).unwrap(),
                    get(v, "presence").parse().unwrap(),
                    get(v, "completeness").parse().unwrap(),
                    get(v, "classification").parse().unwrap(),
                    strings(at(v, "provenance_refs")),
                ),
            )
        })
        .collect();
    WriteCallRequest::new(
        &WriteCallRequestSpec {
            tenant_id: get(v, "tenant_id"),
            execution_id: get(v, "execution_id"),
            business_operation_id: get(v, "business_operation_id"),
            invocation_id: get(v, "invocation_id"),
            node_id: get(v, "node_id"),
            tool_ref: get(v, "tool_ref"),
            tool_id: get(v, "tool_id"),
            contract_hash: get(v, "contract_hash"),
            arguments: args,
            idempotency_key: get(v, "idempotency_key"),
            payload_hash: get(v, "payload_hash"),
            approval_id: get(v, "approval_id"),
            approval_request_id: get(v, "approval_request_id"),
            write_intent_hash: get(v, "write_intent_hash"),
            business_preconditions: pre,
            trace_refs: strings(at(v, "trace_refs")),
        },
        limits_write(),
    )
    .unwrap()
}
pub fn values(s: &WriteReplayEvidenceSpec) -> Vec<WriteReplayValue> {
    let mut v = vec![WriteReplayValue::Approval(s.approval.clone())];
    v.extend(s.write_request.clone().map(WriteReplayValue::WriteRequest));
    v.extend(
        s.commit_outcome
            .clone()
            .map(WriteReplayValue::CommitOutcome),
    );
    v.extend(
        s.verification_outcome
            .clone()
            .map(WriteReplayValue::VerificationOutcome),
    );
    v
}
// Test-only Vault equivalent to the Python fixture; no real encryption claim.
struct Stored {
    reference: SnapshotRef,
    token: usize,
}
struct State {
    rows: BTreeMap<String, Stored>,
    vault: Vec<WriteReplayValue>,
}
pub struct TestProtectedStore {
    state: Mutex<State>,
    pub clock: SnapshotTime,
    pub put_count: AtomicUsize,
    pub get_count: AtomicUsize,
    pub fail_put: Option<usize>,
    pub corrupt_ref: bool,
    pub expired: bool,
}
impl TestProtectedStore {
    pub fn new(microseconds: usize) -> Self {
        Self {
            state: Mutex::new(State {
                rows: BTreeMap::new(),
                vault: vec![],
            }),
            clock: format!(
                "2026-10-20T09:00:00{}+00:00",
                if microseconds == 0 {
                    String::new()
                } else {
                    format!(".{microseconds:06}")
                }
            )
            .parse()
            .unwrap(),
            put_count: AtomicUsize::new(0),
            get_count: AtomicUsize::new(0),
            fail_put: None,
            corrupt_ref: false,
            expired: false,
        }
    }
    pub fn puts(&self) -> usize {
        self.put_count.load(Ordering::SeqCst)
    }
    pub fn gets(&self) -> usize {
        self.get_count.load(Ordering::SeqCst)
    }
    pub fn count(&self) -> usize {
        self.state.lock().unwrap().rows.len()
    }
    pub fn remove(&self, id: &str) {
        self.state.lock().unwrap().rows.remove(id);
    }
    pub fn replace_value(&self, id: &str, value: WriteReplayValue) {
        let mut s = self.state.lock().unwrap();
        let token = s.rows[id].token;
        s.vault[token] = value;
    }
}
impl ProtectedWriteReplayStore for TestProtectedStore {
    fn put_protected(
        &self,
        tenant: &str,
        v: &WriteReplayValue,
        class: DataClassification,
        days: &Integer,
    ) -> SnapshotResult<SnapshotRef> {
        let count = self.put_count.fetch_add(1, Ordering::SeqCst);
        if self.fail_put == Some(count) {
            return Err(SnapshotError::new(SnapshotErrorKind::State, "$.test-store"));
        }
        let mut s = self.state.lock().unwrap();
        let reference = SnapshotRef {
            snapshot_id: format!("protected-snapshot-{:06}", s.rows.len() + 1),
            tenant_id: tenant.into(),
            classification: class,
            value_hash: v
                .snapshot_hash(limits())
                .map_err(|_| SnapshotError::new(SnapshotErrorKind::Hash, "$.value"))?,
            expires_at: Some(self.clock.checked_add_days(days)?.to_string()),
        };
        let token = s.vault.len();
        s.vault.push(v.clone());
        s.rows.insert(
            reference.snapshot_id.clone(),
            Stored {
                reference: reference.clone(),
                token,
            },
        );
        let mut returned = reference;
        if self.corrupt_ref {
            returned.value_hash = format!("sha256:{}", "0".repeat(64));
        }
        Ok(returned)
    }
    fn get_protected(
        &self,
        r: &SnapshotRef,
        p: &ExecutionPrincipal,
    ) -> SnapshotResult<WriteReplayValue> {
        self.get_count.fetch_add(1, Ordering::SeqCst);
        let tenant = p.authorize_snapshot(SnapshotOperation::Read)?;
        let s = self.state.lock().unwrap();
        let row = s
            .rows
            .get(&r.snapshot_id)
            .ok_or_else(|| SnapshotError::new(SnapshotErrorKind::NotFound, "$.reference"))?;
        if r.tenant_id != tenant || row.reference.tenant_id != tenant {
            return Err(SnapshotError::new(
                SnapshotErrorKind::CrossTenant,
                "$.reference.tenant_id",
            ));
        }
        if &row.reference != r {
            return Err(SnapshotError::new(
                SnapshotErrorKind::Reference,
                "$.reference",
            ));
        }
        if self.expired {
            return Err(SnapshotError::new(
                SnapshotErrorKind::Expired,
                "$.reference",
            ));
        }
        Ok(s.vault[row.token].clone())
    }
}
pub fn raw_bundle(
    store: &TestProtectedStore,
    spec: &WriteReplayEvidenceSpec,
) -> ProtectedWriteReplayBundle {
    let records = values(spec)
        .iter()
        .enumerate()
        .map(|(i, v)| {
            let r = store
                .put_protected(
                    &spec.identity.metadata().tenant_id,
                    v,
                    DataClassification::Confidential,
                    &30.into(),
                )
                .unwrap();
            WriteReplaySnapshotRecord::create(
                ((i + 1) as i64).into(),
                v.kind(),
                spec.identity.clone(),
                r,
                limits(),
            )
            .unwrap()
        })
        .collect();
    ProtectedWriteReplayBundle::create(spec.identity.clone(), records, limits()).unwrap()
}
pub fn seed() -> ValueData {
    include_str!("../fixtures/write-replay-oracle.jsonl")
        .lines()
        .map(|l| json(l.as_bytes()))
        .find(|r| {
            get(r, "kind") == "lifecycle"
                && get(at(at(r, "spec"), "approval"), "decision") == "APPROVED"
                && *at(at(r, "spec"), "verification_outcome") != ValueData::Null
                && get(at(at(r, "spec"), "verification_outcome"), "status") == "VERIFIED"
        })
        .unwrap()
}
pub struct LiveTripwire(pub AtomicUsize);
impl Default for LiveTripwire {
    fn default() -> Self {
        Self(AtomicUsize::new(0))
    }
}
impl WriteExecutionPort for LiveTripwire {
    fn execute<'a>(
        &'a self,
        _: &'a WriteCallRequest,
        _: WriteCancellationSignal,
    ) -> WriteExecutionFuture<'a> {
        self.0.fetch_add(1, Ordering::SeqCst);
        Box::pin(async { panic!("live WRITE must never be invoked") })
    }
}
pub fn decision(d: &ReplayWriteDecision) -> ValueData {
    obj([
        (
            "outcome",
            WriteReplayValue::CommitOutcome(d.outcome().clone()).snapshot_data(),
        ),
        ("source", txt(d.source().as_str())),
        (
            "automatic_retry_allowed",
            ValueData::Bool(d.automatic_retry_allowed()),
        ),
        (
            "side_effect_performed",
            ValueData::Bool(d.side_effect_performed()),
        ),
        (
            "reconciliation_required",
            ValueData::Bool(d.reconciliation_required()),
        ),
    ])
}

pub fn row(line: &str) -> ValueData {
    parse_json_with_limits(
        line.as_bytes(),
        JsonLimits {
            max_bytes: 2_000_000,
            max_depth: 64,
            max_nodes: 100_000,
        },
    )
    .unwrap()
}
