mod support;
use nsl_audit::*;
use nsl_contract::{ToolContract, ToolContractOptions, ToolContractSpec};
use nsl_core::*;
use nsl_replay::*;
use nsl_runtime::*;
use std::sync::{
    Condvar, Mutex,
    atomic::{AtomicUsize, Ordering},
};
use support::*;
struct Store {
    inner: DevelopmentInMemorySnapshotStore,
    gets: AtomicUsize,
    block: bool,
    entered: (Mutex<bool>, Condvar),
    released: (Mutex<bool>, Condvar),
}
impl Store {
    fn new(block: bool) -> Self {
        Self {
            inner: store(),
            gets: AtomicUsize::new(0),
            block,
            entered: (Mutex::new(false), Condvar::new()),
            released: (Mutex::new(false), Condvar::new()),
        }
    }
}
impl SnapshotStore for Store {
    fn put(
        &self,
        t: &str,
        v: &SnapshotValue,
        c: DataClassification,
        d: &Integer,
        h: Option<&SnapshotValue>,
    ) -> SnapshotResult<SnapshotRef> {
        self.inner.put(t, v, c, d, h)
    }
    fn get(&self, r: &SnapshotRef, p: &dyn SnapshotPrincipal) -> SnapshotResult<SnapshotValue> {
        self.gets.fetch_add(1, Ordering::SeqCst);
        if self.block {
            let (lock, cv) = &self.entered;
            *lock.lock().unwrap() = true;
            cv.notify_one();
            let (lock, cv) = &self.released;
            drop(
                cv.wait_while(lock.lock().unwrap(), |ready| !*ready)
                    .unwrap(),
            );
        }
        self.inner.get(r, p)
    }
    fn delete(&self, r: &SnapshotRef, p: &dyn SnapshotPrincipal) -> SnapshotResult<()> {
        self.inner.delete(r, p)
    }
    fn purge_expired(&self) -> SnapshotResult<usize> {
        self.inner.purge_expired()
    }
}
fn seeded(store: &Store) -> (ToolCallRequest, Vec<RecordedToolCall>) {
    let c = contract(ty("Int"), DataClassification::Confidential);
    let catalog = catalog(c.clone());
    let req = request(&c);
    let provider = Provider::new(result(&c, Value::Int(7.into())));
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        store,
        DataHandlingPolicy::default(),
        limits(),
    );
    let rt = tokio::runtime::Builder::new_current_thread()
        .build()
        .unwrap();
    rt.block_on(rec.execute(&req, CancellationSignal::default()))
        .unwrap();
    (req, rec.recorded_calls().unwrap())
}
#[test]
fn first_error_survives_direct_port_completion_and_further_attempts_without_store_access() {
    let rt = tokio::runtime::Builder::new_current_thread()
        .build()
        .unwrap();
    for mode in ["empty", "tool", "arguments", "snapshot", "encoding"] {
        let store = Store::new(false);
        let (req, mut calls) = seeded(&store);
        let mut bad = req.clone();
        let mut l = limits();
        match mode {
            "empty" => calls.clear(),
            "tool" => bad.tool_id = "OTHER".into(),
            "arguments" => {
                bad.arguments.clear();
            }
            "snapshot" => calls[0].result_ref.snapshot_id = "missing".into(),
            "encoding" => l.json.max_bytes = 0,
            _ => unreachable!(),
        }
        let exe = ReplayToolExecutor::new(&calls, &store, l);
        let first = exe.replay(&bad).unwrap_err();
        assert_eq!(first.code(), None);
        assert!(first.path.starts_with("$.calls[0]"));
        let reads = store.gets.load(Ordering::SeqCst);
        assert_eq!(exe.last_error().unwrap(), Some(first.clone()));
        for _ in 0..3 {
            assert_eq!(exe.replay(&req).unwrap_err(), first);
            assert_eq!(exe.assert_consumed().unwrap_err(), first);
            let port = rt
                .block_on(exe.execute(&req, CancellationSignal::default()))
                .unwrap_err();
            assert_eq!(
                port.to_string(),
                ToolCallError::Provider(first.to_string()).to_string()
            );
        }
        assert_eq!(store.gets.load(Ordering::SeqCst), reads);
        assert_eq!(exe.call_count().unwrap(), 7);
        assert!(!first.to_string().contains("synthetic"));
    }
}
#[test]
fn successful_call_then_extra_call_is_permanently_failed_and_unconsumed_is_separate() {
    let store = Store::new(false);
    let (req, calls) = seeded(&store);
    let exe = ReplayToolExecutor::new(&calls, &store, limits());
    assert_eq!(
        exe.assert_consumed().unwrap_err().kind,
        ReplayErrorKind::Unconsumed
    );
    assert_eq!(exe.last_error().unwrap(), None);
    exe.replay(&req).unwrap();
    exe.assert_consumed().unwrap();
    let e = exe.replay(&req).unwrap_err();
    assert_eq!(e.kind, ReplayErrorKind::ExtraCall);
    assert_eq!(e.path, "$.calls[1]");
    assert_eq!(exe.assert_consumed().unwrap_err(), e);
    assert_eq!(exe.replay(&req).unwrap_err(), e);
    assert_eq!(store.gets.load(Ordering::SeqCst), 1);
    let empty = ReplayToolExecutor::new(&[], &store, limits());
    empty.assert_consumed().unwrap();
    assert_eq!(empty.call_count().unwrap(), 0);
}
#[test]
fn in_flight_success_cannot_erase_first_concurrent_failure_or_deadlock_store_callbacks() {
    let store = Store::new(true);
    let (req, mut calls) = seeded(&store);
    calls.push(calls[0].clone());
    let exe = ReplayToolExecutor::new(&calls, &store, limits());
    std::thread::scope(|s| {
        let slow = s.spawn(|| exe.replay(&req));
        let (lock, cv) = &store.entered;
        drop(
            cv.wait_while(lock.lock().unwrap(), |ready| !*ready)
                .unwrap(),
        );
        let mut bad = req.clone();
        bad.tool_version = "wrong".into();
        let first = exe.replay(&bad).unwrap_err();
        assert_eq!(first.path, "$.calls[1].tool_version");
        let (lock, cv) = &store.released;
        *lock.lock().unwrap() = true;
        cv.notify_one();
        assert_eq!(slow.join().unwrap().unwrap_err(), first);
        assert_eq!(exe.assert_consumed().unwrap_err(), first);
        assert_eq!(exe.replay(&req).unwrap_err(), first);
    });
    assert_eq!(store.gets.load(Ordering::SeqCst), 1);
    assert_eq!(exe.call_count().unwrap(), 3);
}
#[test]
fn current_catalog_and_request_validation_fail_before_snapshot_reads() {
    for mode in ["missing", "capability", "request"] {
        let store = Store::new(false);
        let (mut req, calls) = seeded(&store);
        let c = ToolContract::new(ToolContractSpec {
            tool_id: if mode == "missing" {
                "OTHER"
            } else {
                "TEST.READ"
            }
            .into(),
            version: "1.0.0".into(),
            capability: if mode == "capability" {
                "CUSTOM"
            } else {
                "READ"
            }
            .into(),
            input_types: vec![("x".into(), ty("Int"))],
            output_type: ty("Int"),
            required_scope: "read".into(),
            output_classification: DataClassification::Confidential,
            options: ToolContractOptions::default(),
        })
        .unwrap();
        let catalog = catalog(c);
        if mode == "request" {
            req.contract_hash = "wrong".into();
        }
        let exe = ReplayToolExecutor::new(&calls, &store, limits()).with_catalog(&catalog);
        let first = exe.replay(&req).unwrap_err();
        assert_eq!(first.kind, ReplayErrorKind::Invocation);
        assert_eq!(
            first.path,
            format!(
                "$.calls[0].{}",
                match mode {
                    "missing" => "contract",
                    "capability" => "contract.capability",
                    _ => "request",
                }
            )
        );
        assert_eq!(store.gets.load(Ordering::SeqCst), 0);
        assert_eq!(exe.assert_consumed().unwrap_err(), first);
    }
}

