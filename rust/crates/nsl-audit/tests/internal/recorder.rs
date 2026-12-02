use super::*;
#[test]
fn sequence_digit_carry_and_poisoned_storage_are_safe_and_preserve_state() {
    let l = JsonLimits {
        max_bytes: 20_000,
        max_depth: 32,
        max_nodes: 1000,
    };
    let sink = InMemoryAuditSink::default();
    let mut r = AuditRecorder::new(
        &sink,
        AuditPolicy::default(),
        AuditCorrelation::default(),
        l,
    )
    .unwrap();
    r.sequence = "9".repeat(4300).parse().unwrap();
    let prior = r.sequence.clone();
    assert_eq!(
        r.emit(
            "TEST",
            &AuditInput::Object(vec![]),
            DataClassification::Internal,
            None,
            None
        )
        .unwrap_err()
        .kind,
        AuditErrorKind::IntegerRequired
    );
    assert_eq!(r.sequence, prior);
    assert_eq!(r.previous_event_hash(), None);
    assert!(sink.events().unwrap().is_empty());
    r.sequence = 9.into();
    r.emit(
        "TEST",
        &AuditInput::Object(vec![]),
        DataClassification::Internal,
        None,
        None,
    )
    .unwrap();
    assert_eq!(r.sequence().as_str(), "10");
    let _ = std::panic::catch_unwind(|| {
        let _guard = sink.events.lock().unwrap();
        panic!("synthetic lock poison");
    });
    assert_eq!(sink.events().unwrap_err(), AuditSinkError);
    let hash = r.previous_event_hash().map(str::to_owned);
    assert_eq!(
        r.emit(
            "NEXT",
            &AuditInput::Object(vec![]),
            DataClassification::Internal,
            None,
            None
        )
        .unwrap_err()
        .kind,
        AuditErrorKind::Sink
    );
    assert_eq!(r.sequence().as_str(), "10");
    assert_eq!(r.previous_event_hash(), hash.as_deref());
}
