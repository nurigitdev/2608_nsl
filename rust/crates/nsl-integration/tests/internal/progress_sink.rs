use super::*;
#[test]
fn interrupted_progress_commit_is_rejected_without_backend_details() {
    let s = InMemoryProgressSink::new(ProgressSinkLimits {
        max_events: 1,
        max_streams: 1,
        max_bytes: 1000,
    });
    let _ = std::panic::catch_unwind(|| {
        let _guard = s.state.lock().unwrap();
        panic!("synthetic interrupted commit");
    });
    assert_eq!(
        s.events("tenant-a").unwrap_err(),
        ProgressSinkError::Unavailable
    );
    assert_eq!(
        s.retained_bytes().unwrap_err(),
        ProgressSinkError::Unavailable
    );
    let c = ProgressContext::new(
        "tenant-a".into(),
        "exec-a".into(),
        "SKILL".into(),
        "1.0.0".into(),
    )
    .unwrap();
    let l = IntegrationLimits {
        json: nsl_core::JsonLimits {
            max_bytes: 1000,
            max_depth: 20,
            max_nodes: 100,
        },
        max_decimal_bytes: 1000,
    };
    let e = ProgressEvent::new(
        crate::ProgressEventSpec {
            execution_id: "exec-a".into(),
            sequence: 1.into(),
            state: ProgressState::Started,
            skill_id: "SKILL".into(),
            skill_version: "1.0.0".into(),
            runtime_status: None,
            error_code: None,
        },
        l,
    )
    .unwrap();
    let mut f = s.publish(&c, &e);
    let mut cx = std::task::Context::from_waker(std::task::Waker::noop());
    assert_eq!(
        f.as_mut().poll(&mut cx),
        std::task::Poll::Ready(Err(ProgressSinkError::Unavailable))
    );
    let error = ProgressSinkError::Unavailable;
    assert_eq!(error.code(), None);
    assert!(!error.to_string().contains("interrupted"));
}
