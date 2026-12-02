use crate::{data::*, *};
use nsl_core::redact_text;
use std::sync::Mutex;

/// Audit policy projection; independent of Runtime to keep dependency direction.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct AuditPolicy {
    max_trace_classification: DataClassification,
    retention_days: Integer,
}

#[cfg(test)]
#[path = "../tests/internal/recorder.rs"]
mod internal;
impl AuditPolicy {
    pub fn new(
        max_trace_classification: DataClassification,
        retention_days: Integer,
    ) -> Result<Self> {
        if !positive(&retention_days) {
            return Err(error(AuditErrorKind::Retention, "$.retention_days"));
        }
        Ok(Self {
            max_trace_classification,
            retention_days,
        })
    }
}
impl Default for AuditPolicy {
    fn default() -> Self {
        Self {
            max_trace_classification: DataClassification::Internal,
            retention_days: 90.into(),
        }
    }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct AuditSinkError;
impl fmt::Display for AuditSinkError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("audit sink failed")
    }
}
impl std::error::Error for AuditSinkError {}
pub trait AuditSink: Send + Sync {
    fn append(&self, event: &AuditEvent) -> std::result::Result<(), AuditSinkError>;
}
/// Development/test storage only; this makes no durability or retention claim.
#[derive(Default)]
pub struct InMemoryAuditSink {
    events: Mutex<Vec<AuditEvent>>,
}
impl InMemoryAuditSink {
    pub fn events(&self) -> std::result::Result<Vec<AuditEvent>, AuditSinkError> {
        self.events
            .lock()
            .map(|a| a.clone())
            .map_err(|_| AuditSinkError)
    }
}
impl AuditSink for InMemoryAuditSink {
    fn append(&self, event: &AuditEvent) -> std::result::Result<(), AuditSinkError> {
        self.events
            .lock()
            .map_err(|_| AuditSinkError)?
            .push(event.clone());
        Ok(())
    }
}
/// Reference metadata only. No snapshot storage/admission authority (R11-S02).
#[derive(Clone)]
pub struct AuditSnapshotEvidence {
    pub snapshot_id: String,
    pub value_hash: String,
    pub classification: DataClassification,
}
pub struct AuditRecorder<'a> {
    sink: &'a dyn AuditSink,
    policy: AuditPolicy,
    correlation: AuditCorrelation,
    limits: JsonLimits,
    sequence: Integer,
    previous_event_hash: Option<String>,
}
impl<'a> AuditRecorder<'a> {
    pub fn new(
        sink: &'a dyn AuditSink,
        policy: AuditPolicy,
        mut correlation: AuditCorrelation,
        limits: JsonLimits,
    ) -> Result<Self> {
        // Oracle redacts these principal projections; it does not authenticate
        // them. Other identity fields are rejected instead of silently renamed.
        for s in [
            &mut correlation.principal.tenant_id,
            &mut correlation.principal.subject_id,
            &mut correlation.principal.auth_context_ref,
        ]
        .into_iter()
        .flatten()
        {
            *s = redact_text(s);
        }
        correlation.validate()?;
        Ok(Self {
            sink,
            policy,
            correlation,
            limits,
            sequence: 0.into(),
            previous_event_hash: None,
        })
    }
    pub fn sequence(&self) -> &Integer {
        &self.sequence
    }
    pub fn previous_event_hash(&self) -> Option<&str> {
        self.previous_event_hash.as_deref()
    }
    pub fn emit(
        &mut self,
        event_type: &str,
        payload: &AuditInput,
        classification: DataClassification,
        snapshot: Option<&AuditSnapshotEvidence>,
        redacted_metadata: Option<&AuditInput>,
    ) -> Result<()> {
        check_metadata(event_type, "$.event_type")?;
        self.correlation.validate()?;
        // Validate even omitted/high-classification branches before any hash,
        // sink call or state change. No float substitution or rounding occurs.
        payload.validate(self.limits, "$.payload")?;
        if !matches!(payload, AuditInput::Object(_)) {
            return Err(error(AuditErrorKind::Schema, "$.payload"));
        }
        if let Some(m) = redacted_metadata {
            m.validate(self.limits, "$.redacted_metadata")?;
        }
        if let Some(s) = snapshot {
            check_metadata(&s.snapshot_id, "$.snapshot_ref")?;
            check_metadata(&s.value_hash, "$.snapshot_hash")?;
        }
        let safe = if self.policy.max_trace_classification.allows(classification) {
            payload.data(true)
        } else {
            let mut safe = match redacted_metadata {
                Some(AuditInput::Object(_)) => redacted_metadata.unwrap().data(true),
                Some(_) => return Err(error(AuditErrorKind::Schema, "$.redacted_metadata")),
                None => object(Vec::<(String, ValueData)>::new()),
            };
            let ValueData::Object(ref mut fields) = safe else {
                unreachable!()
            };
            fields.insert("redacted".into(), ValueData::Bool(true));
            fields.insert(
                "value_hash".into(),
                ValueData::String(value_hash(&payload.data(false), self.limits)?),
            );
            safe
        };
        let ValueData::Object(mut safe) = safe else {
            unreachable!()
        };
        if let Some(s) = snapshot {
            safe.insert("snapshot_ref".into(), s.snapshot_id.as_str().into());
            safe.insert("snapshot_hash".into(), s.value_hash.as_str().into());
            safe.insert(
                "snapshot_classification".into(),
                s.classification.as_str().into(),
            );
        }
        let next = increment(&self.sequence);
        let event = AuditEvent::create(
            AuditEventFields {
                correlation: self.correlation.clone(),
                sequence: next.clone(),
                event_type: event_type.into(),
                classification,
                payload: ValueData::Object(safe),
                previous_event_hash: self.previous_event_hash.clone(),
                retention_days: self.policy.retention_days.clone(),
            },
            self.limits,
        )?;
        self.sink
            .append(&event)
            .map_err(|_| error(AuditErrorKind::Sink, "$.sink"))?;
        self.sequence = next;
        self.previous_event_hash = Some(event.event_hash().into());
        Ok(())
    }
}
