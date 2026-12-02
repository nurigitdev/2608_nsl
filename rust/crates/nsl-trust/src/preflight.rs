use crate::{PackageTrustErrorKind, TrustStatus, VerifiedSkillArtifact, hash, required_text};
use nsl_core::{ToolCapability, UtcInstant, ValueData};
use nsl_ir::{
    ExpressionKind, NsoCodec, NsoCodecError, NsoLimits, SkillObject, StatementKind, artifact_sha256,
};
pub use nsl_package::NspEnvironment as TrustEnvironment;
use std::{collections::BTreeSet, fmt};
pub const MAX_TRUST_AGE_SECONDS: i64 = 31_536_000;

#[derive(Clone, Eq, PartialEq)]
pub struct ExecutionTrustProfileSpec {
    pub tenant_id: String,
    pub environment: TrustEnvironment,
    pub trust_policy_id: Option<String>,
    pub expected_package_id: Option<String>,
    pub expected_artifact_hash: Option<String>,
    pub expected_semantic_hash: Option<String>,
    pub trusted_publisher_ids: BTreeSet<String>,
    pub trusted_signing_key_ids: BTreeSet<String>,
    pub max_trust_age_seconds: Option<i64>,
    pub allow_unsigned_development: bool,
}
impl fmt::Debug for ExecutionTrustProfileSpec {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("ExecutionTrustProfileSpec")
            .field("environment", &self.environment)
            .field("publishers", &self.trusted_publisher_ids.len())
            .field("keys", &self.trusted_signing_key_ids.len())
            .finish_non_exhaustive()
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct TrustProfileError {
    pub path: &'static str,
    pub credential: bool,
    pub invalid_set: bool,
}
impl fmt::Display for TrustProfileError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "invalid execution trust profile at {}", self.path)
    }
}
impl std::error::Error for TrustProfileError {}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ExecutionTrustProfile {
    spec: ExecutionTrustProfileSpec,
}
impl ExecutionTrustProfile {
    pub fn new(spec: ExecutionTrustProfileSpec) -> Result<Self, TrustProfileError> {
        let bad = |path| TrustProfileError {
            path,
            credential: false,
            invalid_set: false,
        };
        text(&spec.tenant_id, "$.tenant_id")?;
        for (set, path) in [
            (&spec.trusted_publisher_ids, "$.trusted_publisher_ids"),
            (&spec.trusted_signing_key_ids, "$.trusted_signing_key_ids"),
        ] {
            for value in set {
                // Oracle's frozenset boundary checks nonblank strings. Its
                // credential walker does not traverse frozensets. Preserve
                // that constructor behavior; actual trust IDs are separately
                // screened by PackageTrustEvidence. Never echo allowlist data.
                if value
                    .chars()
                    .all(|c| c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c))
                {
                    return Err(TrustProfileError {
                        path,
                        credential: false,
                        invalid_set: true,
                    });
                }
            }
        }
        if spec
            .max_trust_age_seconds
            .is_some_and(|v| !(1..=MAX_TRUST_AGE_SECONDS).contains(&v))
        {
            return Err(bad("$.max_trust_age_seconds"));
        }
        let production = spec.environment == TrustEnvironment::Production;
        for (value, path, is_hash) in [
            (&spec.trust_policy_id, "$.trust_policy_id", false),
            (&spec.expected_package_id, "$.expected_package_id", false),
            (
                &spec.expected_artifact_hash,
                "$.expected_artifact_hash",
                true,
            ),
            (
                &spec.expected_semantic_hash,
                "$.expected_semantic_hash",
                true,
            ),
        ] {
            match value {
                Some(value) if is_hash => {
                    hash(value, path).map_err(|e| TrustProfileError {
                        path,
                        credential: e.kind == PackageTrustErrorKind::CredentialMaterial,
                        invalid_set: false,
                    })?;
                }
                Some(value) => text(value, path)?,
                None if production => return Err(bad(path)),
                None => {}
            }
        }
        if production {
            for (empty, path) in [
                (
                    spec.trusted_publisher_ids.is_empty(),
                    "$.trusted_publisher_ids",
                ),
                (
                    spec.trusted_signing_key_ids.is_empty(),
                    "$.trusted_signing_key_ids",
                ),
                (
                    spec.max_trust_age_seconds.is_none(),
                    "$.max_trust_age_seconds",
                ),
                (
                    spec.allow_unsigned_development,
                    "$.allow_unsigned_development",
                ),
            ] {
                if empty {
                    return Err(bad(path));
                }
            }
        }
        Ok(Self { spec })
    }
    pub fn development(tenant_id: String, allow_unsigned: bool) -> Result<Self, TrustProfileError> {
        Self::new(ExecutionTrustProfileSpec {
            tenant_id,
            environment: TrustEnvironment::Development,
            trust_policy_id: None,
            expected_package_id: None,
            expected_artifact_hash: None,
            expected_semantic_hash: None,
            trusted_publisher_ids: BTreeSet::new(),
            trusted_signing_key_ids: BTreeSet::new(),
            max_trust_age_seconds: None,
            allow_unsigned_development: allow_unsigned,
        })
    }
    pub fn spec(&self) -> &ExecutionTrustProfileSpec {
        &self.spec
    }
}
fn text(v: &str, path: &'static str) -> Result<(), TrustProfileError> {
    required_text(v, path).map_err(|e| TrustProfileError {
        path,
        credential: e.kind == PackageTrustErrorKind::CredentialMaterial,
        invalid_set: false,
    })
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum PreflightReason {
    ArtifactInvalid,
    ArtifactHashMismatch,
    SemanticHashMismatch,
    TrustEvidenceMissing,
    UnsignedDevelopmentNotAllowed,
    TrustNotVerified,
    PackageIdMismatch,
    PackageBindingMismatch,
    ArtifactBindingMismatch,
    SemanticBindingMismatch,
    TrustPolicyMismatch,
    PublisherNotTrusted,
    SigningKeyNotTrusted,
    TrustEvidenceFromFuture,
    TrustEvidenceStale,
    TrustTenantBindingMismatch,
    TrustSkillBindingMismatch,
}
impl PreflightReason {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::ArtifactInvalid => "ARTIFACT_INVALID",
            Self::ArtifactHashMismatch => "ARTIFACT_HASH_MISMATCH",
            Self::SemanticHashMismatch => "SEMANTIC_HASH_MISMATCH",
            Self::TrustEvidenceMissing => "TRUST_EVIDENCE_MISSING",
            Self::UnsignedDevelopmentNotAllowed => "UNSIGNED_DEVELOPMENT_NOT_ALLOWED",
            Self::TrustNotVerified => "TRUST_NOT_VERIFIED",
            Self::PackageIdMismatch => "PACKAGE_ID_MISMATCH",
            Self::PackageBindingMismatch => "PACKAGE_BINDING_MISMATCH",
            Self::ArtifactBindingMismatch => "ARTIFACT_BINDING_MISMATCH",
            Self::SemanticBindingMismatch => "SEMANTIC_BINDING_MISMATCH",
            Self::TrustPolicyMismatch => "TRUST_POLICY_MISMATCH",
            Self::PublisherNotTrusted => "PUBLISHER_NOT_TRUSTED",
            Self::SigningKeyNotTrusted => "SIGNING_KEY_NOT_TRUSTED",
            Self::TrustEvidenceFromFuture => "TRUST_EVIDENCE_FROM_FUTURE",
            Self::TrustEvidenceStale => "TRUST_EVIDENCE_STALE",
            Self::TrustTenantBindingMismatch => "TRUST_TENANT_BINDING_MISMATCH",
            Self::TrustSkillBindingMismatch => "TRUST_SKILL_BINDING_MISMATCH",
        }
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub enum TrustPreflightError {
    Blocked(PreflightReason),
    ExpiryOverflow { path: &'static str },
    ResourceLimit { path: &'static str },
    Binding { path: &'static str },
}
impl TrustPreflightError {
    pub fn reason_code(&self) -> Option<&'static str> {
        if let Self::Blocked(r) = self {
            Some(r.as_str())
        } else {
            None
        }
    }
    pub fn path(&self) -> &'static str {
        match self {
            Self::Blocked(_) => "$.trust",
            Self::ExpiryOverflow { path }
            | Self::ResourceLimit { path }
            | Self::Binding { path } => path,
        }
    }
}
impl fmt::Display for TrustPreflightError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        if let Self::Blocked(r) = self {
            return f.write_str(match r {
                PreflightReason::ArtifactInvalid => "Skill artifact is not canonical",
                PreflightReason::ArtifactHashMismatch => {
                    "Skill artifact hash does not match canonical content"
                }
                PreflightReason::SemanticHashMismatch => {
                    "Skill semantic hash does not match canonical semantics"
                }
                PreflightReason::TrustEvidenceMissing => {
                    "Production WRITE requires verified package trust evidence"
                }
                PreflightReason::UnsignedDevelopmentNotAllowed => {
                    "unsigned development WRITE is not allowed by the profile"
                }
                PreflightReason::TrustNotVerified => "package trust evidence is not verified",
                PreflightReason::PackageIdMismatch => "package trust identity is inconsistent",
                PreflightReason::PackageBindingMismatch => {
                    "package trust evidence does not match the execution profile"
                }
                PreflightReason::ArtifactBindingMismatch => {
                    "artifact does not match the execution profile"
                }
                PreflightReason::SemanticBindingMismatch => {
                    "semantic identity does not match the execution profile"
                }
                PreflightReason::TrustPolicyMismatch => {
                    "trust policy does not match the execution profile"
                }
                PreflightReason::PublisherNotTrusted => {
                    "publisher is not trusted by the execution profile"
                }
                PreflightReason::SigningKeyNotTrusted => {
                    "signing key is not trusted by the execution profile"
                }
                PreflightReason::TrustEvidenceFromFuture => {
                    "trust evidence verification time is in the future"
                }
                PreflightReason::TrustEvidenceStale => "trust evidence is no longer current",
                PreflightReason::TrustTenantBindingMismatch => {
                    "trust profile tenant does not match the execution context"
                }
                PreflightReason::TrustSkillBindingMismatch => {
                    "trusted Skill does not match the execution context"
                }
            });
        }
        write!(
            f,
            "runtime trust preflight rejected at {}{}",
            self.path(),
            self.reason_code()
                .map(|v| format!(": {v}"))
                .unwrap_or_default()
        )
    }
}
impl std::error::Error for TrustPreflightError {}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum TrustPreflightStatus {
    Verified,
    NotRequired,
}
impl TrustPreflightStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Verified => "VERIFIED",
            Self::NotRequired => "NOT_REQUIRED",
        }
    }
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct TrustPreflightEvidence {
    tenant_id: String,
    environment: TrustEnvironment,
    status: TrustPreflightStatus,
    checked_at: UtcInstant,
    artifact_hash: String,
    skill_semantic_hash: String,
    package_id: Option<String>,
    trust_policy_id: Option<String>,
}
impl TrustPreflightEvidence {
    pub fn tenant_id(&self) -> &str {
        &self.tenant_id
    }
    pub fn environment(&self) -> TrustEnvironment {
        self.environment
    }
    pub fn status(&self) -> TrustPreflightStatus {
        self.status
    }
    pub fn checked_at(&self) -> UtcInstant {
        self.checked_at
    }
    pub fn artifact_hash(&self) -> &str {
        &self.artifact_hash
    }
    pub fn skill_semantic_hash(&self) -> &str {
        &self.skill_semantic_hash
    }
    pub fn package_id(&self) -> Option<&str> {
        self.package_id.as_deref()
    }
    pub fn trust_policy_id(&self) -> Option<&str> {
        self.trust_policy_id.as_deref()
    }
    pub fn to_data(&self) -> ValueData {
        let text = |v: String| ValueData::String(v);
        ValueData::Object(
            [
                ("tenant_id", text(self.tenant_id.clone())),
                (
                    "environment",
                    text(
                        match self.environment {
                            TrustEnvironment::Production => "PRODUCTION",
                            TrustEnvironment::Development => "DEVELOPMENT",
                        }
                        .into(),
                    ),
                ),
                ("status", text(self.status.as_str().into())),
                ("checked_at", text(self.checked_at.to_string())),
                ("artifact_hash", text(self.artifact_hash.clone())),
                (
                    "skill_semantic_hash",
                    text(self.skill_semantic_hash.clone()),
                ),
                (
                    "package_id",
                    self.package_id.clone().map_or(ValueData::Null, text),
                ),
                (
                    "trust_policy_id",
                    self.trust_policy_id.clone().map_or(ValueData::Null, text),
                ),
            ]
            .into_iter()
            .map(|(k, v)| (k.into(), v))
            .collect(),
        )
    }
}
pub struct RuntimePreflightValidator;
impl RuntimePreflightValidator {
    pub fn validate(
        artifact: &VerifiedSkillArtifact,
        profile: &ExecutionTrustProfile,
        now: UtcInstant,
        limits: NsoLimits,
    ) -> Result<TrustPreflightEvidence, TrustPreflightError> {
        let p = profile.spec();
        let canonical = NsoCodec::encode_with_limits(artifact.skill(), limits).map_err(encoding)?;
        let semantic = artifact
            .skill()
            .compute_semantic_sha256_with_limits(limits)
            .map_err(encoding)?;
        if artifact_sha256(&canonical) != *artifact.artifact_hash() {
            return Err(blocked(PreflightReason::ArtifactHashMismatch));
        }
        if semantic != *artifact.semantic_hash() {
            return Err(blocked(PreflightReason::SemanticHashMismatch));
        }
        let trust = artifact.trust();
        if let Some(t) = trust {
            for (bad, reason) in [
                (
                    t.trust_status() != TrustStatus::Verified,
                    PreflightReason::TrustNotVerified,
                ),
                (
                    t.package_id() != format!("nsp:{}", t.package_hash()),
                    PreflightReason::PackageIdMismatch,
                ),
                (
                    p.expected_package_id
                        .as_ref()
                        .is_some_and(|v| v != t.package_id()),
                    PreflightReason::PackageBindingMismatch,
                ),
                (
                    p.expected_artifact_hash
                        .as_ref()
                        .is_some_and(|v| v != artifact.artifact_hash().as_str()),
                    PreflightReason::ArtifactBindingMismatch,
                ),
                (
                    p.expected_semantic_hash
                        .as_ref()
                        .is_some_and(|v| v != artifact.semantic_hash().as_str()),
                    PreflightReason::SemanticBindingMismatch,
                ),
                (
                    p.trust_policy_id
                        .as_ref()
                        .is_some_and(|v| v != t.trust_policy_id()),
                    PreflightReason::TrustPolicyMismatch,
                ),
                (
                    !p.trusted_publisher_ids.is_empty()
                        && !p.trusted_publisher_ids.contains(t.publisher_id()),
                    PreflightReason::PublisherNotTrusted,
                ),
                (
                    !p.trusted_signing_key_ids.is_empty()
                        && !p.trusted_signing_key_ids.contains(t.signing_key_id()),
                    PreflightReason::SigningKeyNotTrusted,
                ),
                (
                    now < t.verified_at(),
                    PreflightReason::TrustEvidenceFromFuture,
                ),
            ] {
                if bad {
                    return Err(blocked(reason));
                }
            }
            if let Some(age) = p.max_trust_age_seconds {
                let expires = t.verified_at().ordinal_microseconds() + age * 1_000_000;
                if expires > UtcInstant::MAX_ORDINAL_MICROSECONDS {
                    return Err(TrustPreflightError::ExpiryOverflow {
                        path: "$.trust.verified_at",
                    });
                }
                if now.ordinal_microseconds() >= expires {
                    return Err(blocked(PreflightReason::TrustEvidenceStale));
                }
            }
        } else if contains_write(artifact.skill()) {
            if p.environment == TrustEnvironment::Production {
                return Err(blocked(PreflightReason::TrustEvidenceMissing));
            }
            if !p.allow_unsigned_development {
                return Err(blocked(PreflightReason::UnsignedDevelopmentNotAllowed));
            }
        }
        Ok(TrustPreflightEvidence {
            tenant_id: p.tenant_id.clone(),
            environment: p.environment,
            status: if trust.is_some() {
                TrustPreflightStatus::Verified
            } else {
                TrustPreflightStatus::NotRequired
            },
            checked_at: now,
            artifact_hash: artifact.artifact_hash().to_string(),
            skill_semantic_hash: artifact.semantic_hash().to_string(),
            package_id: trust.map(|v| v.package_id().into()),
            trust_policy_id: trust.map(|v| v.trust_policy_id().into()),
        })
    }
}
fn blocked(reason: PreflightReason) -> TrustPreflightError {
    TrustPreflightError::Blocked(reason)
}
fn encoding(error: NsoCodecError) -> TrustPreflightError {
    if matches!(error, NsoCodecError::Limit(_)) {
        TrustPreflightError::ResourceLimit { path: "$.artifact" }
    } else {
        blocked(PreflightReason::ArtifactInvalid)
    }
}
pub fn contains_write(skill: &SkillObject) -> bool {
    if skill
        .required_tools
        .iter()
        .any(|r| r.kind.capability() == ToolCapability::Write)
    {
        return true;
    }
    let mut pending = skill.body.iter().collect::<Vec<_>>();
    while let Some(s) = pending.pop() {
        match &s.kind {
            StatementKind::Let { value, .. } if matches!(value.kind, ExpressionKind::Write(_)) => {
                return true;
            }
            StatementKind::Foreach { body, .. } => pending.extend(body),
            _ => {}
        }
    }
    false
}

#[cfg(test)]
#[path = "../tests/preflight_support/internal.rs"]
mod tests;
