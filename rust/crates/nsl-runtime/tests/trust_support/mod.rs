#![allow(dead_code)]
//! Synthetic signed admission for existing execution regression fixtures.
use nsl_core::{JsonLimits, ValueData, parse_json_with_limits};
use nsl_ir::{NsoCodec, NsoLimits, SkillObject};
use nsl_package::*;
use nsl_runtime::{RuntimeEngine, RuntimeTrustConfiguration};
use nsl_trust::*;
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};
pub fn limits() -> NspCodecLimits {
    NspCodecLimits {
        archive: NspLimits {
            max_package_bytes: 4_000_000,
            max_members: 1024,
            max_member_bytes: 2_000_000,
            max_total_uncompressed_bytes: 4_000_000,
        },
        manifest: JsonLimits {
            max_bytes: 4_000_000,
            max_depth: 128,
            max_nodes: 1_000_000,
        },
        nso: NsoLimits {
            max_bytes: 4_000_000,
            max_depth: 128,
            max_nodes: 1_000_000,
        },
    }
}
pub fn signed(
    skill: &SkillObject,
) -> Result<(VerifiedSkillArtifact, ExecutionTrustProfile), String> {
    signed_at(skill, "2026-01-01T00:00:00Z".parse().unwrap())
}
pub fn signed_at(
    skill: &SkillObject,
    verified_at: nsl_core::UtcInstant,
) -> Result<(VerifiedSkillArtifact, ExecutionTrustProfile), String> {
    let l = limits();
    let bytes = NsoCodec::encode_with_limits(skill, l.nso).map_err(|e| e.to_string())?;
    let signer = Ed25519PackageSigner::new("test.key".into(), &[7; 32]).unwrap();
    let unsigned = NspBuilder::build(&[&bytes], l).map_err(|e| e.to_string())?;
    let signature =
        NspSignatureMetadata::create(unsigned.package_hash(), &signer, l.manifest).unwrap();
    let wire = NspBuilder::build_with_signature(&[&bytes], Some(&signature), l).unwrap();
    let store = Ed25519TrustStore::new(BTreeMap::from([(
        "test.key".into(),
        signer.public_key_bytes().to_vec(),
    )]))
    .unwrap();
    let package = NspVerifier::new(NspVerificationPolicy::production(), l, Some(&store))
        .verify(wire.data())
        .map_err(|e| e.to_string())?;
    let a = trusted_artifacts(
        &package,
        "test.publisher".into(),
        "test.policy".into(),
        verified_at,
    )
    .unwrap()
    .remove(0);
    let p = ExecutionTrustProfile::new(ExecutionTrustProfileSpec {
        tenant_id: "tenant-a".into(),
        environment: TrustEnvironment::Production,
        trust_policy_id: Some("test.policy".into()),
        expected_package_id: Some(a.trust().unwrap().package_id().into()),
        expected_artifact_hash: Some(a.artifact_hash().to_string()),
        expected_semantic_hash: Some(a.semantic_hash().to_string()),
        trusted_publisher_ids: BTreeSet::from(["test.publisher".into()]),
        trusted_signing_key_ids: BTreeSet::from(["test.key".into()]),
        max_trust_age_seconds: Some(MAX_TRUST_AGE_SECONDS),
        allow_unsigned_development: false,
    })
    .unwrap();
    Ok((a, p))
}
pub fn fallback() -> SkillObject {
    let d = parse_json_with_limits(
        include_bytes!("../fixtures/controlled-runtime-base.json"),
        limits().manifest,
    )
    .unwrap();
    let ValueData::Object(o) = d else { panic!() };
    let ValueData::String(s) = &o["skill"] else {
        panic!()
    };
    let bytes = (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap())
        .collect::<Vec<_>>();
    NsoCodec::decode(&bytes, limits().nso).unwrap()
}

pub fn attach<'a>(
    engine: RuntimeEngine<'a>,
    skill: &SkillObject,
    tenant: &str,
) -> RuntimeEngine<'a> {
    attach_mode(engine, skill, tenant, "")
}
pub fn attach_mode<'a>(
    engine: RuntimeEngine<'a>,
    skill: &SkillObject,
    tenant: &str,
    mode: &str,
) -> RuntimeEngine<'a> {
    if mode == "r10-trust-missing" {
        return engine;
    }
    let verified_at = if mode == "r10-trust-future" {
        "2027-01-01T00:00:00Z"
    } else {
        "2026-01-01T00:00:00Z"
    }
    .parse()
    .unwrap();
    let mut other = skill.clone();
    if mode == "r10-trust-skill" {
        other.skill_version = "2.0.0".into();
        other.semantic_hash = other
            .compute_semantic_sha256_with_limits(limits().nso)
            .unwrap();
    }
    let chosen = if mode == "r10-trust-skill" {
        &other
    } else {
        skill
    };
    let (mut a, p) =
        signed_at(chosen, verified_at).unwrap_or_else(|_| signed(&fallback()).unwrap());
    let mut spec = p.spec().clone();
    spec.tenant_id = tenant.into();
    match mode {
        "r10-trust-stale" => spec.max_trust_age_seconds = Some(1),
        "r10-trust-tenant" => spec.tenant_id = "different-tenant".into(),
        "r10-trust-environment" => spec.environment = TrustEnvironment::Development,
        "r10-trust-policy" => spec.trust_policy_id = Some("different-policy".into()),
        "r10-trust-publisher" => spec.trusted_publisher_ids = BTreeSet::from(["other".into()]),
        "r10-trust-key" => spec.trusted_signing_key_ids = BTreeSet::from(["other".into()]),
        "r10-trust-unsigned" | "r10-dev-unsigned" => {
            let bytes = NsoCodec::encode_with_limits(skill, limits().nso).unwrap();
            a = VerifiedSkillArtifact::untrusted(
                skill.clone(),
                nsl_ir::artifact_sha256(&bytes).as_str(),
                limits().nso,
            )
            .unwrap();
            if mode == "r10-dev-unsigned" {
                spec.environment = TrustEnvironment::Development;
                spec.allow_unsigned_development = true;
            }
        }
        _ => {}
    }
    let at = if mode == "r10-trust-stale" {
        "2026-01-01T00:00:00Z"
    } else if mode == "r10-trust-future" {
        "2027-01-01T00:00:00Z"
    } else {
        "2026-10-21T02:00:00Z"
    }
    .parse()
    .unwrap();
    engine.with_trust(RuntimeTrustConfiguration::new(
        Arc::new(a),
        Arc::new(ExecutionTrustProfile::new(spec).unwrap()),
        at,
    ))
}
