mod controlled_support;
#[path = "../../nsl-write/tests/guard_support/mod.rs"]
mod guard_support;
#[path = "../../nsl-write/tests/invocation_support/mod.rs"]
mod invocation_support;
#[path = "../../nsl-write/tests/support/mod.rs"]
mod support;
mod trust_support;
use controlled_support as h;
use nsl_core::*;
use nsl_runtime::*;
use support::*;

use h::flow::{run, runtime};

#[test]
fn actual_controlled_runtime_matches_frozen_prefix_suspension_write_and_result() {
    let rt = runtime();
    let mut count = 0;
    for row in include_str!("fixtures/controlled-runtime-oracle.tsv")
        .lines()
        .skip(1)
    {
        let (mode, bytes) = row.split_once('\t').unwrap();
        let oracle = parse(&decode(bytes));
        let (observed, ports) = rt.block_on(run(mode));
        assert!(
            observed.failure().is_none(),
            "{mode}: {:?}",
            observed.failure()
        );
        assert!(!observed.automatic_retry_allowed());
        let result = observed.result().unwrap();
        let old = field(&oracle, "result");
        if matches!(mode, "verification-failed" | "verification-unknown") {
            assert_eq!(get(old, "status"), "COMPLETED");
            assert_eq!(result.status, ExecutionStatus::ReconciliationRequired);
            assert_eq!(result.completeness, Completeness::Partial);
            assert!(result.outputs.is_empty());
            assert!(result.error.is_none());
            let mut expected = old.clone();
            let ValueData::Object(d) = &mut expected else {
                panic!()
            };
            d.insert("status".into(), txt("RECONCILIATION_REQUIRED"));
            d.insert("completeness".into(), txt("PARTIAL"));
            assert_eq!(result.to_data(100_000).unwrap(), expected);
        } else {
            assert_eq!(result.to_data(100_000).unwrap(), *old);
            assert_eq!(
                result.semantic_view(100_000).unwrap(),
                *field(&oracle, "semantic")
            );
        }
        assert_eq!(observed.context().writes.entries.len(), 1);
        let s = ports.state.lock().unwrap();
        assert_eq!(s.writes, 1);
        assert_eq!(s.requested.len(), 1);
        assert_eq!(s.outcomes.len(), 1);
        assert_eq!(s.requested, arr(field(&oracle, "requested")));
        assert_eq!(s.outcomes, arr(field(&oracle, "outcomes")));
        assert_eq!(
            s.verification,
            if matches!(mode, "not-committed" | "unknown-commit") {
                0
            } else {
                1
            }
        );
        let events = &s.events;
        assert!(
            events.iter().position(|s| s == "requested").unwrap()
                < events.iter().position(|s| s == "provider").unwrap()
        );
        assert!(
            events.iter().position(|s| s == "provider").unwrap()
                < events.iter().position(|s| s == "outcome").unwrap()
        );
        count += 1;
    }
    assert_eq!(count, 5);
}
#[test]
fn guard_storage_and_dedup_boundaries_never_issue_an_unauthorized_or_second_write() {
    let rt = runtime();
    for mode in [
        "scope",
        "approval-rejected",
        "approval-invalid",
        "contract-drift",
        "preflight-limit",
        "expired",
        "trust",
        "replay",
        "durability",
        "idempotency",
        "policy-error",
        "policy-deny",
        "reused",
        "pending",
        "conflict",
        "requested-error",
        "requested-receipt",
    ] {
        let (observed, ports) = rt.block_on(run(mode));
        assert!(observed.failure().is_some(), "{mode}");
        assert!(observed.result().is_none());
        let error = observed.failure().unwrap();
        assert!(error.path().starts_with("$."));
        assert!(error.detail_code().is_none());
        assert!(!format!("{error:?} {error}").contains("EXPENSE-TRAVEL"));
        assert!(!observed.automatic_retry_allowed());
        assert!(observed.context().outputs.is_empty());
        assert_eq!(ports.state.lock().unwrap().writes, 0, "{mode}");
        assert!(observed.persisted().is_none());
        if matches!(mode, "reused" | "pending") {
            let ControlledExecutionError::ExistingReservation(r) = observed.failure().unwrap()
            else {
                panic!()
            };
            assert_eq!(
                r.business_result_ref(),
                if mode == "reused" {
                    Some("result:original")
                } else {
                    None
                }
            );
        }
    }
}
#[test]
fn post_provider_failures_preserve_commit_evidence_and_never_emit_or_retry() {
    let rt = runtime();
    for mode in [
        "outcome-error",
        "outcome-receipt",
        "verification-cancelled",
        "stale",
        "no-verifier",
        "result-type",
        "result-value",
        "suffix-type",
    ] {
        let (observed, ports) = rt.block_on(run(mode));
        assert_eq!(ports.state.lock().unwrap().writes, 1);
        assert!(observed.context().outputs.is_empty());
        assert!(!observed.automatic_retry_allowed());
        let error = observed.failure();
        if let Some(e) = error {
            assert!(e.path().starts_with("$."));
            assert!(e.detail_code().is_none());
            assert!(!format!("{e:?} {e}").contains("V-20261021-0063"));
        }
        if mode.starts_with("outcome-") {
            let ControlledExecutionError::Outcome(e) = observed.failure().unwrap() else {
                panic!()
            };
            assert_eq!(
                e.invocation().outcome().commit_state(),
                CommitState::Committed
            );
            assert!(observed.context().writes.entries.is_empty());
        } else {
            assert_eq!(
                observed
                    .persisted()
                    .unwrap()
                    .invocation()
                    .outcome()
                    .commit_state(),
                CommitState::Committed
            );
            if matches!(
                mode,
                "verification-cancelled"
                    | "no-verifier"
                    | "result-type"
                    | "result-value"
                    | "suffix-type"
            ) {
                assert!(observed.failure().is_some());
            } else {
                assert_eq!(
                    observed.result().unwrap().status,
                    ExecutionStatus::ReconciliationRequired
                );
            }
        }
    }
}
#[test]
fn prefix_admission_validation_limits_and_suspension_bindings_fail_before_publication() {
    let rt = runtime();
    rt.block_on(async{
  let base=h::base();let catalog=h::catalog(&base);let auth=StaticReadAuthorizer::default();let sink=NullToolMeasurementSink;let clock=h::Clock;
  for mode in ["no-business","no-approval","duplicate-write","wrong-approval","old-ir","no-check","check-fail","unauthorized","canonical-limit","checkpoint-limit","metadata-limit"] {
   let mut s=(*h::skill(&base)).clone();
   match mode {
    "no-approval"=>s.body.retain(|n|!matches!(n.kind,nsl_ir::StatementKind::Approval(_))),
    "duplicate-write"=>{let write=s.body.iter().find(|n|matches!(&n.kind,nsl_ir::StatementKind::Let{value,..} if matches!(value.kind,nsl_ir::ExpressionKind::Write(_)))).unwrap().clone();s.body.push(write);},
    "wrong-approval"=>{for n in &mut s.body {if let nsl_ir::StatementKind::Approval(a)=&mut n.kind{a.approval_id="wrong".into()}}},
    "old-ir"=>s.ir_version=nsl_ir::IrVersion::V1_0,
    "no-check"=>s.body.retain(|n|!matches!(n.kind,nsl_ir::StatementKind::Check{..})),_=>{}
   }
   if mode=="no-check" {s.semantic_hash=s.compute_semantic_sha256_with_limits(h::rt_options().nso_limits).unwrap();}
   let tools=h::tools(&base,&catalog,mode);let engine=trust_support::attach(RuntimeEngine::new(&catalog,&tools,&auth,&sink,h::rt_options()),&s,"tenant-finance");let mut limits=snapshot(limits());
   if mode=="canonical-limit" {limits.canonical.canonical.max_bytes=0;}
   if mode=="metadata-limit" {limits.metadata.max_nodes=0;}
   let checkpoints=if mode=="checkpoint-limit" {CheckpointCoordinator::for_oracle(CheckpointLimits{outer:JsonLimits{max_nodes:0,..limits.canonical.canonical},state:limits.canonical.canonical,max_decimal_bytes:100_000})}else{h::checkpoint()};
   match engine.prepare_controlled(std::sync::Arc::new(s),h::request(&base,mode),&clock,&checkpoints,limits).await {
    Ok(mut p)=>{assert!(matches!(mode,"no-check"|"check-fail"|"unauthorized"),"{mode}");if mode=="unauthorized"{assert!(p.intent().is_none());assert!(p.checkpoint().is_none());}else{assert!(p.intent().is_some());assert_eq!(p.checkpoint().unwrap().metadata().checkpoint_version,1.into());}
    if mode=="unauthorized"{assert!(p.context().is_none());}else{assert!(p.context().is_some());}
     let ports=h::Ports::new(base.clone(),mode);let pre=PreWriteEvidence::new(ValidationSummary::from_checks(&[]).unwrap());let e=p.suspend(&ApprovalSuspensionCoordinator::new(h::checkpoint()),&h::approval(&base),&ports,&ports,&pre).await.unwrap_err();assert!(e.path().starts_with("$."));assert!(ports.state.lock().unwrap().events.is_empty());},
    Err(e)=>{assert!(!matches!(mode,"no-check"|"check-fail"|"unauthorized"),"{mode}: {e}");assert!(e.detail_code().is_none());assert!(std::error::Error::source(&e).is_none());assert!(!format!("{e:?} {e}").contains("EXPENSE-TRAVEL"));}
   }
  }
  let tools=h::tools(&base,&catalog,"normal");let engine=trust_support::attach(RuntimeEngine::new(&catalog,&tools,&auth,&sink,h::rt_options()),&h::skill(&base),"tenant-finance");
  let mut p=engine.prepare_controlled(h::skill(&base),h::request(&base,"normal"),&clock,&h::checkpoint(),snapshot(limits())).await.unwrap();
  let pre=PreWriteEvidence::new(p.result().validation.clone().unwrap());let ports=h::Ports::new(base.clone(),"normal");
  for field_name in ["write_node_id","tool_id","approval_id","payload_hash","write_intent_hash"] {
   let mut spec=h::approval(&base).metadata().clone();match field_name {"write_node_id"=>spec.write_node_id="other".into(),"tool_id"=>spec.tool_id="other".into(),"approval_id"=>spec.bindings.approval_id="other".into(),"payload_hash"=>spec.bindings.payload_hash=format!("sha256:{}","f".repeat(64)),"write_intent_hash"=>spec.bindings.write_intent_hash=format!("sha256:{}","f".repeat(64)),_=>unreachable!()}
   let request=ApprovalRequest::new(spec).unwrap();let e=p.suspend(&ApprovalSuspensionCoordinator::new(h::checkpoint()),&request,&ports,&ports,&pre).await.unwrap_err();assert!(e.path().starts_with("$.approval_request"));assert_eq!(p.context().unwrap().checkpoint.checkpoint_version,1.into());assert!(ports.state.lock().unwrap().events.is_empty());
  }
  // A correct request still cannot bypass R7 evidence admission.
  assert!(matches!(p.suspend(&ApprovalSuspensionCoordinator::new(h::checkpoint()),&h::approval(&base),&ports,&ports,&pre).await.unwrap_err(),ControlledExecutionError::Suspension(_)));
 });
}
#[test]
fn timeout_waits_for_cleanup_and_preserves_explicit_commit_or_uncertainty() {
    let rt = runtime();
    rt.block_on(async {
        tokio::time::pause();
        for mode in ["cleanup-committed", "cleanup-error"] {
            let (e, ports) = run(mode).await;
            assert!(e.failure().is_none());
            assert_eq!(ports.state.lock().unwrap().writes, 1);
            let p = e.persisted().unwrap();
            assert!(p.invocation().deadline_elapsed());
            assert!(!e.automatic_retry_allowed());
            assert_eq!(
                e.result().unwrap().status,
                if mode == "cleanup-committed" {
                    ExecutionStatus::Completed
                } else {
                    ExecutionStatus::ReconciliationRequired
                }
            );
            assert_eq!(
                e.context().outputs.len(),
                usize::from(mode == "cleanup-committed")
            );
        }
    });
}
#[test]
fn corpus_manifest_pins_both_deterministic_files_and_original_oracle() {
    use sha2::{Digest, Sha256};
    let m = parse(include_bytes!("fixtures/controlled-runtime-manifest.json"));
    assert_eq!(
        get(&m, "oracle_commit"),
        "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
    );
    assert_eq!(
        get(&m, "approved_difference"),
        "R9-S05-VERIFICATION-TERMINAL-STATUS"
    );
    for (name, bytes) in [
        (
            "controlled-runtime-base.json",
            include_bytes!("fixtures/controlled-runtime-base.json").as_slice(),
        ),
        (
            "controlled-runtime-oracle.tsv",
            include_bytes!("fixtures/controlled-runtime-oracle.tsv").as_slice(),
        ),
    ] {
        assert_eq!(get(field(&m, "files"), name), hex(&Sha256::digest(bytes)));
    }
}
#[test]
fn suffix_emit_positive_budgets_and_original_not_requested_keep_real_commit() {
    let rt = runtime();
    // Zero is not a valid NSO declared budget. The new signed admission path,
    // like the frozen Oracle encoder, rejects it before execution can begin.
    let mut zero = (*h::skill(&h::base())).clone();
    zero.limits.emitted_rows = 0.into();
    assert!(trust_support::signed(&zero).is_err());
    for mode in ["emit-1", "emit-2", "not-requested"] {
        let (e, ports) = rt.block_on(run(mode));
        assert!(e.failure().is_none(), "{mode}: {:?}", e.failure());
        let result = e.result().unwrap();
        assert_eq!(
            e.persisted().unwrap().invocation().outcome().commit_state(),
            CommitState::Committed
        );
        assert_eq!(ports.state.lock().unwrap().writes, 1);
        assert!(!e.automatic_retry_allowed());
        assert_eq!(result.outputs.len(), usize::from(mode != "emit-0"));
        assert_eq!(
            result.status,
            if mode == "emit-0" {
                ExecutionStatus::LimitExceeded
            } else {
                ExecutionStatus::Completed
            }
        );
        if mode == "not-requested" {
            assert_eq!(
                e.verification().unwrap().metadata().status,
                VerificationStatus::NotRequested
            );
            assert_eq!(ports.state.lock().unwrap().verification, 0);
        }
    }
}
