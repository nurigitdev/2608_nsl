#[path = "wire_support/mod.rs"]
mod wire;
use nsl_integration::*;
use std::{
    future::Future,
    pin::pin,
    sync::Arc,
    task::{Context, Poll, Waker},
};
fn run<T>(f: impl Future<Output = T>) -> T {
    let mut cx = Context::from_waker(Waker::noop());
    let mut f = pin!(f);
    match f.as_mut().poll(&mut cx) {
        Poll::Ready(v) => v,
        Poll::Pending => panic!("memory sink yielded"),
    }
}
fn ctx(tenant: &str, id: &str, skill: &str, version: &str) -> ProgressContext {
    ProgressContext::new(tenant.into(), id.into(), skill.into(), version.into()).unwrap()
}
fn event(seq: i64, state: ProgressState) -> ProgressEvent {
    ProgressEvent::new(
        ProgressEventSpec {
            execution_id: "exec-a".into(),
            sequence: seq.into(),
            state,
            skill_id: "SKILL".into(),
            skill_version: "1.0.0".into(),
            runtime_status: None,
            error_code: None,
        },
        wire::limits(),
    )
    .unwrap()
}
fn sink() -> InMemoryProgressSink {
    InMemoryProgressSink::new(ProgressSinkLimits {
        max_events: 20,
        max_streams: 4,
        max_bytes: 50_000,
    })
}
#[test]
fn sequence_terminal_and_original_non_fsm_rules_are_preserved() {
    let c = ctx("tenant-a", "exec-a", "SKILL", "1.0.0");
    let s = sink();
    for seq in [2, 999999, 1000000] {
        assert_eq!(
            run(s.publish(&c, &event(seq, ProgressState::Running))),
            Err(ProgressSinkError::Sequence)
        );
    }
    run(s.publish(&c, &event(1, ProgressState::Running))).unwrap();
    for seq in [1, 3, 1000000] {
        assert_eq!(
            run(s.publish(&c, &event(seq, ProgressState::Started))),
            Err(ProgressSinkError::Sequence)
        );
    }
    run(s.publish(&c, &event(2, ProgressState::Started))).unwrap();
    run(s.publish(&c, &event(3, ProgressState::Failed))).unwrap();
    assert_eq!(
        run(s.publish(&c, &event(4, ProgressState::Completed))),
        Err(ProgressSinkError::Terminal)
    );
    assert_eq!(s.events("tenant-a").unwrap().len(), 3);
    for state in [
        ProgressState::Started,
        ProgressState::SkillResolved,
        ProgressState::Running,
        ProgressState::Completed,
        ProgressState::Failed,
    ] {
        let s = sink();
        run(s.publish(&c, &event(1, state))).unwrap();
    }
}
#[test]
fn context_and_tail_identity_are_checked_before_any_mutation() {
    let c = ctx("tenant-a", "exec-a", "SKILL", "1.0.0");
    assert_eq!(c.tenant_id(), "tenant-a");
    let s = sink();
    run(s.publish(&c, &event(1, ProgressState::Started))).unwrap();
    let before = s.retained_bytes().unwrap();
    for (field, error) in [
        ("execution_id", ProgressSinkError::ExecutionIdentity),
        ("skill_id", ProgressSinkError::SkillIdentity),
        ("skill_version", ProgressSinkError::VersionIdentity),
    ] {
        let mut spec = event(2, ProgressState::Running).spec().clone();
        match field {
            "execution_id" => spec.execution_id = "other".into(),
            "skill_id" => spec.skill_id = "OTHER".into(),
            _ => spec.skill_version = "9.0.0".into(),
        }
        let bad = ProgressEvent::new(spec, wire::limits()).unwrap();
        for target in [&s, &sink()] {
            assert_eq!(run(target.publish(&c, &bad)), Err(error));
        }
        assert_eq!(run(NullProgressSink.publish(&c, &bad)), Err(error));
        if field != "execution_id" {
            let foreign = ctx(
                "tenant-a",
                "exec-a",
                &bad.spec().skill_id,
                &bad.spec().skill_version,
            );
            assert_eq!(run(s.publish(&foreign, &bad)), Err(error));
        }
        assert_eq!(s.events("tenant-a").unwrap().len(), 1);
        assert_eq!(s.retained_bytes().unwrap(), before);
        assert_eq!(error.code(), None);
        assert!(error.to_string().contains(error.path()));
    }
    run(s.publish(&c, &event(2, ProgressState::Completed))).unwrap();
}
#[test]
fn tenants_partition_identical_execution_ids_and_failed_writes_preserve_capacity() {
    let s = sink();
    for tenant in ["tenant-a", "tenant-b"] {
        let c = ctx(tenant, "exec-a", "SKILL", "1.0.0");
        run(s.publish(&c, &event(1, ProgressState::Started))).unwrap();
    }
    let c = ctx("tenant-b", "exec-a", "SKILL", "1.0.0");
    run(s.publish(&c, &event(2, ProgressState::Completed))).unwrap();
    assert_eq!(s.events("tenant-a").unwrap().len(), 1);
    assert_eq!(s.events("tenant-b").unwrap().len(), 2);
    assert!(s.events("tenant-c").unwrap().is_empty());
    for cap in [0, 1, 2, 3] {
        let s = InMemoryProgressSink::new(ProgressSinkLimits {
            max_events: cap,
            max_streams: 10,
            max_bytes: 10_000,
        });
        for seq in 1..=4 {
            let r = run(s.publish(&c, &event(seq, ProgressState::Running)));
            assert_eq!(r.is_ok(), seq as usize <= cap);
        }
        assert_eq!(s.events("tenant-b").unwrap().len(), cap);
    }
    let e = event(1, ProgressState::Started);
    let bytes = e.to_bytes().len() + "tenant-b".len();
    for max_bytes in [0, bytes - 1, bytes, bytes + 1] {
        let s = InMemoryProgressSink::new(ProgressSinkLimits {
            max_events: 10,
            max_streams: 10,
            max_bytes,
        });
        assert_eq!(run(s.publish(&c, &e)).is_ok(), max_bytes >= bytes);
    }
    for cap in [0, 1, 2, 3] {
        let s = InMemoryProgressSink::new(ProgressSinkLimits {
            max_events: 10,
            max_streams: cap,
            max_bytes: 100_000,
        });
        for i in 0..4 {
            let tenant = format!("tenant-{i}");
            let c = ctx(&tenant, "exec-a", "SKILL", "1.0.0");
            assert_eq!(run(s.publish(&c, &e)).is_ok(), i < cap);
        }
    }
    run(NullProgressSink.publish(&c, &e)).unwrap();
}
#[test]
fn concurrent_duplicate_sequence_commits_once() {
    let s = Arc::new(sink());
    let c = ctx("tenant-a", "exec-a", "SKILL", "1.0.0");
    run(s.publish(&c, &event(1, ProgressState::Started))).unwrap();
    let threads = (0..8)
        .map(|_| {
            let s = s.clone();
            let c = c.clone();
            std::thread::spawn(move || run(s.publish(&c, &event(2, ProgressState::Running))))
        })
        .collect::<Vec<_>>();
    let successes = threads
        .into_iter()
        .filter(|t| t.thread().id() != std::thread::current().id())
        .map(|t| usize::from(t.join().unwrap().is_ok()))
        .sum::<usize>();
    assert_eq!(successes, 1);
    assert_eq!(s.events("tenant-a").unwrap().len(), 2);
}
#[test]
fn context_rejects_unsafe_fields_without_echoing_values() {
    for e in [
        ProgressSinkError::Sequence,
        ProgressSinkError::Terminal,
        ProgressSinkError::Capacity,
    ] {
        assert!(e.path().starts_with("$.progress."));
        assert_eq!(e.code(), None);
        assert_eq!(e.to_string(), format!("progress rejected at {}", e.path()));
    }
    for (tenant, id) in [
        ("", "exec-a"),
        ("Bearer SYNTHETIC_TEST_ONLY", "exec-a"),
        ("tenant-a", ""),
    ] {
        let e = ProgressContext::new(tenant.into(), id.into(), "SKILL".into(), "1.0.0".into())
            .err()
            .unwrap();
        assert!(!e.to_string().contains("SYNTHETIC"));
    }
    assert!(
        ProgressContext::new(
            "x".repeat(MAX_INTEGRATION_DOCUMENT_BYTES + 1),
            "exec-a".into(),
            "S".into(),
            "1".into()
        )
        .is_err()
    );
}
