use super::*;
use std::sync::atomic::{AtomicUsize, Ordering};
fn limits() -> JsonLimits {
    JsonLimits {
        max_bytes: 20_000,
        max_depth: 32,
        max_nodes: 2000,
    }
}
fn value() -> SnapshotValue {
    SnapshotValue::Encoded(data::object([(
        "secret",
        ValueData::String("SYNTHETIC_PLAINTEXT".into()),
    )]))
}
struct Principal;
impl SnapshotPrincipal for Principal {
    fn authorize_snapshot(&self, _: SnapshotOperation) -> SnapshotResult<&str> {
        Ok("tenant-a")
    }
}
struct Clock {
    now: Mutex<SnapshotResult<SnapshotTime>>,
    calls: AtomicUsize,
    expiry_fail: std::sync::atomic::AtomicBool,
}
impl Clock {
    fn new() -> Self {
        Self {
            now: Mutex::new("2026-12-02T03:04:05.000006Z".parse()),
            calls: AtomicUsize::new(0),
            expiry_fail: false.into(),
        }
    }
    fn reset(&self) {
        *self.now.lock().unwrap() = "2026-12-02T03:04:05.000006Z".parse();
        self.expiry_fail.store(false, Ordering::SeqCst);
    }
}
impl SnapshotClock for Clock {
    fn now(&self) -> SnapshotResult<SnapshotTime> {
        self.calls.fetch_add(1, Ordering::SeqCst);
        self.now.lock().unwrap().clone()
    }
    fn expires_at(&self, now: &SnapshotTime, days: &Integer) -> SnapshotResult<SnapshotTime> {
        if self.expiry_fail.load(Ordering::SeqCst) {
            Err(SnapshotError::new(
                SnapshotErrorKind::Clock,
                "$.clock.expires_at",
            ))
        } else {
            now.checked_add_days(days)
        }
    }
}
#[test]
fn all_preparation_failures_preserve_existing_record_counter_and_normal_retry() {
    for mode in 0..6 {
        let clock = Arc::new(Clock::new());
        let store = DevelopmentInMemorySnapshotStore::new(clock.clone(), limits());
        let v = value();
        let prior = store
            .put(
                "tenant-a",
                &v,
                DataClassification::Confidential,
                &1.into(),
                None,
            )
            .unwrap();
        let mut bad = v.clone();
        let mut material = None;
        let mut days = 1.into();
        match mode {
            0 => {
                *clock.now.lock().unwrap() =
                    Err(SnapshotError::new(SnapshotErrorKind::Clock, "$.clock.now"))
            }
            1 => *clock.now.lock().unwrap() = "9999-12-31T23:59:59.999999Z".parse(),
            2 => days = "18446744073709551616".parse().unwrap(),
            3 => bad = SnapshotValue::Encoded(ValueData::Number("9".repeat(4301).parse().unwrap())),
            4 => {
                bad = SnapshotValue::Encoded(ValueData::Number("9".repeat(4301).parse().unwrap()));
                material = Some(SnapshotValue::Encoded(ValueData::Bool(true)));
            }
            _ => clock.expiry_fail.store(true, Ordering::SeqCst),
        }
        let err = store
            .put(
                "tenant-a",
                &bad,
                DataClassification::Restricted,
                &days,
                material.as_ref(),
            )
            .unwrap_err();
        assert_eq!(err.code(), None);
        if matches!(mode, 1 | 2) {
            assert_eq!(err.path, "$.retention_days");
            assert_eq!(err.kind, SnapshotErrorKind::ExpiryOverflow);
        }
        let state = store.state().unwrap();
        assert_eq!(state.counter.as_str(), "1");
        assert_eq!(state.items.len(), 1);
        assert_eq!(state.items[&prior.snapshot_id].value, v);
        assert_eq!(
            state.items[&prior.snapshot_id]._retention_days.as_str(),
            "1"
        );
        drop(state);
        clock.reset();
        assert_eq!(store.get(&prior, &Principal).unwrap(), v);
        let next = store
            .put("tenant-a", &v, DataClassification::Public, &1.into(), None)
            .unwrap();
        assert_eq!(next.snapshot_id, "snapshot-000002");
    }
}
#[test]
fn reference_and_plaintext_integrity_are_separate_and_copies_remain_detached() {
    let clock = Arc::new(Clock::new());
    let store = DevelopmentInMemorySnapshotStore::new(clock.clone(), limits());
    let mut v = value();
    let expected = v.clone();
    let material = SnapshotValue::Encoded(ValueData::Bool(true));
    let r = store
        .put(
            "tenant-a",
            &v,
            DataClassification::Restricted,
            &1.into(),
            Some(&material),
        )
        .unwrap();
    assert_eq!(r.value_hash, material.hash(limits()).unwrap());
    if let SnapshotValue::Encoded(ValueData::Object(ref mut o)) = v {
        o.clear();
    }
    assert_eq!(store.get(&r, &Principal).unwrap(), expected);
    let mut got = store.get(&r, &Principal).unwrap();
    if let SnapshotValue::Encoded(ValueData::Object(ref mut o)) = got {
        o.clear();
    }
    assert_eq!(store.get(&r, &Principal).unwrap(), expected);
    let evidence = r.audit_evidence();
    assert_eq!(evidence.snapshot_id, r.snapshot_id);
    assert_eq!(evidence.value_hash, r.value_hash);
    assert!(!format!("{expected:?} {r:?}").contains("SYNTHETIC_PLAINTEXT"));
    store
        .state()
        .unwrap()
        .items
        .get_mut(&r.snapshot_id)
        .unwrap()
        .value = SnapshotValue::Encoded(ValueData::Null);
    assert_eq!(
        store.get(&r, &Principal).unwrap_err().kind,
        SnapshotErrorKind::Integrity
    );
    assert_eq!(store.state().unwrap().items.len(), 1);
}
#[test]
fn invalid_metadata_clock_and_storage_failure_have_no_partial_commit() {
    let clock = Arc::new(Clock::new());
    let store = DevelopmentInMemorySnapshotStore::new(clock.clone(), limits());
    for tenant in ["", " ", "\u{1c}"] {
        assert_eq!(
            store
                .put(
                    tenant,
                    &value(),
                    DataClassification::Public,
                    &1.into(),
                    None
                )
                .unwrap_err()
                .kind,
            SnapshotErrorKind::Tenant
        );
    }
    for days in [0, -1] {
        assert_eq!(
            store
                .put(
                    "tenant-a",
                    &value(),
                    DataClassification::Public,
                    &days.into(),
                    None
                )
                .unwrap_err()
                .kind,
            SnapshotErrorKind::Retention
        );
    }
    assert_eq!(clock.calls.load(Ordering::SeqCst), 0);
    assert_eq!(store.state().unwrap().counter.as_str(), "0");
    let r = store
        .put(
            "tenant-a",
            &value(),
            DataClassification::Public,
            &1.into(),
            None,
        )
        .unwrap();
    *clock.now.lock().unwrap() = Err(SnapshotError::new(SnapshotErrorKind::Clock, "$.clock.now"));
    assert_eq!(
        store.get(&r, &Principal).unwrap_err().kind,
        SnapshotErrorKind::Clock
    );
    assert_eq!(
        store.purge_expired().unwrap_err().kind,
        SnapshotErrorKind::Clock
    );
    assert_eq!(store.state().unwrap().items.len(), 1);
    clock.reset();
    store.state().unwrap().counter = "9".repeat(4300).parse().unwrap();
    assert_eq!(
        store
            .put(
                "tenant-a",
                &value(),
                DataClassification::Public,
                &1.into(),
                None
            )
            .unwrap_err()
            .kind,
        SnapshotErrorKind::State
    );
    assert_eq!(store.state().unwrap().counter.as_str().len(), 4300);
    assert_eq!(store.state().unwrap().items.len(), 1);
    store.state().unwrap().counter = 999999.into();
    assert_eq!(
        store
            .put(
                "tenant-a",
                &value(),
                DataClassification::Public,
                &1.into(),
                None
            )
            .unwrap()
            .snapshot_id,
        "snapshot-1000000"
    );
    let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        let _guard = store.state.lock().unwrap();
        panic!("synthetic store lock poison");
    }));
    assert_eq!(
        store
            .put(
                "tenant-a",
                &value(),
                DataClassification::Public,
                &1.into(),
                None
            )
            .unwrap_err()
            .kind,
        SnapshotErrorKind::State
    );
    assert_eq!(
        store.get(&r, &Principal).unwrap_err().kind,
        SnapshotErrorKind::State
    );
    assert_eq!(
        store.delete(&r, &Principal).unwrap_err().kind,
        SnapshotErrorKind::State
    );
    assert_eq!(
        store.purge_expired().unwrap_err().kind,
        SnapshotErrorKind::State
    );
    let state = match store.state.lock() {
        Ok(_) => panic!("expected poisoned lock"),
        Err(e) => e.into_inner(),
    };
    assert_eq!(state.counter.as_str(), "1000000");
    assert_eq!(state.items.len(), 2);
}

