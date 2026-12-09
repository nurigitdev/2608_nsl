// Compiled in the event module only; no public forgery/test-construction API.
use super::*;
#[test]
fn independent_verification_detects_internal_tamper_and_invalid_model_payload() {
    let l = JsonLimits {
        max_bytes: 20_000,
        max_depth: 32,
        max_nodes: 1000,
    };
    let fields = AuditEventFields {
        correlation: AuditCorrelation::default(),
        sequence: 1.into(),
        event_type: "TEST".into(),
        retention_days: 90.into(),
        classification: DataClassification::Internal,
        payload: ValueData::Object(Default::default()),
        previous_event_hash: None,
    };
    let event = AuditEvent::create(fields, l).unwrap();
    let mut bad = event.clone();
    bad.event_hash = "wrong".into();
    assert_eq!(
        bad.verify(l).unwrap_err().kind,
        AuditErrorKind::HashMismatch
    );
    let mut bad = event.clone();
    bad.fields.retention_days = 0.into();
    assert_eq!(bad.verify(l).unwrap_err().kind, AuditErrorKind::Retention);
    let mut fields = event.fields.clone();
    fields.payload = ValueData::Null;
    assert_eq!(
        AuditEvent::create(fields, l).unwrap_err().kind,
        AuditErrorKind::Schema
    );
}

#[cfg(test)]
mod r13_s04_tests {
    use super::*;
    #[test]
    fn independent_verification_also_accepts_the_original_untampered_event() {
        let limits = JsonLimits {
            max_bytes: 20_000,
            max_depth: 32,
            max_nodes: 1000,
        };
        let event = AuditEvent::create(
            AuditEventFields {
                correlation: AuditCorrelation::default(),
                sequence: 1.into(),
                event_type: "TEST".into(),
                retention_days: 90.into(),
                classification: DataClassification::Internal,
                payload: ValueData::Object(Default::default()),
                previous_event_hash: None,
            },
            limits,
        )
        .unwrap();
        assert!(event.verify(limits).is_ok());
    }
}
