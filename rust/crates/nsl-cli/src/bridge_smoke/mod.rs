//! R12-S05 synthetic acceptance host. Entirely absent from default builds.
//! This is one allowlisted scenario, not a configurable production WRITE host.
mod data;
mod ports;
use crate::{
    config,
    host::{asset, package_limits},
    protocol::*,
};
use nsl_contract::ToolContractCatalog;
use nsl_core::*;
use nsl_integration::SkillExecutionJob;
use nsl_package::*;
use nsl_runtime::*;
use nsl_trust::*;
use nsl_write::*;
pub use ports::SmokeObservation;
use std::{
    collections::BTreeSet,
    sync::{Arc, Mutex},
};
const FIXTURE: &[u8] = include_bytes!("../../tests/fixtures/bridge/controlled.json");
const JOB: &[u8] = include_bytes!("../../tests/fixtures/bridge/job.json");
#[derive(Clone)]
struct Clock;
impl RuntimeClock for Clock {
    fn monotonic_ns(&self) -> Integer {
        1_000_000_000.into()
    }
}
pub struct ControlledMockHost {
    artifact: Arc<VerifiedSkillArtifact>,
    profile: Arc<ExecutionTrustProfile>,
    catalog: ToolContractCatalog,
    tools: MockToolExecutor,
    fixture: ValueData,
    observation: Mutex<SmokeObservation>,
}
impl ControlledMockHost {
    pub fn from_profile(bytes: &[u8], source: &dyn crate::AssetSource) -> Result<Self> {
        let d = config::json(bytes, crate::host::MAX_PROFILE_BYTES)?;
        let o = config::exact(
            &d,
            &[
                "format",
                "schema_version",
                "mode",
                "package",
                "trust",
                "evidence",
            ],
            &[],
        )?;
        config::tag(&d, "NEX-NSL-RUNNER-HOST")?;
        if config::string(&o["mode"])? != "CONTROLLED_WRITE_MOCK" {
            return Err(config::bad());
        }
        let evidence = asset(source, &o["evidence"])?;
        // Validate credentials/size/depth before comparing. Only this explicit synthetic
        // evidence set can create mock proof/durability ports. No user data is projected
        // through the infallible embedded-fixture helpers.
        let fixture = config::json(&evidence, nsl_integration::MAX_INTEGRATION_DOCUMENT_BYTES)?;
        if evidence != FIXTURE {
            return Err(config::bad());
        }
        let (allow, keys) = config::trust(&config::json(
            &asset(source, &o["trust"])?,
            nsl_integration::MAX_INTEGRATION_DOCUMENT_BYTES,
        )?)?;
        if allow {
            return Err(config::bad());
        }
        let raw = asset(source, &o["package"])?;
        let verified = NspVerifier::new(
            NspVerificationPolicy::production(),
            package_limits(),
            Some(&keys),
        )
        .verify(&raw)
        .map_err(|_| config::bad())?;
        let at = data::instant(&fixture, "now");
        let mut artifacts = trusted_artifacts(
            &verified,
            "synthetic-runner-publisher".into(),
            "synthetic-runner-policy".into(),
            at,
        )
        .map_err(|_| config::bad())?;
        if artifacts.len() != 1 {
            return Err(config::bad());
        }
        let artifact = Arc::new(artifacts.remove(0));
        let expected = SkillExecutionJob::from_bytes(JOB, runner_limits()).expect("embedded Job");
        let s = expected.spec();
        if artifact.skill().skill_id != s.skill_id
            || artifact.skill().skill_version != s.skill_version
            || artifact.semantic_hash().as_str() != s.expected_semantic_hash
        {
            return Err(RunnerError(RunnerErrorKind::Identity));
        }
        let profile = ExecutionTrustProfile::new(ExecutionTrustProfileSpec {
            tenant_id: data::get(
                data::field(data::field(&fixture, "request"), "principal"),
                "tenant_id",
            )
            .into(),
            environment: TrustEnvironment::Production,
            trust_policy_id: Some("synthetic-runner-policy".into()),
            expected_package_id: Some(
                artifact
                    .trust()
                    .expect("signed admission")
                    .package_id()
                    .into(),
            ),
            expected_artifact_hash: Some(artifact.artifact_hash().to_string()),
            expected_semantic_hash: Some(artifact.semantic_hash().to_string()),
            trusted_publisher_ids: BTreeSet::from(["synthetic-runner-publisher".into()]),
            trusted_signing_key_ids: BTreeSet::from(["synthetic-runner-key".into()]),
            max_trust_age_seconds: Some(MAX_TRUST_AGE_SECONDS),
            allow_unsigned_development: false,
        })
        .map_err(|_| config::bad())?;
        let catalog = data::catalog(&fixture);
        let handlers = config::fixtures(data::field(&fixture, "reads"), &catalog)?;
        let tools =
            MockToolExecutor::new(catalog.clone(), handlers, runner_limits().max_decimal_bytes);
        Ok(Self {
            artifact,
            profile: Arc::new(profile),
            catalog,
            tools,
            fixture,
            observation: Mutex::new(SmokeObservation::default()),
        })
    }
    pub fn observation(&self) -> SmokeObservation {
        self.observation
            .lock()
            .expect("private observation")
            .clone()
    }
    async fn run(&self, job: &SkillExecutionJob) -> Result<ExecutionResult> {
        let b = &self.fixture;
        // Exact host-owned Job binding includes principal/scopes/provenance/policy.
        // Project the actual admitted Job; only the separately explicit business ID
        // is added. It is never derived from execution_id.
        if job.to_bytes() != JOB {
            return Err(RunnerError(RunnerErrorKind::Identity));
        }
        let original = job.to_runtime_request().map_err(|_| config::bad())?;
        let request = ExecutionRequest::new(
            original.identity().execution_id().into(),
            original.inputs().clone(),
            original.runtime_context().clone(),
            original.security_context().clone(),
            Some(data::get(data::field(b, "request"), "business_operation_id").into()),
        )
        .map_err(|_| config::bad())?;
        let auth = StaticReadAuthorizer::default();
        let measurements = NullToolMeasurementSink;
        let engine = RuntimeEngine::new(
            &self.catalog,
            &self.tools,
            &auth,
            &measurements,
            RuntimeOptions {
                nso_limits: package_limits().nso,
                max_decimal_bytes: runner_limits().max_decimal_bytes,
                environment: RuntimeEnvironment::Production,
            },
        )
        .with_trust(RuntimeTrustConfiguration::new(
            self.artifact.clone(),
            self.profile.clone(),
            data::instant(b, "now"),
        ));
        let skill = Arc::new(self.artifact.skill().clone());
        let clock = Clock;
        let checkpoints = CheckpointCoordinator::for_oracle(CheckpointLimits {
            outer: data::limits().canonical,
            state: data::limits().canonical,
            max_decimal_bytes: 100_000,
        });
        let mut prefix = engine
            .prepare_controlled(
                skill.clone(),
                request.clone(),
                &clock,
                &checkpoints,
                data::snapshot(data::limits()),
            )
            .await
            .map_err(|_| RunnerError(RunnerErrorKind::Runtime))?;
        let mut pre = PreWriteEvidence::new(
            prefix
                .result()
                .validation
                .clone()
                .ok_or(RunnerError(RunnerErrorKind::Runtime))?,
        );
        pre.runtime_preflight_passed = true;
        pre.current_policy_allowed = true;
        pre.tool_preconditions_passed = true;
        pre.business_preconditions_passed = true;
        pre.intent_binding_valid = true;
        pre.idempotency_ready = true;
        pre.durability_ready = true;
        pre.trust_valid = true;
        pre.replay_live_write_allowed = true;
        let ports = ports::Ports::new(b.clone());
        let suspension = prefix
            .suspend(
                &ApprovalSuspensionCoordinator::new(checkpoints.clone()),
                &data::approval(b),
                &ports,
                &ports,
                &pre,
            )
            .await
            .map_err(|_| RunnerError(RunnerErrorKind::Runtime))?;
        let token = ResumeToken::new(
            original.identity().execution_id().into(),
            request
                .identity()
                .business_operation_id()
                .expect("explicit business identity")
                .into(),
            suspension
                .checkpoint()
                .metadata()
                .checkpoint_version
                .clone(),
            data::evidence(data::field(b, "proof")),
        )
        .map_err(|_| config::bad())?;
        let intent = data::field(b, "intent");
        let payload = data::get(intent, "payload_hash")
            .parse()
            .expect("embedded payload hash");
        let resumed = ApprovalResumeCoordinator::new(checkpoints)
            .resume(
                ApprovalResumeRequest {
                    token: &token,
                    skill,
                    request,
                    approval_id: data::get(intent, "approval_id"),
                    write_node_id: data::get(intent, "node_id"),
                    current_write_intent_hash: data::get(intent, "write_intent_hash"),
                    current_payload_hash: &payload,
                    claim_id: "claim-voucher-0063",
                },
                &ports,
                &ports,
                &RecordedApprovalClock(data::instant(b, "now")),
                clock.clone(),
            )
            .await
            .map_err(|_| RunnerError(RunnerErrorKind::Runtime))?;
        let precondition =
            data::precondition(data::field(b, "precondition")).expect("embedded precondition");
        let provider = data::provider_evidence(b);
        let traces = ["trace-voucher:0063".into()];
        let output = engine
            .execute_approved(
                resumed,
                ControlledWriteServices {
                    policy: &ports,
                    idempotency: &ports,
                    requested: &ports,
                    provider: &ports,
                    outcomes: &ports,
                    verification: Some(&ports),
                },
                ControlledWriteOptions {
                    now: data::instant(b, "now"),
                    required_until: data::instant(b, "required_until"),
                    requested_at: data::instant(b, "now"),
                    recorded_at: data::instant(b, "recorded_at"),
                    invocation_id: "write-invocation-0063",
                    trace_refs: &traces,
                    business_preconditions: &precondition,
                    provider_evidence: &provider,
                    host: ControlledHostEvidence {
                        trust_valid: true,
                        replay_live_write_allowed: true,
                        durability_ready: true,
                        idempotency_ready: true,
                    },
                    cancellation: WriteCancellationSignal::default(),
                    limits: data::snapshot(data::limits()),
                },
            )
            .await;
        let observed = ports.observation();
        *self.observation.lock().expect("private observation") = observed.clone();
        if output.automatic_retry_allowed()
            || observed.writes != 1
            || observed.requested != 1
            || observed.outcomes != 1
            || observed.events
                != [
                    "save",
                    "publish",
                    "claim",
                    "verify",
                    "consume",
                    "policy",
                    "reserve",
                    "requested",
                    "provider",
                    "outcome",
                    "verification",
                ]
        {
            return Err(RunnerError(RunnerErrorKind::Runtime));
        }
        output
            .result()
            .cloned()
            .ok_or(RunnerError(RunnerErrorKind::Runtime))
    }
}
impl JobHost for ControlledMockHost {
    fn execute(&self, job: &SkillExecutionJob) -> Result<ExecutionResult> {
        tokio::runtime::Builder::new_current_thread()
            .enable_time()
            .build()
            .map_err(|_| RunnerError(RunnerErrorKind::Runtime))?
            .block_on(self.run(job))
    }
}

#[cfg(test)]
#[path = "../../tests/internal/private_smoke_host.rs"]
mod r13_s04_tests;
