// Compiled only as a private child of preflight under cfg(test). Defensive
// object-tamper cases must not introduce a public trusted-artifact constructor.
use super::*;
use crate::{PackageTrustEvidence, trusted_artifacts};
use nsl_core::{JsonLimits, parse_json_with_limits};
use nsl_package::*;
use std::{collections::BTreeMap, sync::Arc};
fn limits() -> NspCodecLimits {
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
fn json(b: &[u8]) -> ValueData {
    parse_json_with_limits(b, limits().manifest).unwrap()
}
fn at<'a>(v: &'a ValueData, k: &str) -> &'a ValueData {
    let ValueData::Object(o) = v else { panic!() };
    &o[k]
}
fn s(v: &ValueData) -> &str {
    let ValueData::String(s) = v else { panic!() };
    s
}
fn b(v: &ValueData) -> bool {
    let ValueData::Bool(b) = v else { panic!() };
    *b
}
fn t(v: impl Into<String>) -> ValueData {
    ValueData::String(v.into())
}
fn list(v: Vec<ValueData>) -> ValueData {
    ValueData::Array(v)
}
fn unhex(s: &str) -> Vec<u8> {
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap())
        .collect()
}
fn sha(b: &[u8]) -> String {
    artifact_sha256(b).as_str()[7..].into()
}
fn optional(v: &ValueData) -> Option<String> {
    if v == &ValueData::Null {
        None
    } else {
        Some(s(v).into())
    }
}
fn set(v: &ValueData) -> BTreeSet<String> {
    let ValueData::Array(a) = v else { panic!() };
    a.iter().map(|v| s(v).into()).collect()
}
fn profile(v: &ValueData) -> Result<ExecutionTrustProfile, TrustProfileError> {
    ExecutionTrustProfile::new(ExecutionTrustProfileSpec {
        tenant_id: s(at(v, "tenant_id")).into(),
        environment: if s(at(v, "environment")) == "PRODUCTION" {
            TrustEnvironment::Production
        } else {
            TrustEnvironment::Development
        },
        trust_policy_id: optional(at(v, "trust_policy_id")),
        expected_package_id: optional(at(v, "expected_package_id")),
        expected_artifact_hash: optional(at(v, "expected_artifact_hash")),
        expected_semantic_hash: optional(at(v, "expected_semantic_hash")),
        trusted_publisher_ids: set(at(v, "trusted_publisher_ids")),
        trusted_signing_key_ids: set(at(v, "trusted_signing_key_ids")),
        max_trust_age_seconds: match at(v, "max_trust_age_seconds") {
            ValueData::Null => None,
            ValueData::Number(n) => Some(n.as_str().parse().unwrap()),
            _ => panic!(),
        },
        allow_unsigned_development: b(at(v, "allow_unsigned_development")),
    })
}
fn artifact(row: &ValueData) -> VerifiedSkillArtifact {
    let bytes = unhex(s(at(row, "skill")));
    let l = limits();
    let mut a = if b(at(row, "signed")) {
        let signer = Ed25519PackageSigner::new("key.test".into(), &[7; 32]).unwrap();
        let unsigned = NspBuilder::build(&[&bytes], l).unwrap();
        let meta =
            NspSignatureMetadata::create(unsigned.package_hash(), &signer, l.manifest).unwrap();
        let signed = NspBuilder::build_with_signature(&[&bytes], Some(&meta), l).unwrap();
        let store = Ed25519TrustStore::new(BTreeMap::from([(
            "key.test".into(),
            signer.public_key_bytes().to_vec(),
        )]))
        .unwrap();
        let p = NspVerifier::new(NspVerificationPolicy::production(), l, Some(&store))
            .verify(signed.data())
            .unwrap();
        trusted_artifacts(
            &p,
            "publisher.test".into(),
            "policy.test".into(),
            s(at(row, "verified_at")).parse().unwrap(),
        )
        .unwrap()
        .remove(0)
    } else {
        VerifiedSkillArtifact::untrusted(
            NsoCodec::decode(&bytes, l.nso).unwrap(),
            artifact_sha256(&bytes).as_str(),
            l.nso,
        )
        .unwrap()
    };
    let ValueData::Object(m) = at(row, "mutate") else {
        panic!()
    };
    if m.contains_key("artifact_hash") {
        a.artifact_hash = format!("sha256:{}", "0".repeat(64)).parse().unwrap();
    }
    if m.contains_key("semantic_rehash") {
        a.skill.semantic_hash = format!("sha256:{}", "0".repeat(64)).parse().unwrap();
        a.artifact = NsoCodec::encode_with_limits(&a.skill, l.nso).unwrap();
        a.artifact_hash = artifact_sha256(&a.artifact);
    }
    if m.contains_key("invalid_artifact") {
        a.skill.skill_id = String::new();
    }
    if let Some(status) = m.get("status") {
        Arc::make_mut(a.trust.as_mut().unwrap()).trust_status = s(status).parse().unwrap();
    }
    if m.contains_key("package_id") {
        Arc::make_mut(a.trust.as_mut().unwrap()).package_id =
            format!("nsp:sha256:{}", "f".repeat(64));
    }
    a
}
fn rows() -> Vec<(String, ValueData)> {
    include_str!("../fixtures/preflight-oracle.tsv")
        .lines()
        .skip(1)
        .map(|l| {
            let (n, h) = l.split_once('\t').unwrap();
            (n.into(), json(&unhex(h)))
        })
        .collect()
}
#[test]
fn fixed_oracle_profile_evidence_reasons_messages_and_approved_overflow_match() {
    let mut count = 0;
    let mut differences = 0;
    for (name, row) in rows() {
        let a = artifact(&row);
        let actual = match profile(at(&row, "profile")) {
            Err(e) => list(vec![
                t("error"),
                t("profile"),
                t(if e.credential {
                    "CredentialMaterialError"
                } else if e.invalid_set {
                    "TypeError"
                } else {
                    "ValueError"
                }),
            ]),
            Ok(p) => match s(at(&row, "now")).parse() {
                Err(_) => list(vec![t("error"), t("validate"), t("ValueError")]),
                Ok(now) => match RuntimePreflightValidator::validate(&a, &p, now, limits().nso) {
                    Ok(e) => {
                        assert_eq!(
                            e.status(),
                            if a.trust().is_some() {
                                TrustPreflightStatus::Verified
                            } else {
                                TrustPreflightStatus::NotRequired
                            }
                        );
                        assert_eq!(e.tenant_id(), p.spec().tenant_id);
                        assert_eq!(e.environment(), p.spec().environment);
                        assert_eq!(e.checked_at(), now);
                        assert_eq!(e.artifact_hash(), a.artifact_hash().as_str());
                        assert_eq!(e.skill_semantic_hash(), a.semantic_hash().as_str());
                        assert_eq!(
                            e.package_id(),
                            a.trust().map(PackageTrustEvidence::package_id)
                        );
                        assert_eq!(
                            e.trust_policy_id(),
                            a.trust().map(PackageTrustEvidence::trust_policy_id)
                        );
                        list(vec![t("ok"), e.to_data()])
                    }
                    Err(e) => {
                        if let Some(code) = e.reason_code() {
                            list(vec![t("blocked"), t(code), t(e.to_string())])
                        } else {
                            assert!(matches!(
                                e,
                                TrustPreflightError::ExpiryOverflow {
                                    path: "$.trust.verified_at"
                                }
                            ));
                            assert_eq!(name, "approved-expiry-overflow");
                            assert_eq!(at(&row, "approved_difference"), &t("expiry-overflow"));
                            assert!(e.to_string().contains("$.trust.verified_at"));
                            assert!(std::error::Error::source(&e).is_none());
                            differences += 1;
                            list(vec![t("error"), t("validate"), t("OverflowError")])
                        }
                    }
                },
            },
        };
        assert_eq!(&actual, at(&row, "expected"), "{name}");
        count += 1;
    }
    assert_eq!((count, differences), (83, 1));
}
#[test]
fn explicit_nso_budgets_and_snapshot_immutability_are_enforced() {
    let row = rows().into_iter().find(|(n, _)| n == "ttl-us-1").unwrap().1;
    let a = artifact(&row);
    let p = profile(at(&row, "profile")).unwrap();
    let now = s(at(&row, "now")).parse().unwrap();
    for max in [
        0,
        1,
        a.artifact().len() - 1,
        a.artifact().len(),
        a.artifact().len() + 1,
    ] {
        let r = RuntimePreflightValidator::validate(
            &a,
            &p,
            now,
            NsoLimits {
                max_bytes: max,
                ..limits().nso
            },
        );
        assert_eq!(r.is_ok(), max >= a.artifact().len());
        if let Err(e) = r {
            assert!(matches!(e, TrustPreflightError::ResourceLimit { .. }));
            assert_eq!(e.reason_code(), None);
            assert_eq!(e.path(), "$.artifact");
            assert!(!format!("{e:?} {e}").contains("publisher.test"));
        }
    }
    let mut copied = p.spec().clone();
    assert!(!format!("{p:?}").contains("key.test"));
    copied.tenant_id = "other".into();
    assert_ne!(copied.tenant_id, p.spec().tenant_id);
    assert_eq!(
        ExecutionTrustProfile::development("tenant-a".into(), true)
            .unwrap()
            .spec()
            .environment,
        TrustEnvironment::Development
    );
    let e = ExecutionTrustProfile::development("api_key=synthetic".into(), false).unwrap_err();
    assert!(!format!("{e} {e:?}").contains("synthetic"));
    let mut bare = a.clone();
    bare.trust = None;
    bare.skill.required_tools.clear();
    assert!(contains_write(&bare.skill));
    let write=bare.skill.body.iter().find(|s|matches!(&s.kind,StatementKind::Let{value,..} if matches!(value.kind,ExpressionKind::Write(_)))).unwrap().clone();
    let mut nested = bare.skill.clone();
    nested.body[0].kind = StatementKind::Foreach {
        iterator_symbol_id: "iter".into(),
        collection: match &write.kind {
            StatementKind::Let { value, .. } => value.clone(),
            _ => unreachable!(),
        },
        max_iterations: 1.into(),
        body: vec![write],
    };
    nested.body.truncate(1);
    assert!(contains_write(&nested));
}
#[test]
fn inventory_keeps_baseline_and_old_crypto_observations_intact() {
    let m = json(include_bytes!("../fixtures/preflight-manifest.json"));
    assert_eq!(
        s(at(&m, "oracle_commit")),
        "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
    );
    assert_eq!(at(&m, "identical_bytes_and_sha256"), &ValueData::Bool(true));
    assert_eq!(
        s(at(&m, "oracle_lock_sha256")),
        sha(include_bytes!(
            "../../../../../rust-transition/baseline/python-oracle-lock.json"
        ))
    );
    for (n, b) in [
        (
            "generate_preflight.py",
            include_bytes!("../fixtures/generate_preflight.py").as_slice(),
        ),
        (
            "preflight-oracle.tsv",
            include_bytes!("../fixtures/preflight-oracle.tsv").as_slice(),
        ),
    ] {
        assert_eq!(s(at(at(&m, "files"), n)), sha(b));
    }
    let d = json(include_bytes!("../../preflight-dependency-review.json"));
    assert_eq!(
        s(at(&d, "cargo_lock_sha256")),
        s(at(
            &json(include_bytes!("../../../nsl-audit/dependency-review.json")),
            "previous_cargo_lock_sha256"
        ))
    );
    let old = json(include_bytes!(
        "../../../nsl-package/tests/fixtures/crypto-cross-language-r10-s04.json"
    ));
    let new = json(include_bytes!(
        "../../../nsl-package/tests/fixtures/crypto-cross-language.json"
    ));
    assert_eq!(at(&old, "cases"), at(&new, "cases"));
}
