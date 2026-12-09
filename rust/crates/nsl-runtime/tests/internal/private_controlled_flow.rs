use super::*;
use crate::{controlled_support as h, guard_support as g, support::*};
use nsl_core::{Value, ValueEnvelope};

#[test]
fn corrupted_private_handoffs_stop_before_policy_or_provider() {
    h::flow::runtime().block_on(async {
        // Positive outcomes share this exact native Clock instantiation with
        // the private handoff faults, retaining the original public assertions.
        for mode in [
            "",
            "verification-failed",
            "verification-unknown",
            "not-committed",
            "unknown-commit",
            "result-type",
            "result-value",
            "suffix-type",
        ] {
            let (execution, ports) = h::flow::run(mode).await;
            assert_eq!(ports.state.lock().unwrap().writes, 1);
            assert!(!execution.automatic_retry_allowed());
        }
        for fault in [
            "unconsumed",
            "missing-request",
            "status",
            "proof",
            "expired",
            "suffix-limit",
            "suffix-privacy-limit",
            "invalid-summary",
        ] {
            let b = h::base();
            let catalog = h::catalog(&b);
            let skill = h::skill(&b);
            let tools = h::tools(&b, &catalog, "");
            let authorizer = StaticReadAuthorizer::default();
            let measurements = NullToolMeasurementSink;
            let engine = crate::trust_support::attach_mode(
                RuntimeEngine::new(
                    &catalog,
                    &tools,
                    &authorizer,
                    &measurements,
                    h::rt_options(),
                ),
                &skill,
                "tenant-finance",
                "",
            );
            let plan = Plan::new(&skill).unwrap();
            let clock = h::Clock;
            let (_, context) = engine
                .run_with_context(
                    skill.clone(),
                    h::request(&b, ""),
                    &clock,
                    Some(plan.approval),
                )
                .await
                .unwrap();
            let mut context = context.unwrap();
            let checkpoints = h::checkpoint();
            let checkpoint = checkpoints.capture(&mut context).unwrap();
            let mut context = checkpoints
                .restore(&checkpoint, skill, h::request(&b, ""), h::Clock)
                .unwrap();
            if fault.starts_with("suffix-") {
                let count: usize = context
                    .guard()
                    .limits()
                    .emitted_rows
                    .as_str()
                    .parse()
                    .unwrap();
                for _ in 0..count {
                    context.guard_mut().record_emit();
                }
            }
            if fault == "suffix-privacy-limit" {
                context
                    .bind(
                        BindingNamespace::Variable,
                        "private-secret".into(),
                        ValueEnvelope::complete(
                            Value::Decimal("1E100001".parse().unwrap()),
                            nsl_core::TypeRef::new(nsl_core::TypeKind::Primitive("Decimal".into()))
                                .unwrap(),
                            nsl_core::DataClassification::Confidential,
                        ),
                    )
                    .unwrap();
            }
            if fault == "invalid-summary" {
                context.checks[0].check_id.clear();
            }
            let ports = h::Ports::new(b.clone(), "");
            let request = h::approval(&b);
            let proof = h::evidence(field(&b, "proof"));
            let validation = ApprovalEvidenceValidator
                .validate(
                    &proof,
                    request.bindings(),
                    &ports,
                    &RecordedApprovalClock(g::instant(&b, "now")),
                )
                .unwrap();
            context.approvals.records.insert(
                get(field(&b, "intent"), "approval_id").into(),
                if fault == "status" {
                    ApprovalStatus::Pending
                } else {
                    ApprovalStatus::Approved
                },
            );
            if fault != "missing-request" {
                context
                    .checkpoint
                    .approval_request_ids_by_write_node
                    .insert(
                        get(field(&b, "intent"), "node_id").into(),
                        if fault == "proof" {
                            "other-request".into()
                        } else {
                            request.bindings().approval_request_id().to_string()
                        },
                    );
            }
            let precondition = g::precondition(field(&b, "precondition")).unwrap();
            let provider = h::provider_evidence(&b);
            let mut execution = ControlledExecution {
                context,
                result: None,
                persisted: None,
                verification: None,
                failure: None,
            };
            let outcome = engine
                .controlled_work(
                    &mut execution,
                    validation,
                    &proof,
                    fault != "unconsumed",
                    ControlledWriteServices {
                        policy: &ports,
                        idempotency: &ports,
                        requested: &ports,
                        provider: &ports,
                        outcomes: &ports,
                        verification: Some(&ports),
                    },
                    ControlledWriteOptions {
                        now: g::instant(
                            &b,
                            if fault == "expired" {
                                "required_until"
                            } else {
                                "now"
                            },
                        ),
                        required_until: g::instant(&b, "required_until"),
                        requested_at: g::instant(&b, "now"),
                        recorded_at: g::instant(&b, "recorded_at"),
                        invocation_id: "write-invocation-0063",
                        trace_refs: &[],
                        business_preconditions: &precondition,
                        provider_evidence: &provider,
                        host: ControlledHostEvidence {
                            trust_valid: true,
                            replay_live_write_allowed: true,
                            durability_ready: true,
                            idempotency_ready: true,
                        },
                        cancellation: WriteCancellationSignal::default(),
                        limits: snapshot(limits()),
                    },
                )
                .await;
            if fault == "suffix-limit" {
                outcome.unwrap();
                assert_eq!(
                    execution.result().unwrap().status,
                    ExecutionStatus::LimitExceeded
                );
                assert!(execution.result().unwrap().outputs.is_empty());
                assert_eq!(ports.state.lock().unwrap().writes, 1);
                assert_eq!(
                    execution
                        .persisted()
                        .unwrap()
                        .invocation()
                        .outcome()
                        .commit_state(),
                    CommitState::Committed
                );
                continue;
            }
            let error = outcome.unwrap_err();
            if fault == "suffix-privacy-limit" {
                assert_eq!(ports.state.lock().unwrap().writes, 1);
                assert!(matches!(error, ControlledExecutionError::Runtime(_)));
                assert!(execution.result().is_none());
                assert!(execution.persisted().is_some());
                continue;
            }
            let expected = match fault {
                "unconsumed" => "$.approval.validation",
                "missing-request" => "$.checkpoint.approval_request_id",
                "invalid-summary" => "$.runtime",
                _ => "$.approval.bindings",
            };
            assert_eq!(error.path(), expected, "{fault}");
            assert!(error.detail_code().is_none());
            let state = ports.state.lock().unwrap();
            assert_eq!(state.writes, 0);
            assert!(!state.events.iter().any(|s| s == "policy"));
        }
    });
}
