use super::*;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum NspEnvironment {
    Production,
    Development,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct NspVerificationPolicy {
    environment: NspEnvironment,
    allow_unsigned_development: bool,
}
impl NspVerificationPolicy {
    pub fn new(environment: NspEnvironment, allow_unsigned_development: bool) -> Result<Self> {
        if environment == NspEnvironment::Production && allow_unsigned_development {
            return Err(error(
                NspErrorKind::Configuration,
                "$.policy",
                "unsigned allowance requires development",
            ));
        }
        Ok(Self {
            environment,
            allow_unsigned_development,
        })
    }
    pub fn production() -> Self {
        Self {
            environment: NspEnvironment::Production,
            allow_unsigned_development: false,
        }
    }
    pub fn environment(&self) -> NspEnvironment {
        self.environment
    }
    pub fn allows_unsigned(&self) -> bool {
        self.environment == NspEnvironment::Development && self.allow_unsigned_development
    }
}

/// Privately constructed after content admission and required signature checks.
/// Unsigned development packages remain representable, as in the Oracle; they
/// cannot issue signed package evidence through nsl-trust.
/// ```compile_fail
/// fn replace_signature(p: &mut nsl_package::VerifiedNspPackage) { p.signature = None; }
/// ```
#[derive(Eq, PartialEq)]
pub struct VerifiedNspPackage {
    manifest: NspManifest,
    signature: Option<NspSignatureMetadata>,
    skills: Vec<VerifiedNspSkill>,
}
#[derive(Eq, PartialEq)]
pub struct VerifiedNspSkill {
    member: NspSkill,
    package_hash: String,
}
impl VerifiedNspPackage {
    pub fn manifest(&self) -> &NspManifest {
        &self.manifest
    }
    pub fn package_hash(&self) -> &str {
        self.manifest.package_hash()
    }
    pub fn signature(&self) -> Option<&NspSignatureMetadata> {
        self.signature.as_ref()
    }
    pub fn skills(&self) -> &[VerifiedNspSkill] {
        &self.skills
    }
}
impl VerifiedNspSkill {
    pub fn manifest(&self) -> &NspSkillManifest {
        &self.member.manifest
    }
    pub fn skill(&self) -> &SkillObject {
        &self.member.skill
    }
    pub fn artifact(&self) -> &[u8] {
        &self.member.artifact
    }
    pub fn package_hash(&self) -> &str {
        &self.package_hash
    }
}
impl fmt::Debug for VerifiedNspPackage {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("VerifiedNspPackage")
            .field("package_hash", &self.package_hash())
            .field("skills", &self.skills.len())
            .finish_non_exhaustive()
    }
}
impl fmt::Debug for VerifiedNspSkill {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("VerifiedNspSkill")
            .field("package_hash", &self.package_hash)
            .finish_non_exhaustive()
    }
}
pub struct NspVerifier<'a> {
    policy: NspVerificationPolicy,
    limits: NspCodecLimits,
    signature_verifier: Option<&'a dyn NspSignatureVerifier>,
}
impl<'a> NspVerifier<'a> {
    pub fn new(
        policy: NspVerificationPolicy,
        limits: NspCodecLimits,
        signature_verifier: Option<&'a dyn NspSignatureVerifier>,
    ) -> Self {
        Self {
            policy,
            limits,
            signature_verifier,
        }
    }
    pub fn verify(&self, bytes: &[u8]) -> Result<VerifiedNspPackage> {
        let decoded = NspCodec::decode_with_admission(bytes, self.limits, |signature| {
            if signature.is_none() && !self.policy.allows_unsigned() {
                return Err(error(
                    NspErrorKind::SignatureRequired,
                    "$.signature",
                    "signature required by policy",
                ));
            }
            Ok(())
        })?;
        if let Some(signature) = &decoded.signature {
            let verifier = self.signature_verifier.ok_or_else(|| {
                error(
                    NspErrorKind::SignatureVerifierRequired,
                    "$.signature",
                    "signature verifier required",
                )
            })?;
            if !signature.verify(verifier, self.limits.manifest)? {
                return Err(error(
                    NspErrorKind::InvalidSignature,
                    "$.signature",
                    "signature invalid or untrusted",
                ));
            }
        }
        let package_hash = decoded.manifest.package_hash().to_string();
        Ok(VerifiedNspPackage {
            manifest: decoded.manifest,
            signature: decoded.signature,
            skills: decoded
                .skills
                .into_iter()
                .map(|member| VerifiedNspSkill {
                    member,
                    package_hash: package_hash.clone(),
                })
                .collect(),
        })
    }
}