#[test]
fn inclusive_snapshot_value_budgets_reject_without_allocating_an_id() {
    let data = data::object([(
        "rows",
        ValueData::Array(vec![
            ValueData::String("한글😀".into()),
            ValueData::Bool(true),
        ]),
    )]);
    let bytes = nsl_core::canonical_json(&data).unwrap().len();
    for axis in 0..3 {
        let max = [bytes, 2, 4][axis];
        for n in [0, 1, max - 1, max, max + 1] {
            let mut l = limits();
            match axis {
                0 => l.max_bytes = n,
                1 => l.max_depth = n,
                _ => l.max_nodes = n,
            };
            let clock = Arc::new(Clock::new());
            let store = DevelopmentInMemorySnapshotStore::new(clock, l);
            let result = store.put(
                "tenant-a",
                &SnapshotValue::Encoded(data.clone()),
                DataClassification::Internal,
                &1.into(),
                None,
            );
            assert_eq!(result.is_ok(), n >= max);
            let state = store.state().unwrap();
            assert_eq!(state.items.len(), usize::from(n >= max));
            assert_eq!(state.counter.as_str(), if n >= max { "1" } else { "0" });
        }
    }
}

#[test]
fn reentrant_clock_deletion_and_invalid_host_principal_fail_closed() {
    struct ReentrantClock {
        callback: Mutex<Option<Box<dyn FnOnce() + Send>>>,
    }
    impl SnapshotClock for ReentrantClock {
        fn now(&self) -> SnapshotResult<SnapshotTime> {
            if let Some(f) = self.callback.lock().unwrap().take() {
                f();
            }
            "2026-12-02T00:00:00Z".parse()
        }
    }
    struct EmptyTenant;
    impl SnapshotPrincipal for EmptyTenant {
        fn authorize_snapshot(&self, _: SnapshotOperation) -> SnapshotResult<&str> {
            Ok("")
        }
    }
    let clock = Arc::new(ReentrantClock {
        callback: Mutex::new(None),
    });
    let store = Arc::new(DevelopmentInMemorySnapshotStore::new(
        clock.clone(),
        limits(),
    ));
    let r = store
        .put(
            "tenant-a",
            &value(),
            DataClassification::Internal,
            &1.into(),
            None,
        )
        .unwrap();
    assert_eq!(
        store.get(&r, &EmptyTenant).unwrap_err().kind,
        SnapshotErrorKind::Principal
    );
    assert_eq!(
        store.delete(&r, &EmptyTenant).unwrap_err().kind,
        SnapshotErrorKind::Principal
    );
    let weak = Arc::downgrade(&store);
    let copy = r.clone();
    *clock.callback.lock().unwrap() = Some(Box::new(move || {
        weak.upgrade().unwrap().delete(&copy, &Principal).unwrap()
    }));
    assert_eq!(
        store.get(&r, &Principal).unwrap_err().kind,
        SnapshotErrorKind::NotFound
    );
    assert!(store.state().unwrap().items.is_empty());
    assert_eq!(store.state().unwrap().counter.as_str(), "1");
}

#[test]
fn concurrent_prepared_puts_commit_unique_ids_and_detached_values() {
    let clock: Arc<dyn SnapshotClock> =
        Arc::new("2026-12-02T00:00:00Z".parse::<SnapshotTime>().unwrap());
    let store = Arc::new(DevelopmentInMemorySnapshotStore::new(clock, limits()));
    let handles = (0..8)
        .map(|i| {
            let store = store.clone();
            std::thread::spawn(move || {
                let v = SnapshotValue::Encoded(ValueData::Number(i.into()));
                let r = store
                    .put(
                        "tenant-a",
                        &v,
                        DataClassification::Internal,
                        &1.into(),
                        None,
                    )
                    .unwrap();
                assert_eq!(store.get(&r, &Principal).unwrap(), v);
                r.snapshot_id
            })
        })
        .collect::<Vec<_>>();
    let ids = handles
        .into_iter()
        .map(|h| h.join().unwrap())
        .collect::<std::collections::BTreeSet<_>>();
    assert_eq!(ids.len(), 8);
    assert_eq!(store.state().unwrap().counter.as_str(), "8");
    assert_eq!(store.state().unwrap().items.len(), 8);
    assert_eq!(store.purge_expired().unwrap(), 0);
}