#[test]
fn malformed_result_metadata_is_sticky_even_with_valid_snapshot_integrity() {
    for (field, replacement, kind, path) in [
        (
            "snapshot_ref",
            Value::String(String::new()),
            ReplayErrorKind::Invocation,
            "$.calls[0].result",
        ),
        (
            "presence",
            Value::String("UNREGISTERED".into()),
            ReplayErrorKind::InvalidSnapshot,
            "$.calls[0].result",
        ),
        (
            "classification",
            Value::Bool(false),
            ReplayErrorKind::InvalidSnapshot,
            "$.calls[0].result",
        ),
    ] {
        let store = Store::new(false);
        let (req, mut calls) = seeded(&store);
        let SnapshotValue::Nsl(Value::Record(mut fields)) =
            store.inner.get(&calls[0].result_ref, &principal()).unwrap()
        else {
            panic!("record")
        };
        fields.insert(field.into(), replacement);
        calls[0].result_ref = store
            .inner
            .put(
                "tenant-a",
                &SnapshotValue::Nsl(Value::Record(fields)),
                DataClassification::Confidential,
                &30.into(),
                None,
            )
            .unwrap();
        let exe = ReplayToolExecutor::new(&calls, &store, limits());
        let first = exe.replay(&req).unwrap_err();
        assert_eq!(first.kind, kind);
        assert_eq!(first.path, path);
        assert_eq!(first.code(), None);
        assert_eq!(exe.replay(&req).unwrap_err(), first);
        assert_eq!(exe.assert_consumed().unwrap_err(), first);
        assert_eq!(store.gets.load(Ordering::SeqCst), 1);
    }
}
