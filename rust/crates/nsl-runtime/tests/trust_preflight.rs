mod controlled_support;
#[path = "../../nsl-write/tests/guard_support/mod.rs"]
mod guard_support;
#[path = "../../nsl-write/tests/invocation_support/mod.rs"]
mod invocation_support;
#[path = "../../nsl-write/tests/support/mod.rs"]
mod support;
mod trust_support;
use controlled_support as h;
use nsl_runtime::*;
use support::*;

#[test]
fn resume_checks_current_trust_before_policy_reservation_storage_or_provider() {
    h::flow::runtime().block_on(async {
        for (mode, reason) in [
            ("r10-trust-missing", Some("TRUST_EVIDENCE_MISSING")),
            ("r10-trust-unsigned", Some("TRUST_EVIDENCE_MISSING")),
            ("r10-trust-stale", Some("TRUST_EVIDENCE_STALE")),
            ("r10-trust-future", Some("TRUST_EVIDENCE_FROM_FUTURE")),
            ("r10-trust-tenant", Some("TRUST_TENANT_BINDING_MISMATCH")),
            ("r10-trust-skill", Some("TRUST_SKILL_BINDING_MISMATCH")),
            ("r10-trust-policy", Some("TRUST_POLICY_MISMATCH")),
            ("r10-trust-publisher", Some("PUBLISHER_NOT_TRUSTED")),
            ("r10-trust-key", Some("SIGNING_KEY_NOT_TRUSTED")),
            ("r10-trust-environment", None),
        ] {
            let (result, ports) = h::flow::run(mode).await;
            let Some(ControlledExecutionError::Runtime(e)) = result.failure() else {
                panic!("{mode}: {:?}", result.failure())
            };
            let RuntimeTerminalKind::Trust(error) = &e.kind else {
                panic!("{mode}: {:?}", e.kind)
            };
            assert_eq!(error.reason_code(), reason, "{mode}");
            if mode == "r10-trust-tenant" {
                assert_eq!(
                    error.to_string(),
                    "trust profile tenant does not match the execution context"
                );
            }
            if mode == "r10-trust-skill" {
                assert_eq!(
                    error.to_string(),
                    "trusted Skill does not match the execution context"
                );
            }
            if reason.is_none() {
                assert_eq!(error.path(), "$.profile.environment");
            }
            assert!(!format!("{e} {e:?}").contains("EXPENSE-TRAVEL"));
            let state = ports.state.lock().unwrap();
            assert_eq!(state.writes, 0);
            assert!(state.requested.is_empty());
            assert!(state.outcomes.is_empty());
            assert!(
                !state
                    .events
                    .iter()
                    .any(|e| matches!(e.as_str(), "policy" | "reserve" | "requested" | "provider"))
            );
            assert!(result.result().is_none());
            assert!(!result.automatic_retry_allowed());
        }
    });
}
#[test]
fn raw_production_write_and_implicit_development_write_are_denied_before_prefix() {
    h::flow::runtime().block_on(async {
        let base = h::base();
        let skill = h::skill(&base);
        let catalog = h::catalog(&base);
        let tools = h::tools(&base, &catalog, "normal");
        let auth = StaticReadAuthorizer::default();
        let sink = NullToolMeasurementSink;
        let clock = h::Clock;
        for (environment, reason) in [
            (RuntimeEnvironment::Production, "TRUST_EVIDENCE_MISSING"),
            (
                RuntimeEnvironment::Development,
                "UNSIGNED_DEVELOPMENT_NOT_ALLOWED",
            ),
        ] {
            let mut options = h::rt_options();
            options.environment = environment;
            let engine = RuntimeEngine::new(&catalog, &tools, &auth, &sink, options);
            let e = engine
                .prepare_controlled(
                    skill.clone(),
                    h::request(&base, "normal"),
                    &clock,
                    &h::checkpoint(),
                    snapshot(limits()),
                )
                .await
                .err()
                .expect("raw WRITE rejected");
            let ControlledExecutionError::Runtime(e) = e else {
                panic!()
            };
            let RuntimeTerminalKind::Trust(e) = e.kind else {
                panic!()
            };
            assert_eq!(e.reason_code(), Some(reason));
        }
    });
}
#[test]
fn explicitly_allowed_unsigned_development_executes_without_production_trust() {
    let (result, ports) = h::flow::runtime().block_on(h::flow::run("r10-dev-unsigned"));
    assert!(result.failure().is_none(), "{:?}", result.failure());
    assert_eq!(ports.state.lock().unwrap().writes, 1);
    assert_eq!(
        result.result().unwrap().status,
        nsl_core::ExecutionStatus::Completed
    );
}
