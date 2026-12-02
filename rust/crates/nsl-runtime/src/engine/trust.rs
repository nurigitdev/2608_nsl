use super::*;
use nsl_core::UtcInstant;
use nsl_trust::{
    ExecutionTrustProfile, PreflightReason, RuntimePreflightValidator, TrustEnvironment,
    TrustPreflightError, TrustPreflightEvidence, VerifiedSkillArtifact, contains_write,
};

/// Trusted host inputs; private data cannot be swapped after construction.
#[derive(Clone)]
pub struct RuntimeTrustConfiguration {
    artifact: Arc<VerifiedSkillArtifact>,
    profile: Arc<ExecutionTrustProfile>,
    checked_at: UtcInstant,
}
impl RuntimeTrustConfiguration {
    pub fn new(
        artifact: Arc<VerifiedSkillArtifact>,
        profile: Arc<ExecutionTrustProfile>,
        checked_at: UtcInstant,
    ) -> Self {
        Self {
            artifact,
            profile,
            checked_at,
        }
    }
}
impl RuntimeEngine<'_> {
    pub fn with_trust(mut self, configuration: RuntimeTrustConfiguration) -> Self {
        self.trust = Some(configuration);
        self
    }
    pub(super) fn validate_trust(
        &self,
        skill: &SkillObject,
        tenant: &str,
        now: Option<UtcInstant>,
    ) -> Result<Option<TrustPreflightEvidence>, TrustPreflightError> {
        let environment = match self.options.environment {
            RuntimeEnvironment::Production => TrustEnvironment::Production,
            RuntimeEnvironment::Development => TrustEnvironment::Development,
        };
        let Some(config) = &self.trust else {
            return if contains_write(skill) {
                Err(TrustPreflightError::Blocked(
                    if environment == TrustEnvironment::Production {
                        PreflightReason::TrustEvidenceMissing
                    } else {
                        PreflightReason::UnsignedDevelopmentNotAllowed
                    },
                ))
            } else {
                Ok(None)
            };
        };
        if config.profile.spec().environment != environment {
            return Err(TrustPreflightError::Binding {
                path: "$.profile.environment",
            });
        }
        let evidence = RuntimePreflightValidator::validate(
            &config.artifact,
            &config.profile,
            now.unwrap_or(config.checked_at),
            self.options.nso_limits,
        )?;
        if evidence.tenant_id() != tenant {
            return Err(TrustPreflightError::Blocked(
                PreflightReason::TrustTenantBindingMismatch,
            ));
        }
        // Bind the actual execution object, including version/build/artifact
        // identity. No arbitrary SkillObject can borrow a different proof.
        if skill != config.artifact.skill() {
            return Err(TrustPreflightError::Blocked(
                PreflightReason::TrustSkillBindingMismatch,
            ));
        }
        Ok(Some(evidence))
    }
}
