#![forbid(unsafe_code)]
mod preflight;
pub use preflight::*;

use nsl_core::{PayloadHash, UtcInstant, ValueData, ensure_no_credential_material};
use nsl_ir::{NsoCodec, NsoCodecError, NsoLimits, SkillObject, artifact_sha256};
use nsl_package::VerifiedNspPackage;
use std::{fmt, str::FromStr, sync::Arc};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum PackageTrustErrorKind {
    InvalidField,
    CredentialMaterial,
    UnsignedPackage,
    InvalidArtifact,
    ArtifactMismatch,
    ResourceLimit,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PackageTrustError {
    pub kind: PackageTrustErrorKind,
    pub path: &'static str,
}
impl fmt::Display for PackageTrustError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "invalid package trust at {}: {:?}", self.path, self.kind)
    }
}
impl std::error::Error for PackageTrustError {}
type Result<T> = std::result::Result<T, PackageTrustError>;
fn error(kind: PackageTrustErrorKind, path: &'static str) -> PackageTrustError {
    PackageTrustError { kind, path }
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum TrustStatus {
    Verified,
    Unverified,
    Revoked,
}
impl TrustStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Verified => "VERIFIED",
            Self::Unverified => "UNVERIFIED",
            Self::Revoked => "REVOKED",
        }
    }
}
impl FromStr for TrustStatus {
    type Err = PackageTrustError;
    fn from_str(s: &str) -> Result<Self> {
        match s {
            "VERIFIED" => Ok(Self::Verified),
            "UNVERIFIED" => Ok(Self::Unverified),
            "REVOKED" => Ok(Self::Revoked),
            _ => Err(error(PackageTrustErrorKind::InvalidField, "$.trust_status")),
        }
    }
}
/// Validated evidence value model. It alone is not a package-membership proof.
/// Only trusted_artifacts can attach signed evidence to an artifact capability.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PackageTrustEvidence {
    package_id: String,
    package_hash: PayloadHash,
    publisher_id: String,
    signing_key_id: String,
    verified_at: UtcInstant,
    trust_status: TrustStatus,
    trust_policy_id: String,
}
impl PackageTrustEvidence {
    pub fn new(
        package_id: String,
        package_hash: &str,
        publisher_id: String,
        signing_key_id: String,
        verified_at: UtcInstant,
        trust_status: TrustStatus,
        trust_policy_id: String,
    ) -> Result<Self> {
        let package_hash = hash(package_hash, "$.package_hash")?;
        if package_id != format!("nsp:{package_hash}") {
            return Err(error(PackageTrustErrorKind::InvalidField, "$.package_id"));
        }
        required_text(&publisher_id, "$.publisher_id")?;
        required_text(&signing_key_id, "$.signing_key_id")?;
        required_text(&trust_policy_id, "$.trust_policy_id")?;
        Ok(Self {
            package_id,
            package_hash,
            publisher_id,
            signing_key_id,
            verified_at,
            trust_status,
            trust_policy_id,
        })
    }
    pub fn verified(
        package_hash: &str,
        publisher_id: String,
        signing_key_id: String,
        verified_at: UtcInstant,
        trust_policy_id: String,
    ) -> Result<Self> {
        Self::new(
            package_id_for(package_hash)?,
            package_hash,
            publisher_id,
            signing_key_id,
            verified_at,
            TrustStatus::Verified,
            trust_policy_id,
        )
    }
    pub fn package_id(&self) -> &str {
        &self.package_id
    }
    pub fn package_hash(&self) -> &PayloadHash {
        &self.package_hash
    }
    pub fn publisher_id(&self) -> &str {
        &self.publisher_id
    }
    pub fn signing_key_id(&self) -> &str {
        &self.signing_key_id
    }
    pub fn verified_at(&self) -> UtcInstant {
        self.verified_at
    }
    pub fn trust_status(&self) -> TrustStatus {
        self.trust_status
    }
    pub fn trust_policy_id(&self) -> &str {
        &self.trust_policy_id
    }
    pub fn to_data(&self) -> ValueData {
        ValueData::Object(
            [
                ("package_id", self.package_id.clone()),
                ("package_hash", self.package_hash.to_string()),
                ("publisher_id", self.publisher_id.clone()),
                ("signing_key_id", self.signing_key_id.clone()),
                ("verified_at", self.verified_at.to_string()),
                ("trust_status", self.trust_status.as_str().into()),
                ("trust_policy_id", self.trust_policy_id.clone()),
            ]
            .into_iter()
            .map(|(k, v)| (k.into(), ValueData::String(v)))
            .collect(),
        )
    }
}
pub fn package_id_for(package_hash: &str) -> Result<String> {
    Ok(format!("nsp:{}", hash(package_hash, "$.package_hash")?))
}
fn required_text(s: &str, path: &'static str) -> Result<()> {
    if s.chars()
        .all(|c| c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c))
    {
        return Err(error(PackageTrustErrorKind::InvalidField, path));
    }
    ensure_no_credential_material(&ValueData::String(s.into()))
        .map_err(|_| error(PackageTrustErrorKind::CredentialMaterial, path))
}
fn hash(s: &str, path: &'static str) -> Result<PayloadHash> {
    required_text(s, path)?;
    s.parse()
        .map_err(|_| error(PackageTrustErrorKind::InvalidField, path))
}
/// Immutable canonical artifact. Signed provenance can only come from a verified
/// package; arbitrary evidence values cannot be attached to a different skill.
/// ```compile_fail
/// fn replace_trust(a: &mut nsl_trust::VerifiedSkillArtifact) { a.trust = None; }
/// ```
#[derive(Clone, Eq, PartialEq)]
pub struct VerifiedSkillArtifact {
    skill: SkillObject,
    artifact: Vec<u8>,
    artifact_hash: PayloadHash,
    trust: Option<Arc<PackageTrustEvidence>>,
}
impl VerifiedSkillArtifact {
    /// Canonical admission without any signed package trust, for legacy/read use.
    pub fn untrusted(skill: SkillObject, artifact_hash: &str, l: NsoLimits) -> Result<Self> {
        let artifact_hash = hash(artifact_hash, "$.artifact_hash")?;
        let artifact = NsoCodec::encode_with_limits(&skill, l).map_err(|e| {
            error(
                if matches!(e, NsoCodecError::Limit(_)) {
                    PackageTrustErrorKind::ResourceLimit
                } else {
                    PackageTrustErrorKind::InvalidArtifact
                },
                "$.artifact",
            )
        })?;
        if artifact_sha256(&artifact) != artifact_hash {
            return Err(error(
                PackageTrustErrorKind::ArtifactMismatch,
                "$.artifact_hash",
            ));
        }
        Ok(Self {
            skill,
            artifact,
            artifact_hash,
            trust: None,
        })
    }
    pub fn skill(&self) -> &SkillObject {
        &self.skill
    }
    pub fn artifact(&self) -> &[u8] {
        &self.artifact
    }
    pub fn artifact_hash(&self) -> &PayloadHash {
        &self.artifact_hash
    }
    pub fn semantic_hash(&self) -> &PayloadHash {
        &self.skill.semantic_hash
    }
    pub fn trust(&self) -> Option<&PackageTrustEvidence> {
        self.trust.as_deref()
    }
}
impl fmt::Debug for VerifiedSkillArtifact {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("VerifiedSkillArtifact")
            .field("artifact_hash", &self.artifact_hash)
            .finish_non_exhaustive()
    }
}
/// Publisher/policy/time are explicit trusted-host claims, as in the Oracle;
/// current publisher/key/profile authorization remains the R10-S05 boundary.
pub fn trust_evidence(
    package: &VerifiedNspPackage,
    publisher_id: String,
    trust_policy_id: String,
    verified_at: UtcInstant,
) -> Result<PackageTrustEvidence> {
    let signature = package
        .signature()
        .ok_or_else(|| error(PackageTrustErrorKind::UnsignedPackage, "$.signature"))?;
    // Package hash, signature hash and every member hash were admitted together
    // by NspVerifier. Its private constructors make replacement unrepresentable.
    PackageTrustEvidence::verified(
        package.package_hash(),
        publisher_id,
        signature.key_id().into(),
        verified_at,
        trust_policy_id,
    )
}
pub fn trusted_artifacts(
    package: &VerifiedNspPackage,
    publisher_id: String,
    trust_policy_id: String,
    verified_at: UtcInstant,
) -> Result<Vec<VerifiedSkillArtifact>> {
    let evidence = Arc::new(trust_evidence(
        package,
        publisher_id,
        trust_policy_id,
        verified_at,
    )?);
    Ok(package
        .skills()
        .iter()
        .map(|s| VerifiedSkillArtifact {
            skill: s.skill().clone(),
            artifact: s.artifact().to_vec(),
            artifact_hash: artifact_sha256(s.artifact()),
            trust: Some(evidence.clone()),
        })
        .collect())
}
