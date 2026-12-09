use crate::{controlled_support as h, *};

#[test]
fn invalid_private_approval_is_rejected_before_checkpoint_storage() {
    h::flow::runtime().block_on(async {
        let b = h::base();
        let skill = h::skill(&b);
        let catalog = h::catalog(&b);
        let tools = h::tools(&b, &catalog, "");
        let authorizer = StaticReadAuthorizer::default();
        let sink = NullToolMeasurementSink;
        let engine = crate::trust_support::attach_mode(
            RuntimeEngine::new(&catalog, &tools, &authorizer, &sink, h::rt_options()),
            &skill,
            "tenant-finance",
            "",
        );
        let clock = h::Clock;
        let checkpoints = h::checkpoint();
        let prefix = engine
            .prepare_controlled(
                skill.clone(),
                h::request(&b, ""),
                &clock,
                &checkpoints,
                crate::support::snapshot(crate::support::limits()),
            )
            .await
            .unwrap();
        let mut evidence = PreWriteEvidence::new(prefix.result().validation.clone().unwrap());
        evidence.runtime_preflight_passed = true;
        evidence.current_policy_allowed = true;
        evidence.tool_preconditions_passed = true;
        evidence.business_preconditions_passed = true;
        evidence.intent_binding_valid = true;
        evidence.idempotency_ready = true;
        evidence.durability_ready = true;
        evidence.trust_valid = true;
        evidence.replay_live_write_allowed = true;
        let mut context = checkpoints
            .restore(
                prefix.checkpoint().unwrap(),
                skill,
                h::request(&b, ""),
                h::Clock,
            )
            .unwrap();
        let mut request = h::approval(&b);
        // Only this private unit module can violate the immutable model's
        // constructor invariant. No production construction hook is exposed.
        request.bindings.approval_id.clear();
        let ports = h::Ports::new(b, "");
        let error = ApprovalSuspensionCoordinator::new(checkpoints)
            .suspend(&mut context, &request, &ports, &ports, Some(&evidence))
            .await
            .unwrap_err();
        assert_eq!(
            error.kind,
            ApprovalSuspensionErrorKind::Checkpoint(CheckpointErrorKind::Invalid)
        );
        assert!(error.path.starts_with("$."), "{error:?}");
        assert_eq!(context.checkpoint.checkpoint_version, 1.into());
        assert!(!context.checkpoint.approval_request_published);
        let state = ports.state.lock().unwrap();
        assert!(state.events.is_empty());
        assert_eq!(state.writes, 0);
    });
}
