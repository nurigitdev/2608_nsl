use nsl_core::{JsonLimits, ValueData, parse_json_with_limits};
use nsl_ir::{NsoCodec, NsoLimits, artifact_sha256};
use nsl_package::*;
use nsl_trust::*;
use std::{
    collections::BTreeMap,
    sync::atomic::{AtomicUsize, Ordering},
};
fn json(bytes: &[u8]) -> ValueData {
    parse_json_with_limits(
        bytes,
        JsonLimits {
            max_bytes: 20_000_000,
            max_depth: 128,
            max_nodes: 1_000_000,
        },
    )
    .unwrap()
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
fn obj<const N: usize>(p: [(&str, ValueData); N]) -> ValueData {
    ValueData::Object(p.into_iter().map(|(k, v)| (k.into(), v)).collect())
}
fn hex(v: &[u8]) -> String {
    v.iter().map(|x| format!("{x:02x}")).collect()
}
fn unhex(v: &str) -> Vec<u8> {
    (0..v.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&v[i..i + 2], 16).unwrap())
        .collect()
}
fn sha(v: &[u8]) -> String {
    artifact_sha256(v).as_str()[7..].into()
}
fn l() -> NspCodecLimits {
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
fn ok(v: ValueData) -> ValueData {
    ValueData::Array(vec![t("ok"), v])
}
fn err(stage: &str, code: &str) -> ValueData {
    ValueData::Array(vec![t("error"), t(stage), t(code)])
}
fn trust_error(stage: &str, e: PackageTrustError) -> ValueData {
    err(
        stage,
        if e.kind == PackageTrustErrorKind::CredentialMaterial {
            "CredentialMaterialError"
        } else {
            "PackageTrustError"
        },
    )
}
fn artifact(a: &VerifiedSkillArtifact) -> ValueData {
    obj([
        ("skill_id", t(&a.skill().skill_id)),
        ("skill_version", t(&a.skill().skill_version)),
        ("semantic_hash", t(a.semantic_hash().as_str())),
        ("artifact_hash", t(a.artifact_hash().as_str())),
        ("artifact", t(hex(a.artifact()))),
        (
            "trust",
            a.trust()
                .map_or(ValueData::Null, PackageTrustEvidence::to_data),
        ),
    ])
}
fn rows() -> Vec<(String, ValueData)> {
    include_str!("fixtures/trust-oracle.tsv")
        .lines()
        .skip(1)
        .map(|line| {
            let (name, data) = line.split_once('\t').unwrap();
            (name.into(), json(&unhex(data)))
        })
        .collect()
}
fn store(data: &ValueData) -> Ed25519TrustStore {
    let key = if s(at(data, "verifier")) == "matching" {
        s(at(data, "key_id"))
    } else {
        "publisher.key-0055"
    };
    let seed = if s(at(data, "verifier")) == "wrong" {
        vec![0; 32]
    } else {
        (1..33).collect()
    };
    let signer = Ed25519PackageSigner::new(key.into(), &seed).unwrap();
    Ed25519TrustStore::new(BTreeMap::from([(
        key.into(),
        signer.public_key_bytes().to_vec(),
    )]))
    .unwrap()
}
fn package_case(row: &ValueData) -> ValueData {
    let data = at(row, "input");
    let environment = if s(at(data, "environment")) == "PRODUCTION" {
        NspEnvironment::Production
    } else {
        NspEnvironment::Development
    };
    let policy = match NspVerificationPolicy::new(environment, b(at(data, "allow_unsigned"))) {
        Ok(p) => p,
        Err(_) => return err("policy", "ValueError"),
    };
    assert_eq!(policy.environment(), environment);
    let store = store(data);
    let port = if s(at(data, "verifier")) == "none" {
        None
    } else {
        Some(&store as &dyn NspSignatureVerifier)
    };
    let verified = match NspVerifier::new(policy, l(), port).verify(&unhex(s(at(row, "wire")))) {
        Ok(p) => p,
        Err(e) => {
            return err(
                "verify",
                e.code().expect("Oracle archive/signature category"),
            );
        }
    };
    let mut out = obj([
        ("manifest", verified.manifest().to_data()),
        (
            "signature",
            verified
                .signature()
                .map_or(ValueData::Null, |s| s.to_data().clone()),
        ),
        (
            "members",
            ValueData::Array(
                verified
                    .skills()
                    .iter()
                    .map(|v| {
                        obj([
                            ("manifest", v.manifest().to_data()),
                            ("artifact", t(hex(v.artifact()))),
                            ("package_hash", t(v.package_hash())),
                        ])
                    })
                    .collect(),
            ),
        ),
        ("evidence", ValueData::Null),
        ("artifacts", ValueData::Array(vec![])),
    ]);
    if b(at(data, "issue")) {
        let now = s(at(data, "verified_at")).parse().unwrap();
        let pub_id = s(at(data, "publisher_id"));
        let policy_id = s(at(data, "trust_policy_id"));
        let evidence = match trust_evidence(&verified, pub_id.into(), policy_id.into(), now) {
            Ok(e) => e,
            Err(e) => return trust_error("issue", e),
        };
        let artifacts = trusted_artifacts(&verified, pub_id.into(), policy_id.into(), now).unwrap();
        let ValueData::Object(o) = &mut out else {
            panic!()
        };
        o.insert("evidence".into(), evidence.to_data());
        o.insert(
            "artifacts".into(),
            ValueData::Array(artifacts.iter().map(artifact).collect()),
        );
    }
    ok(out)
}
#[test]
fn verified_packages_evidence_and_artifacts_match_original_oracle() {
    let mut count = 0;
    for (name, row) in rows() {
        let data = at(&row, "input");
        let actual = match s(at(&row, "kind")) {
            "package" => package_case(&row),
            "package_id" => match package_id_for(s(data)) {
                Ok(v) => ok(t(v)),
                Err(e) => trust_error("model", e),
            },
            "evidence" => {
                let now = s(at(data, "verified_at")).parse();
                match now {
                    Err(_) => err("model", "PackageTrustError"),
                    Ok(now) => match PackageTrustEvidence::new(
                        s(at(data, "package_id")).into(),
                        s(at(data, "package_hash")),
                        s(at(data, "publisher_id")).into(),
                        s(at(data, "signing_key_id")).into(),
                        now,
                        s(at(data, "trust_status")).parse().unwrap(),
                        s(at(data, "trust_policy_id")).into(),
                    ) {
                        Ok(v) => ok(v.to_data()),
                        Err(e) => trust_error("model", e),
                    },
                }
            }
            "artifact" => {
                let mut skill = NsoCodec::decode(&unhex(s(at(data, "artifact"))), l().nso).unwrap();
                if b(at(data, "mutate_semantic")) {
                    skill.semantic_hash = format!("sha256:{}", "0".repeat(64)).parse().unwrap();
                }
                match VerifiedSkillArtifact::untrusted(skill, s(at(data, "artifact_hash")), l().nso)
                {
                    Ok(v) => ok(artifact(&v)),
                    Err(e) => trust_error("model", e),
                }
            }
            _ => panic!(),
        };
        assert_eq!(&actual, at(&row, "expected"), "{name}");
        count += 1;
    }
    assert_eq!(count, 106);
}
fn package(name: &str) -> VerifiedNspPackage {
    let row = rows().into_iter().find(|(n, _)| n == name).unwrap().1;
    let store = store(at(&row, "input"));
    NspVerifier::new(NspVerificationPolicy::production(), l(), Some(&store))
        .verify(&unhex(s(at(&row, "wire"))))
        .unwrap()
}
#[test]
fn multiple_artifacts_share_evidence_and_preserve_immutable_package_membership() {
    let p = package("package-mixed");
    let now = "2026-10-20T06:00:00+00:00".parse().unwrap();
    let artifacts = trusted_artifacts(
        &p,
        "publisher.finance".into(),
        "trust-policy-0055".into(),
        now,
    )
    .unwrap();
    assert_eq!(artifacts.len(), 4);
    for (a, m) in artifacts.iter().zip(p.skills()) {
        assert_eq!(a.artifact(), m.artifact());
        assert_eq!(a.artifact_hash().as_str(), m.manifest().artifact_sha256);
        assert_eq!(a.semantic_hash().as_str(), m.manifest().semantic_sha256);
        assert_eq!(a.trust().unwrap().package_hash().as_str(), m.package_hash());
        assert_eq!(
            a.trust().unwrap().package_id(),
            format!("nsp:{}", p.package_hash())
        );
        assert_eq!(a.trust().unwrap().publisher_id(), "publisher.finance");
        assert_eq!(a.trust().unwrap().signing_key_id(), "publisher.key-0055");
        assert_eq!(a.trust().unwrap().verified_at(), now);
        assert_eq!(a.trust().unwrap().trust_status(), TrustStatus::Verified);
        assert_eq!(a.trust().unwrap().trust_policy_id(), "trust-policy-0055");
        assert!(std::ptr::eq(
            a.trust().unwrap(),
            artifacts[0].trust().unwrap()
        ));
        let mut copy = a.skill().clone();
        copy.skill_version = "changed".into();
        assert_ne!(copy.skill_version, a.skill().skill_version);
        assert!(!format!("{a:?} {p:?} {m:?}").contains("publisher.finance"));
    }
    assert_eq!(artifacts[0].clone(), artifacts[0]);
    assert_ne!(
        package("package-one").package_hash(),
        package("package-ir11").package_hash()
    );
}
struct Counting {
    calls: AtomicUsize,
}
impl NspSignatureVerifier for Counting {
    fn verify(&self, _: &str, _: &str, _: &[u8], _: &[u8]) -> bool {
        self.calls.fetch_add(1, Ordering::SeqCst);
        false
    }
}
#[test]
fn invalid_content_never_reaches_signature_port_and_rejection_never_mints_a_package() {
    let port = Counting {
        calls: AtomicUsize::new(0),
    };
    let p = rows()
        .into_iter()
        .find(|(n, _)| n == "tamper-True-artifact")
        .unwrap()
        .1;
    let e = NspVerifier::new(NspVerificationPolicy::production(), l(), Some(&port))
        .verify(&unhex(s(at(&p, "wire"))))
        .unwrap_err();
    assert_eq!(e.kind, NspErrorKind::ContentMismatch);
    assert_eq!(port.calls.load(Ordering::SeqCst), 0);
    let p = rows()
        .into_iter()
        .find(|(n, _)| n == "package-one")
        .unwrap()
        .1;
    let e = NspVerifier::new(NspVerificationPolicy::production(), l(), Some(&port))
        .verify(&unhex(s(at(&p, "wire"))))
        .unwrap_err();
    assert_eq!(e.kind, NspErrorKind::InvalidSignature);
    assert_eq!(port.calls.load(Ordering::SeqCst), 1);
}
#[test]
fn untrusted_artifact_has_explicit_canonical_limits_and_no_signed_provenance() {
    let p = package("package-one");
    let m = &p.skills()[0];
    for bytes in [
        0,
        1,
        m.artifact().len() - 1,
        m.artifact().len(),
        m.artifact().len() + 1,
    ] {
        let result = VerifiedSkillArtifact::untrusted(
            m.skill().clone(),
            &m.manifest().artifact_sha256,
            NsoLimits {
                max_bytes: bytes,
                ..l().nso
            },
        );
        assert_eq!(result.is_ok(), bytes >= m.artifact().len());
        match result {
            Ok(a) => assert!(a.trust().is_none()),
            Err(e) => assert_eq!(e.kind, PackageTrustErrorKind::ResourceLimit),
        }
    }
    let mut invalid = m.skill().clone();
    invalid.skill_id = String::new();
    assert_eq!(
        VerifiedSkillArtifact::untrusted(invalid, &m.manifest().artifact_sha256, l().nso)
            .unwrap_err()
            .kind,
        PackageTrustErrorKind::InvalidArtifact
    );
    assert!("BAD".parse::<TrustStatus>().is_err());
}
#[test]
fn trust_errors_never_retain_credentials_or_backend_details() {
    let e = PackageTrustEvidence::verified(
        &format!("sha256:{}", "a".repeat(64)),
        "api_key=synthetic".into(),
        "key".into(),
        "2026-10-20T06:00:00+00:00".parse().unwrap(),
        "policy".into(),
    )
    .unwrap_err();
    assert_eq!(e.path, "$.publisher_id");
    assert!(!format!("{e} {e:?}").contains("synthetic"));
    assert!(std::error::Error::source(&e).is_none());
    assert!(
        PackageTrustEvidence::verified(
            &format!("sha256:{}", "a".repeat(64)),
            "x".into(),
            "y".into(),
            "2026-10-20T06:00:00+00:00".parse().unwrap(),
            "z".into()
        )
        .is_ok()
    );
}

#[test]
fn a_shared_skill_retains_the_identity_of_its_actual_signed_package() {
    let first = package("package-one");
    let second = package("package-two");
    let now = "2026-10-20T06:00:00+00:00".parse().unwrap();
    let a = trusted_artifacts(&first, "publisher.finance".into(), "policy".into(), now).unwrap();
    let b = trusted_artifacts(&second, "publisher.finance".into(), "policy".into(), now).unwrap();
    let same = b
        .iter()
        .find(|v| v.artifact_hash() == a[0].artifact_hash())
        .unwrap();
    assert_eq!(same.artifact(), a[0].artifact());
    assert_ne!(
        same.trust().unwrap().package_id(),
        a[0].trust().unwrap().package_id()
    );
    assert_eq!(
        same.trust().unwrap().package_hash().as_str(),
        second.package_hash()
    );
    assert_eq!(
        a[0].trust().unwrap().package_hash().as_str(),
        first.package_hash()
    );
}
#[test]
fn inventory_preserves_original_oracle_and_prior_live_observations() {
    let manifest = json(include_bytes!("fixtures/trust-manifest.json"));
    assert_eq!(
        s(at(&manifest, "oracle_commit")),
        "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
    );
    assert_eq!(
        s(at(&manifest, "oracle_lock_sha256")),
        sha(include_bytes!(
            "../../../../rust-transition/baseline/python-oracle-lock.json"
        ))
    );
    assert_eq!(
        at(&manifest, "identical_bytes_and_sha256"),
        &ValueData::Bool(true)
    );
    for (name, bytes) in [
        (
            "trust-oracle.tsv",
            include_bytes!("fixtures/trust-oracle.tsv").as_slice(),
        ),
        (
            "generate_trust.py",
            include_bytes!("fixtures/generate_trust.py").as_slice(),
        ),
    ] {
        assert_eq!(s(at(at(&manifest, "files"), name)), sha(bytes));
    }
    let old = json(include_bytes!(
        "../../nsl-package/tests/fixtures/crypto-cross-language-r10-s03.json"
    ));
    let current = json(include_bytes!(
        "../../nsl-package/tests/fixtures/crypto-cross-language.json"
    ));
    assert_eq!(at(&old, "cases"), at(&current, "cases"));
    let review = json(include_bytes!("../dependency-review.json"));
    assert_eq!(
        s(at(&review, "cargo_lock_sha256")),
        s(at(
            &json(include_bytes!("../preflight-dependency-review.json")),
            "previous_cargo_lock_sha256"
        ))
    );
    assert_eq!(
        at(&review, "previous_cargo_lock_sha256"),
        at(at(&old, "inputs"), "rust/Cargo.lock")
    );
    assert_eq!(
        at(&review, "external_package_count"),
        &ValueData::Number("55".parse().unwrap())
    );
}
