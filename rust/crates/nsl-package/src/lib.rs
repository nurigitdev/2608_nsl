#![forbid(unsafe_code)]
mod archive;
mod ed25519;
mod manifest;
mod signature;
mod verified;
pub use ed25519::{
    Ed25519PackageSigner, Ed25519TrustStore, NSP_SIGNATURE_ALGORITHM, NspCryptoError,
    NspCryptoErrorKind, NspSignatureVerifier, NspSigner,
};
pub use manifest::{NspManifest, NspSkillManifest};
use nsl_core::{JsonLimit, JsonLimits};
use nsl_ir::{NsoCodec, NsoLimits, SkillObject};
use sha2::{Digest, Sha256};
pub use signature::{NspSignatureMetadata, signature_message};
use std::{collections::BTreeMap, fmt};
pub use verified::{
    NspEnvironment, NspVerificationPolicy, NspVerifier, VerifiedNspPackage, VerifiedNspSkill,
};

/// Positive, inclusive archive budgets. No filesystem extraction is performed.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct NspLimits {
    pub max_package_bytes: usize,
    pub max_members: usize,
    pub max_member_bytes: usize,
    pub max_total_uncompressed_bytes: usize,
}
impl NspLimits {
    pub fn validate(self) -> Result<()> {
        if [
            self.max_package_bytes,
            self.max_members,
            self.max_member_bytes,
            self.max_total_uncompressed_bytes,
        ]
        .contains(&0)
        {
            return Err(error(
                NspErrorKind::Configuration,
                "$.limits",
                "NSP limits must be positive",
            ));
        }
        Ok(())
    }
}
/// JSON/NSO limits stay explicit, as at the underlying Core and IR boundaries.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct NspCodecLimits {
    pub archive: NspLimits,
    pub manifest: JsonLimits,
    pub nso: NsoLimits,
}
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum NspErrorKind {
    Configuration,
    Build,
    InvalidArchive,
    PackageLimit,
    UnsafeMemberPath,
    InvalidManifest,
    ContentMismatch,
    InvalidSignatureMetadata,
    SignatureRequired,
    SignatureVerifierRequired,
    InvalidSignature,
    JsonLimit(JsonLimit),
    NsoLimit,
}
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct NspError {
    pub kind: NspErrorKind,
    pub path: String,
    pub message: &'static str,
}
impl NspError {
    pub fn code(&self) -> Option<&'static str> {
        Some(match self.kind {
            NspErrorKind::InvalidArchive => "NSP_INVALID_ARCHIVE",
            NspErrorKind::PackageLimit => "NSP_PACKAGE_LIMIT_EXCEEDED",
            NspErrorKind::UnsafeMemberPath => "NSP_UNSAFE_MEMBER_PATH",
            NspErrorKind::InvalidManifest => "NSP_INVALID_MANIFEST",
            NspErrorKind::ContentMismatch => "NSP_CONTENT_MISMATCH",
            NspErrorKind::InvalidSignatureMetadata => "NSP_INVALID_SIGNATURE_METADATA",
            NspErrorKind::SignatureRequired => "NSP_SIGNATURE_REQUIRED",
            NspErrorKind::SignatureVerifierRequired => "NSP_SIGNATURE_VERIFIER_REQUIRED",
            NspErrorKind::InvalidSignature => "NSP_INVALID_SIGNATURE",
            _ => return None,
        })
    }
}
impl fmt::Display for NspError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}: {}", self.path, self.message)
    }
}
impl std::error::Error for NspError {}
type Result<T> = std::result::Result<T, NspError>;
fn error(kind: NspErrorKind, path: &str, message: &'static str) -> NspError {
    NspError {
        kind,
        path: nsl_core::redact_text(path),
        message,
    }
}
fn digest(bytes: &[u8]) -> String {
    nsl_core::PayloadHash::from_digest(Sha256::digest(bytes).into()).to_string()
}
fn limit(path: &str) -> NspError {
    error(
        NspErrorKind::PackageLimit,
        path,
        "NSP archive budget exceeded",
    )
}
fn content(path: &str) -> NspError {
    error(
        NspErrorKind::ContentMismatch,
        path,
        "NSP content does not match manifest",
    )
}
fn decode_nso(bytes: &[u8], limits: NsoLimits, kind: NspErrorKind) -> Result<SkillObject> {
    NsoCodec::decode(bytes, limits).map_err(|e| {
        error(
            if matches!(e, nsl_ir::NsoCodecError::Limit(_)) {
                NspErrorKind::NsoLimit
            } else {
                kind
            },
            "$.artifact",
            "invalid NSO artifact",
        )
    })
}

