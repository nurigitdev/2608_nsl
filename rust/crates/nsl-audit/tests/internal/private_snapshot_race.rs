use super::*;
use std::sync::{
    Weak,
    atomic::{AtomicBool, Ordering},
};

struct Clock {
    store: Mutex<Weak<DevelopmentInMemorySnapshotStore>>,
    delete: AtomicBool,
    expired: AtomicBool,
}
impl SnapshotClock for Clock {
    fn now(&self) -> SnapshotResult<SnapshotTime> {
        if self.delete.swap(false, Ordering::SeqCst) {
            let store = self.store.lock().unwrap().upgrade().unwrap();
            store
                .state
                .try_lock()
                .expect("host clock must run after dropping the store lock")
                .items
                .clear();
        }
        if self.expired.load(Ordering::SeqCst) {
            "2026-12-11T00:00:00Z".parse()
        } else {
            "2026-12-09T00:00:00Z".parse()
        }
    }
}
struct Principal;
impl SnapshotPrincipal for Principal {
    fn authorize_snapshot(&self, _: SnapshotOperation) -> SnapshotResult<&str> {
        Ok("tenant-a")
    }
}

#[test]
fn deletion_during_external_clock_observation_returns_not_found() {
    let limits = JsonLimits {
        max_bytes: 20_000,
        max_depth: 32,
        max_nodes: 1000,
    };
    let clock = Arc::new(Clock {
        store: Mutex::new(Weak::new()),
        delete: AtomicBool::new(false),
        expired: AtomicBool::new(false),
    });
    let store = Arc::new(DevelopmentInMemorySnapshotStore::new(clock.clone(), limits));
    *clock.store.lock().unwrap() = Arc::downgrade(&store);
    let value = SnapshotValue::Encoded(ValueData::Bool(true));
    let reference = store
        .put(
            "tenant-a",
            &value,
            DataClassification::Internal,
            &1.into(),
            None,
        )
        .unwrap();
    assert_eq!(store.get(&reference, &Principal).unwrap(), value);
    clock.delete.store(true, Ordering::SeqCst);
    assert_eq!(
        store.get(&reference, &Principal).unwrap_err().kind,
        SnapshotErrorKind::NotFound
    );
    let reference = store
        .put(
            "tenant-a",
            &value,
            DataClassification::Internal,
            &1.into(),
            None,
        )
        .unwrap();
    clock.expired.store(true, Ordering::SeqCst);
    assert_eq!(
        store.get(&reference, &Principal).unwrap_err().kind,
        SnapshotErrorKind::Expired
    );
}
