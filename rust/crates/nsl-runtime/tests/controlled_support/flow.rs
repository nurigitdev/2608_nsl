use super as h;
use crate::{guard_support, support::*};
use nsl_core::*;
use nsl_runtime::*;
use nsl_write::*;

pub fn runtime() -> tokio::runtime::Runtime {
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap()
}
pub async fn run(mode: &str) -> (ControlledExecution<h::Clock>, h::Ports) {
    run_fault(mode, None).await
}
pub async fn run_fault(
    mode: &str,
    config: Option<&ValueData>,
) -> (ControlledExecution<h::Clock>, h::Ports) {
    let mut b = h::base();
    if let Some(config) = config {
        h::set(&mut b, "fault", config.clone());
    }
    if mode == "not-requested" {
        let ValueData::Array(contracts) = h::at(&mut b, "contracts") else {
            panic!()
        };
        let write = contracts
            .iter_mut()
            .find(|c| get(c, "capability") == "WRITE")
            .unwrap();
        h::set(
            h::at(write, "write_semantics"),
            "verification",
            ValueData::Null,
        );
    }
    let catalog = h::catalog(&b);
    let mut model = (*h::skill(&b)).clone();
    if let Some(n) = mode.strip_prefix("emit-") {
        model.limits.emitted_rows = n.parse().unwrap();
    }
    if mode == "suffix-type" {
        model.outputs[0].type_info = TypeRef::new(TypeKind::Primitive("Int".into())).unwrap();
    }
    if mode == "not-requested" {
        for r in &mut model.required_tools {
            if r.kind.capability() == ToolCapability::Write {
                r.contract_hash = catalog
                    .resolve(&r.tool_id, &r.version)
                    .unwrap()
                    .contract_hash()
                    .unwrap();
            }
        }
    }
    if mode.starts_with("emit-") || matches!(mode, "not-requested" | "suffix-type") {
        model.semantic_hash = model
            .compute_semantic_sha256_with_limits(h::rt_options().nso_limits)
            .unwrap();
        h::rebind(&mut b, &model, &catalog);
    }
    let skill = std::sync::Arc::new(model);
    let tools = h::tools(&b, &catalog, mode);
    let auth = StaticReadAuthorizer::default();
    let sink = NullToolMeasurementSink;
    let mut initial_options = h::rt_options();
    if mode == "r10-dev-unsigned" {
        initial_options.environment = RuntimeEnvironment::Development;
    }
    let engine = crate::trust_support::attach_mode(
        RuntimeEngine::new(&catalog, &tools, &auth, &sink, initial_options),
        &skill,
        "tenant-finance",
        if mode == "r10-dev-unsigned" { mode } else { "" },
    );
    let checkpoints = h::checkpoint();
    let clock = h::Clock;
    let mut prefix = engine
        .prepare_controlled(
            skill.clone(),
            h::request(&b, mode),
            &clock,
            &checkpoints,
            snapshot(limits()),
        )
        .await
        .unwrap();
    if !mode.starts_with("emit-") && !matches!(mode, "not-requested" | "suffix-type") {
        assert_eq!(
            prefix.result().to_data(100_000).unwrap(),
            *field(&b, "prefix")
        );
    }
    assert_eq!(
        prefix.checkpoint().unwrap().metadata().checkpoint_version,
        1.into()
    );
    let intent = prefix.intent().unwrap();
    assert_eq!(
        intent.payload_hash().as_str(),
        get(field(&b, "intent"), "payload_hash")
    );
    assert_eq!(
        intent.write_intent_hash().as_str(),
        get(field(&b, "intent"), "write_intent_hash")
    );
    let mut pre = PreWriteEvidence::new(prefix.result().validation.clone().unwrap());
    pre.runtime_preflight_passed = true;
    pre.current_policy_allowed = true;
    pre.tool_preconditions_passed = true;
    pre.business_preconditions_passed = true;
    pre.intent_binding_valid = true;
    pre.idempotency_ready = true;
    pre.durability_ready = true;
    pre.trust_valid = true;
    pre.replay_live_write_allowed = true;
    let ports = h::Ports::new(b.clone(), mode);
    let suspension = prefix
        .suspend(
            &ApprovalSuspensionCoordinator::new(checkpoints.clone()),
            &h::approval(&b),
            &ports,
            &ports,
            &pre,
        )
        .await
        .unwrap();
    if !mode.starts_with("emit-") && !matches!(mode, "not-requested" | "suffix-type") {
        assert_eq!(
            suspension.result().to_data(100_000).unwrap(),
            *field(&b, "suspension")
        );
    }
    if mode == "approval-rejected" {
        h::set(h::at(&mut b, "proof"), "decision", txt("REJECTED"));
    }
    let proof = h::evidence(field(&b, "proof"));
    let token = ResumeToken::new(
        get(field(&b, "request"), "execution_id").into(),
        get(field(&b, "request"), "business_operation_id").into(),
        suspension
            .checkpoint()
            .metadata()
            .checkpoint_version
            .clone(),
        proof,
    )
    .unwrap();
    let node = get(field(&b, "intent"), "node_id");
    let approval_id = get(field(&b, "intent"), "approval_id");
    let payload: PayloadHash = get(field(&b, "intent"), "payload_hash").parse().unwrap();
    let coordinator = ApprovalResumeCoordinator::new(checkpoints);
    let resume = || ApprovalResumeRequest {
        token: &token,
        skill: skill.clone(),
        request: h::request(&b, mode),
        approval_id,
        write_node_id: node,
        current_write_intent_hash: get(field(&b, "intent"), "write_intent_hash"),
        current_payload_hash: &payload,
        claim_id: "claim-voucher-0063",
    };
    let resumed = coordinator
        .resume(
            resume(),
            &ports,
            &ports,
            &RecordedApprovalClock(guard_support::instant(&b, "now")),
            clock.clone(),
        )
        .await
        .unwrap();
    assert_eq!(
        resumed.validation().approval_gate_passed(),
        !matches!(mode, "approval-rejected" | "approval-invalid")
    );
    assert_eq!(resumed.claim_consumed(), mode != "approval-invalid");
    if mode != "approval-invalid" {
        assert!(matches!(
            coordinator
                .resume(
                    resume(),
                    &ports,
                    &ports,
                    &RecordedApprovalClock(guard_support::instant(&b, "now")),
                    clock
                )
                .await
                .unwrap_err()
                .kind,
            ApprovalResumeErrorKind::Claim(ResumeClaimError::Consumed)
        ));
    }
    let precondition = guard_support::precondition(field(&b, "precondition")).unwrap();
    let provider_evidence = h::provider_evidence(&b);
    let mut host = ControlledHostEvidence {
        trust_valid: true,
        replay_live_write_allowed: true,
        durability_ready: true,
        idempotency_ready: true,
    };
    match mode {
        "trust" => host.trust_valid = false,
        "replay" => host.replay_live_write_allowed = false,
        "durability" => host.durability_ready = false,
        "idempotency" => host.idempotency_ready = false,
        _ => {}
    }
    let mut late_base = b.clone();
    if mode == "contract-drift" {
        let ValueData::Array(c) = h::at(&mut late_base, "contracts") else {
            panic!()
        };
        let w = c
            .iter_mut()
            .find(|c| get(c, "capability") == "WRITE")
            .unwrap();
        h::set(w, "timeout_ms", ValueData::Number(1.into()));
    }
    let late_catalog = h::catalog(&late_base);
    let mut options = h::rt_options();
    if mode == "r10-dev-unsigned" {
        options.environment = RuntimeEnvironment::Development;
    }
    if mode == "preflight-limit" {
        options.nso_limits.max_bytes = 0;
    }
    let runner = crate::trust_support::attach_mode(
        RuntimeEngine::new(&late_catalog, &tools, &auth, &sink, options),
        &skill,
        "tenant-finance",
        mode,
    );
    let cancellation = WriteCancellationSignal::default();
    let trace_refs = ["trace-voucher:0063".into()];
    let output = runner.execute_approved(
        resumed,
        ControlledWriteServices {
            policy: &ports,
            idempotency: &ports,
            requested: &ports,
            provider: &ports,
            outcomes: &ports,
            verification: if mode == "no-verifier" {
                None
            } else {
                Some(&ports)
            },
        },
        ControlledWriteOptions {
            now: guard_support::instant(
                &b,
                if mode == "expired" {
                    "required_until"
                } else {
                    "now"
                },
            ),
            required_until: guard_support::instant(&b, "required_until"),
            requested_at: guard_support::instant(&b, "now"),
            recorded_at: guard_support::instant(&b, "recorded_at"),
            invocation_id: "write-invocation-0063",
            trace_refs: &trace_refs,
            business_preconditions: &precondition,
            provider_evidence: &provider_evidence,
            host,
            cancellation: cancellation.clone(),
            limits: snapshot(limits()),
        },
    );
    let output = if config.is_some_and(|c| get(c, "trigger") == "cancel") {
        use std::future::Future;
        let mut output = Box::pin(output);
        let mut sent = false;
        std::future::poll_fn(|cx| {
            let polled = output.as_mut().poll(cx);
            if !sent && ports.state.lock().unwrap().writes > 0 {
                cancellation.request();
                sent = true;
            }
            polled
        })
        .await
    } else {
        output.await
    };
    assert_eq!(tools.call_count(), 3.into());
    (output, ports)
}