/// Content-admitted only: no signature authentication, package trust or Runtime
/// authority is minted by this type. R10-S02 verifies envelopes explicitly;
/// R10-S04 owns package trust capabilities.
#[derive(Debug, Eq, PartialEq)]
pub struct DecodedNspPackage {
    manifest: NspManifest,
    skills: Vec<NspSkill>,
    signature: Option<NspSignatureMetadata>,
}
#[derive(Debug, Eq, PartialEq)]
pub struct NspSkill {
    pub manifest: NspSkillManifest,
    pub skill: SkillObject,
    pub artifact: Vec<u8>,
}
impl DecodedNspPackage {
    pub fn manifest(&self) -> &NspManifest {
        &self.manifest
    }
    pub fn skills(&self) -> &[NspSkill] {
        &self.skills
    }
    pub fn signature(&self) -> Option<&NspSignatureMetadata> {
        self.signature.as_ref()
    }
}
#[derive(Debug, Eq, PartialEq)]
pub struct NspPackage {
    data: Vec<u8>,
    manifest: NspManifest,
    signature: Option<NspSignatureMetadata>,
}
impl NspPackage {
    pub fn data(&self) -> &[u8] {
        &self.data
    }
    pub fn manifest(&self) -> &NspManifest {
        &self.manifest
    }
    pub fn package_hash(&self) -> &str {
        self.manifest.package_hash()
    }
    pub fn artifact_count(&self) -> usize {
        self.manifest.skills().len()
    }
    pub fn signature(&self) -> Option<&NspSignatureMetadata> {
        self.signature.as_ref()
    }
}
pub struct NspCodec;
impl NspCodec {
    /// Re-encode admitted content into the deterministic stored container,
    /// preserving manifest order and signature metadata without authenticating it.
    pub fn encode(package: &DecodedNspPackage, l: NspCodecLimits) -> Result<NspPackage> {
        l.archive.validate()?;
        if package
            .skills
            .len()
            .checked_add(1 + usize::from(package.signature.is_some()))
            .is_none_or(|n| n > l.archive.max_members)
        {
            return Err(limit("$.members"));
        }
        let mut members = vec![("manifest.json".into(), package.manifest.encode(l.manifest)?)];
        for skill in &package.skills {
            if skill.artifact.len() > l.archive.max_member_bytes {
                return Err(limit("$.artifact"));
            }
            let bytes = NsoCodec::encode_with_limits(&skill.skill, l.nso).map_err(|_| {
                error(
                    NspErrorKind::NsoLimit,
                    "$.artifact",
                    "NSO encoding exceeds budget",
                )
            })?;
            members.push((skill.manifest.path.clone(), bytes));
        }
        if let Some(signature) = &package.signature {
            members.push(("signature.json".into(), signature.encode(l.manifest)?));
        }
        Ok(NspPackage {
            data: archive::write(&members, l.archive)?,
            manifest: package.manifest.clone(),
            signature: package.signature.clone(),
        })
    }
    pub fn decode(bytes: &[u8], l: NspCodecLimits) -> Result<DecodedNspPackage> {
        Self::decode_with_admission(bytes, l, |_| Ok(()))
    }
    // Policy admission is intentionally before member/content checks, matching
    // Oracle SIGNATURE_REQUIRED precedence. Ordinary content decoding is unchanged.
    fn decode_with_admission(
        bytes: &[u8],
        l: NspCodecLimits,
        admit: impl FnOnce(Option<&NspSignatureMetadata>) -> Result<()>,
    ) -> Result<DecodedNspPackage> {
        l.archive.validate()?;
        let members = archive::read(bytes, l.archive)?;
        let manifest = NspManifest::decode(
            members.get("manifest.json").ok_or_else(|| {
                error(
                    NspErrorKind::InvalidArchive,
                    "$.manifest",
                    "manifest member is missing",
                )
            })?,
            l,
        )?;
        let signature = members
            .get("signature.json")
            .map(|bytes| NspSignatureMetadata::decode(bytes, l.manifest))
            .transpose()?;
        if signature
            .as_ref()
            .is_some_and(|s| s.package_hash() != manifest.package_hash())
        {
            return Err(content("$.signature.package_sha256"));
        }
        admit(signature.as_ref())?;
        if members.len() != 1 + manifest.skills().len() + usize::from(signature.is_some()) {
            return Err(content("$.members"));
        }
        let mut skills = Vec::new();
        for entry in manifest.skills() {
            let artifact = members
                .get(&entry.path)
                .ok_or_else(|| content("$.members"))?;
            if entry.size_bytes.as_str() != artifact.len().to_string()
                || digest(artifact) != entry.artifact_sha256
            {
                return Err(content("$.artifact"));
            }
            let skill = decode_nso(artifact, l.nso, NspErrorKind::ContentMismatch)?;
            let canonical = NsoCodec::encode_with_limits(&skill, l.nso).map_err(|_| {
                error(
                    NspErrorKind::NsoLimit,
                    "$.artifact",
                    "NSO encoding exceeds budget",
                )
            })?;
            if canonical != *artifact
                || skill.skill_id != entry.skill_id
                || skill.skill_version != entry.skill_version
                || skill.semantic_hash.as_str() != entry.semantic_sha256
            {
                return Err(content("$.artifact"));
            }
            skills.push(NspSkill {
                manifest: entry.clone(),
                skill,
                artifact: canonical,
            });
        }
        Ok(DecodedNspPackage {
            manifest,
            skills,
            signature,
        })
    }
}
pub struct NspBuilder;
impl NspBuilder {
    pub fn build(artifacts: &[&[u8]], l: NspCodecLimits) -> Result<NspPackage> {
        Self::build_with_signature(artifacts, None, l)
    }
    /// Carry an existing unverified signature envelope; never sign or authenticate.
    pub fn build_with_signature(
        artifacts: &[&[u8]],
        signature: Option<&NspSignatureMetadata>,
        l: NspCodecLimits,
    ) -> Result<NspPackage> {
        l.archive.validate()?;
        if artifacts.is_empty() {
            return Err(error(
                NspErrorKind::Build,
                "$.artifacts",
                "at least one NSO artifact is required",
            ));
        }
        if artifacts
            .len()
            .checked_add(1 + usize::from(signature.is_some()))
            .is_none_or(|n| n > l.archive.max_members)
        {
            return Err(limit("$.members"));
        }
        let mut prepared = BTreeMap::new();
        let mut total = 0usize;
        for artifact in artifacts {
            if artifact.len() > l.archive.max_member_bytes {
                return Err(limit("$.artifact"));
            }
            let skill = decode_nso(artifact, l.nso, NspErrorKind::Build)?;
            let canonical = NsoCodec::encode_with_limits(&skill, l.nso).map_err(|_| {
                error(
                    NspErrorKind::NsoLimit,
                    "$.artifact",
                    "NSO encoding exceeds budget",
                )
            })?;
            total = total
                .checked_add(canonical.len())
                .filter(|&n| n <= l.archive.max_total_uncompressed_bytes)
                .ok_or_else(|| limit("$.members"))?;
            if canonical.len() > l.archive.max_member_bytes {
                return Err(limit("$.artifact"));
            }
            let identity = (skill.skill_id, skill.skill_version);
            if prepared
                .insert(identity, (skill.semantic_hash.to_string(), canonical))
                .is_some()
            {
                return Err(error(
                    NspErrorKind::Build,
                    "$.artifacts",
                    "duplicate Skill ID/Version",
                ));
            }
        }
        let entries = prepared
            .iter()
            .enumerate()
            .map(|(i, ((id, version), (semantic, bytes)))| NspSkillManifest {
                path: format!("skills/{:04}.nso", i + 1),
                skill_id: id.clone(),
                skill_version: version.clone(),
                semantic_sha256: semantic.clone(),
                artifact_sha256: digest(bytes),
                size_bytes: bytes.len().to_string().parse().expect("usize integer"),
            })
            .collect();
        let manifest = NspManifest::create(entries, l.manifest)?;
        let mut members = vec![("manifest.json".into(), manifest.encode(l.manifest)?)];
        members.extend(
            prepared
                .into_values()
                .enumerate()
                .map(|(i, (_, bytes))| (format!("skills/{:04}.nso", i + 1), bytes)),
        );
        if let Some(s) = signature {
            if s.package_hash() != manifest.package_hash() {
                return Err(content("$.signature.package_sha256"));
            }
            members.push(("signature.json".into(), s.encode(l.manifest)?));
        }
        let data = archive::write(&members, l.archive)?;
        Ok(NspPackage {
            data,
            manifest,
            signature: signature.cloned(),
        })
    }
}
