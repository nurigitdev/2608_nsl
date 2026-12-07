mod support;
#[path = "../../nsl-integration/tests/wire_support/mod.rs"]
mod wire;
mod worker_support;
use nsl_cli::*;
use nsl_core::*;
use nsl_integration::*;
use nsl_package::*;
use nsl_runtime::*;
use std::sync::atomic::{AtomicUsize, Ordering};
use support::*;
use worker_support::*;
fn run<F: std::future::Future>(f: F) -> F::Output {
    tokio::runtime::Builder::new_current_thread()
        .enable_time()
        .build()
        .unwrap()
        .block_on(f)
}
struct StaticRuntime {
    value: ExecutionResult,
    snapshot: bool,
    calls: AtomicUsize,
    fail: bool,
}
impl WorkerRuntimePort for StaticRuntime {
    fn snapshot_configured(&self) -> bool {
        self.snapshot
    }
    fn execute<'a>(
        &'a self,
        _: &'a ResolvedSkill,
        _: &'a SkillExecutionJob,
    ) -> WorkerRuntimeFuture<'a> {
        Box::pin(async move {
            self.calls.fetch_add(1, Ordering::SeqCst);
            if self.fail {
                Err(WorkerError::Boundary(WorkerBoundaryCode::InvalidJob))
            } else {
                Ok(self.value.clone())
            }
        })
    }
}
fn first() -> ValueData {
    worker_support::rows()
        .into_iter()
        .find(|r| text(at(r, "kind")) == "worker")
        .unwrap()
}
fn runtime(job: &SkillExecutionJob) -> StaticRuntime {
    let j = job.spec();
    let mut r = wire::base_result();
    r.execution_id = j.execution_id.clone();
    r.skill_id = j.skill_id.clone();
    r.skill_version = j.skill_version.clone();
    r.semantic_hash = j.expected_semantic_hash.clone();
    StaticRuntime {
        value: r,
        snapshot: false,
        calls: AtomicUsize::new(0),
        fail: false,
    }
}
#[test]
fn verified_package_resolver_accepts_only_exact_safe_selectors_and_retains_metadata() {
    let row = first();
    let p = package(&row);
    let r = VerifiedPackageSkillResolver::new(std::slice::from_ref(&p)).unwrap();
    let s = r.resolve("ACTUAL", "1.0.0").unwrap();
    assert_eq!(s.package_hash(), p.package_hash());
    assert_eq!(s.signer_key_id(), None);
    assert!(matches!(
        VerifiedPackageSkillResolver::new(&[package(&row), package(&row)]),
        Err(SkillResolutionError::DuplicateIdentity)
    ));
    assert!(matches!(
        VerifiedPackageSkillResolver::new(&[])
            .unwrap()
            .resolve("ACTUAL", "1.0.0"),
        Err(SkillResolutionError::UnknownSkill)
    ));
    for key in ["", " ", "../path", "Bearer SYNTHETIC_TEST_ONLY"] {
        let result = r.resolve(key, "1.0.0");
        if key == "../path" {
            assert!(matches!(result, Err(SkillResolutionError::UnknownSkill)));
        } else {
            assert!(matches!(result, Err(SkillResolutionError::InvalidSelector)));
        }
    }
    assert!(matches!(
        r.resolve(&"x".repeat(256), "1.0.0"),
        Err(SkillResolutionError::UnknownSkill)
    ));
    assert!(matches!(
        r.resolve(&"x".repeat(257), "1.0.0"),
        Err(SkillResolutionError::InvalidSelector)
    ));
    let signer = Ed25519PackageSigner::new("synthetic-worker-key".into(), &[17; 32]).unwrap();
    let nso = p.skills()[0].artifact();
    let built = NspBuilder::build(&[nso], limits()).unwrap();
    let sig =
        NspSignatureMetadata::create(built.package_hash(), &signer, runner_limits().json).unwrap();
    let signed = NspBuilder::build_with_signature(&[nso], Some(&sig), limits()).unwrap();
    let store = Ed25519TrustStore::new(std::collections::BTreeMap::from([(
        "synthetic-worker-key".into(),
        signer.public_key_bytes().to_vec(),
    )]))
    .unwrap();
    let verified = NspVerifier::new(
        NspVerificationPolicy::new(NspEnvironment::Development, false).unwrap(),
        limits(),
        Some(&store),
    )
    .verify(signed.data())
    .unwrap();
    let resolver = VerifiedPackageSkillResolver::new(&[verified]).unwrap();
    assert_eq!(
        resolver.resolve("ACTUAL", "1.0.0").unwrap().signer_key_id(),
        Some("synthetic-worker-key")
    );
}
#[test]
fn evidence_policy_limits_and_runtime_errors_fail_at_the_right_boundary() {
    let row = first();
    let resolver = VerifiedPackageSkillResolver::new(&[package(&row)]).unwrap();
    let job =
        SkillExecutionJob::from_bytes(&unhex(text(at(&row, "job_hex"))), runner_limits()).unwrap();
    let mut rt = runtime(&job);
    let s = sink();
    assert!(matches!(
        SkillExecutionWorker::new(
            &rt,
            &resolver,
            &s,
            WorkerEvidencePolicy::SnapshotRequired,
            runner_limits()
        ),
        Err(WorkerError::Boundary(WorkerBoundaryCode::InvalidDependency))
    ));
    assert!(s.events("tenant-a").unwrap().is_empty());
    assert_eq!(rt.calls.load(Ordering::SeqCst), 0);
    rt.snapshot = true;
    assert!(
        SkillExecutionWorker::new(
            &rt,
            &resolver,
            &s,
            WorkerEvidencePolicy::SnapshotRequired,
            runner_limits()
        )
        .is_ok()
    );
    let mut l = runner_limits();
    l.json.max_bytes = 0;
    let w =
        SkillExecutionWorker::new(&rt, &resolver, &s, WorkerEvidencePolicy::Optional, l).unwrap();
    let e = run(w.execute(&job)).unwrap_err();
    assert_eq!(e.code(), None);
    assert_eq!(e.path(), "$.progress");
    assert_eq!(rt.calls.load(Ordering::SeqCst), 0);
    rt.fail = true;
    let w = SkillExecutionWorker::new(
        &rt,
        &resolver,
        &s,
        WorkerEvidencePolicy::Optional,
        runner_limits(),
    )
    .unwrap();
    let e = run(w.execute(&job)).unwrap_err();
    assert_eq!(e.code(), Some("INVALID_WORKER_JOB"));
    assert_eq!(s.events("tenant-a").unwrap().len(), 3);
    assert_eq!(rt.calls.load(Ordering::SeqCst), 1);
    assert!(std::error::Error::source(&e).is_none());
    for c in [
        WorkerBoundaryCode::InvalidDependency,
        WorkerBoundaryCode::InvalidJob,
        WorkerBoundaryCode::SkillResolutionFailed,
        WorkerBoundaryCode::SemanticIdentityMismatch,
        WorkerBoundaryCode::ProgressDeliveryFailed,
    ] {
        assert!(!c.as_str().is_empty());
    }
}
#[test]
fn untrusted_sink_identity_errors_remain_codeless_and_terminal_delivery_is_not_retried() {
    struct ForeignSink;
    impl ProgressSink for ForeignSink {
        fn publish<'a>(
            &'a self,
            _: &'a ProgressContext,
            _: &'a ProgressEvent,
        ) -> ProgressFuture<'a> {
            Box::pin(async { Err(ProgressSinkError::ExecutionIdentity) })
        }
    }
    let row = first();
    let resolver = VerifiedPackageSkillResolver::new(&[package(&row)]).unwrap();
    let job =
        SkillExecutionJob::from_bytes(&unhex(text(at(&row, "job_hex"))), runner_limits()).unwrap();
    let rt = runtime(&job);
    let w = SkillExecutionWorker::new(
        &rt,
        &resolver,
        &ForeignSink,
        WorkerEvidencePolicy::Optional,
        runner_limits(),
    )
    .unwrap();
    let e = run(w.execute(&job)).unwrap_err();
    assert_eq!(e.code(), None);
    assert_eq!(e.path(), "$.progress.execution_id");
    assert_eq!(rt.calls.load(Ordering::SeqCst), 0);
    let s = InMemoryProgressSink::new(ProgressSinkLimits {
        max_events: 3,
        max_streams: 1,
        max_bytes: 100_000,
    });
    let w = SkillExecutionWorker::new(
        &rt,
        &resolver,
        &s,
        WorkerEvidencePolicy::Optional,
        runner_limits(),
    )
    .unwrap();
    let e = run(w.execute(&job)).unwrap_err();
    assert_eq!(e.code(), Some("PROGRESS_DELIVERY_FAILED"));
    assert_eq!(rt.calls.load(Ordering::SeqCst), 1);
    assert_eq!(s.events("tenant-a").unwrap().len(), 3);
    let repeated = run(w.execute(&job)).unwrap_err();
    assert_eq!(repeated.code(), Some("PROGRESS_DELIVERY_FAILED"));
    assert_eq!(rt.calls.load(Ordering::SeqCst), 1);
}
