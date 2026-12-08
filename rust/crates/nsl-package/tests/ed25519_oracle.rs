use nsl_core::{JsonLimit, JsonLimits, ValueData, parse_json_with_limits};
use nsl_package::*;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

fn limits() -> JsonLimits {
    JsonLimits {
        max_bytes: 100_000,
        max_depth: 32,
        max_nodes: 10_000,
    }
}
fn json(bytes: &[u8]) -> ValueData {
    parse_json_with_limits(bytes, limits()).unwrap()
}
fn at<'a>(v: &'a ValueData, key: &str) -> &'a ValueData {
    let ValueData::Object(o) = v else { panic!() };
    &o[key]
}
fn s(v: &ValueData) -> &str {
    let ValueData::String(s) = v else { panic!() };
    s
}
fn t(v: impl Into<String>) -> ValueData {
    ValueData::String(v.into())
}
fn obj<const N: usize>(pairs: [(&str, ValueData); N]) -> ValueData {
    ValueData::Object(pairs.into_iter().map(|(k, v)| (k.into(), v)).collect())
}
fn hex(v: &[u8]) -> String {
    v.iter().map(|b| format!("{b:02x}")).collect()
}
fn unhex(v: &str) -> Vec<u8> {
    (0..v.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&v[i..i + 2], 16).unwrap())
        .collect()
}
fn ok(v: ValueData) -> ValueData {
    ValueData::Array(vec![t("ok"), v])
}
fn err(name: &str) -> ValueData {
    ValueData::Array(vec![t("error"), t(name)])
}
fn keys(v: &ValueData) -> BTreeMap<String, Vec<u8>> {
    let ValueData::Object(o) = v else { panic!() };
    o.iter().map(|(k, v)| (k.clone(), unhex(s(v)))).collect()
}
fn metadata_output(m: NspSignatureMetadata) -> ValueData {
    ok(obj([
        ("bytes", t(hex(&m.encode(limits()).unwrap()))),
        ("signature", t(hex(&m.signature_bytes()))),
    ]))
}
#[test]
fn raw_keys_signatures_protected_messages_and_metadata_match_original_oracle() {
    let mut count = 0;
    let mut differences = 0;
    for line in include_str!("fixtures/ed25519-oracle.tsv").lines().skip(1) {
        let (name, wire) = line.split_once('\t').unwrap();
        let row = json(&unhex(wire));
        let input = at(&row, "input");
        let actual = match s(at(&row, "kind")) {
            "sign" => {
                let signer = Ed25519PackageSigner::new(
                    s(at(input, "key_id")).into(),
                    &unhex(s(at(input, "seed"))),
                )
                .unwrap();
                ok(obj([
                    ("public_key", t(hex(&signer.public_key_bytes()))),
                    (
                        "signature",
                        t(hex(&signer.sign(&unhex(s(at(input, "message")))).unwrap())),
                    ),
                    ("algorithm", t(signer.algorithm())),
                    ("key_id", t(signer.key_id())),
                ]))
            }
            "signer_new" => match Ed25519PackageSigner::new(
                s(at(input, "key_id")).into(),
                &unhex(s(at(input, "seed"))),
            ) {
                Ok(_) => ok(ValueData::Bool(true)),
                Err(_) => err("ValueError"),
            },
            "trust_new" => match Ed25519TrustStore::new(keys(input)) {
                Ok(_) => ok(ValueData::Bool(true)),
                Err(_) => err("ValueError"),
            },
            "message" => match signature_message(
                s(at(input, "hash")),
                s(at(input, "algorithm")),
                s(at(input, "key_id")),
                limits(),
            ) {
                Ok(m) => ok(t(hex(&m))),
                Err(_) => err("NspSignatureError"),
            },
            "metadata" => {
                let signer = Ed25519PackageSigner::new(
                    s(at(input, "key_id")).into(),
                    &unhex(s(at(input, "seed"))),
                )
                .unwrap();
                match NspSignatureMetadata::create(s(at(input, "hash")), &signer, limits()) {
                    Ok(m) => metadata_output(m),
                    Err(_) => err("NspSignatureError"),
                }
            }
            "metadata_decode" => {
                metadata_output(NspSignatureMetadata::decode(&unhex(s(input)), limits()).unwrap())
            }
            "verify" => {
                let store = Ed25519TrustStore::new(keys(at(input, "keys"))).unwrap();
                ok(ValueData::Bool(store.verify(
                    s(at(input, "algorithm")),
                    s(at(input, "key_id")),
                    &unhex(s(at(input, "message"))),
                    &unhex(s(at(input, "signature"))),
                )))
            }
            other => panic!("unknown case {other}"),
        };
        if at(&row, "approved_difference") != &ValueData::Null {
            assert_eq!(s(at(&row, "approved_difference")), "strict-weak-key");
            assert!(name.starts_with("approved-weak-identity-"));
            assert_eq!(
                at(&row, "oracle"),
                &ok(ValueData::Bool(true)),
                "original observation {name}"
            );
            assert_eq!(
                actual,
                ok(ValueData::Bool(false)),
                "strict rejection {name}"
            );
            differences += 1;
        } else {
            assert_eq!(&actual, at(&row, "oracle"), "{name}");
        }
        count += 1;
    }
    assert_eq!((count, differences), (125, 3));
}
fn signer() -> Ed25519PackageSigner {
    Ed25519PackageSigner::new(
        "publisher.production-1".into(),
        &(1..=32).collect::<Vec<_>>(),
    )
    .unwrap()
}
fn hash() -> String {
    format!("sha256:{}", "0".repeat(64))
}
#[test]
fn signature_envelope_binds_hash_and_key_id_and_never_creates_package_trust() {
    let signer = signer();
    let store = Ed25519TrustStore::new(BTreeMap::from([
        (signer.key_id().into(), signer.public_key_bytes().to_vec()),
        ("publisher.alias".into(), signer.public_key_bytes().to_vec()),
    ]))
    .unwrap();
    let metadata = NspSignatureMetadata::create(&hash(), &signer, limits()).unwrap();
    assert!(metadata.verify(&store, limits()).unwrap());
    for (field, value) in [
        ("key_id", "publisher.alias".to_string()),
        ("package_sha256", format!("sha256:{}", "f".repeat(64))),
    ] {
        let mut data = metadata.to_data().clone();
        let ValueData::Object(o) = &mut data else {
            panic!()
        };
        o.insert(field.into(), t(value));
        let bytes = nsl_core::canonical_json(&data).unwrap();
        let substituted = NspSignatureMetadata::decode(&bytes, limits()).unwrap();
        assert!(!substituted.verify(&store, limits()).unwrap());
    }
    assert!(
        metadata
            .verify(&Ed25519TrustStore::new(BTreeMap::new()).unwrap(), limits())
            .is_ok_and(|v| !v)
    );
}
#[test]
fn signature_message_and_envelope_json_limits_are_explicit_and_inclusive() {
    let signer = signer();
    let message =
        signature_message(&hash(), signer.algorithm(), signer.key_id(), limits()).unwrap();
    assert!(message.starts_with(b"NSP-SIGNATURE-V1\0"));
    let bytes = message.len() - 17;
    for budget in [0, 1, bytes - 1, bytes, bytes + 1] {
        let l = JsonLimits {
            max_bytes: budget,
            ..limits()
        };
        let result = signature_message(&hash(), signer.algorithm(), signer.key_id(), l);
        assert_eq!(result.is_ok(), budget >= bytes);
        if let Err(e) = result {
            assert_eq!(e.kind, NspErrorKind::JsonLimit(JsonLimit::Bytes));
            assert_eq!(e.code(), None);
        }
    }
    for nodes in [0, 1, 3, 4, 5] {
        let result = signature_message(
            &hash(),
            signer.algorithm(),
            signer.key_id(),
            JsonLimits {
                max_nodes: nodes,
                ..limits()
            },
        );
        assert_eq!(result.is_ok(), nodes >= 4);
        if let Err(e) = result {
            assert_eq!(e.kind, NspErrorKind::JsonLimit(JsonLimit::Nodes));
        }
    }
    for depth in [0, 1, 2] {
        let result = signature_message(
            &hash(),
            signer.algorithm(),
            signer.key_id(),
            JsonLimits {
                max_depth: depth,
                ..limits()
            },
        );
        assert_eq!(result.is_ok(), depth >= 1);
    }
    let metadata = NspSignatureMetadata::create(&hash(), &signer, limits()).unwrap();
    let len = metadata.encode(limits()).unwrap().len();
    for budget in [len - 1, len, len + 1] {
        assert_eq!(
            NspSignatureMetadata::create(
                &hash(),
                &signer,
                JsonLimits {
                    max_bytes: budget,
                    ..limits()
                }
            )
            .is_ok(),
            budget >= len
        );
    }
    assert!(
        metadata
            .verify(
                &Ed25519TrustStore::new(BTreeMap::new()).unwrap(),
                JsonLimits {
                    max_bytes: 0,
                    ..limits()
                }
            )
            .is_err()
    );
}
#[test]
fn adapter_errors_and_debug_do_not_disclose_secret_material() {
    let e = Ed25519PackageSigner::new("safe".into(), b"test-private-seed-marker").unwrap_err();
    assert_eq!(e.kind, NspCryptoErrorKind::InvalidPrivateKey);
    assert_eq!(e.path, "$.private_key");
    let rendered = format!("{e} {e:?}");
    assert!(!rendered.contains("test-private-seed-marker"));
    let signer = signer();
    assert_eq!(format!("{signer:?}"), "Ed25519PackageSigner { .. }");
    let e = Ed25519TrustStore::new(BTreeMap::from([(
        "secret-key-id-marker".into(),
        vec![0; 31],
    )]))
    .unwrap_err();
    assert_eq!(e.kind, NspCryptoErrorKind::InvalidPublicKey);
    assert!(!format!("{e:?}").contains("secret-key-id-marker"));
    assert_eq!(
        Ed25519PackageSigner::new(String::new(), &[0; 32])
            .unwrap_err()
            .kind,
        NspCryptoErrorKind::InvalidKeyId
    );
    let store = Ed25519TrustStore::new(BTreeMap::from([("test".into(), vec![0; 32])])).unwrap();
    assert_eq!(format!("{store:?}"), "Ed25519TrustStore { key_count: 1 }");
}
struct FailingSigner;
impl NspSigner for FailingSigner {
    fn algorithm(&self) -> &str {
        "Ed25519"
    }
    fn key_id(&self) -> &str {
        "test"
    }
    fn sign(&self, _: &[u8]) -> Result<[u8; 64], NspCryptoError> {
        Err(NspCryptoError {
            kind: NspCryptoErrorKind::SigningFailed,
            path: "$.signature",
        })
    }
}
#[test]
fn signer_failure_is_screened_and_produces_no_envelope() {
    let e = NspSignatureMetadata::create(&hash(), &FailingSigner, limits()).unwrap_err();
    assert_eq!(e.kind, NspErrorKind::InvalidSignatureMetadata);
    assert_eq!(e.message, "NSP signer failed");
    assert!(std::error::Error::source(&e).is_none());
}
#[test]
fn malformed_points_and_all_signature_bit_mutations_fail_without_panics() {
    let signer = signer();
    let message = b"bounded Ed25519 robustness test";
    let signature = signer.sign(message).unwrap();
    let store = Ed25519TrustStore::new(BTreeMap::from([(
        signer.key_id().into(),
        signer.public_key_bytes().to_vec(),
    )]))
    .unwrap();
    for bit in 0..512 {
        let mut changed = signature;
        changed[bit / 8] ^= 1 << (bit % 8);
        assert!(!store.verify("Ed25519", signer.key_id(), message, &changed));
    }
    // y=2 is not a point; Python accepts the 32-byte key at construction time.
    let mut invalid = [0; 32];
    invalid[0] = 2;
    let store =
        Ed25519TrustStore::new(BTreeMap::from([("invalid".into(), invalid.to_vec())])).unwrap();
    assert!(!store.verify("Ed25519", "invalid", message, &signature));
}
#[test]
fn inventory_binds_original_observations_generator_approval_and_frozen_oracle() {
    let m = json(include_bytes!("fixtures/ed25519-manifest.json"));
    assert_eq!(
        s(at(&m, "oracle_commit")),
        "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
    );
    assert_eq!(
        s(at(&m, "oracle_lock_sha256")),
        hex(&Sha256::digest(include_bytes!(
            "../../../../rust-transition/baseline/python-oracle-lock.json"
        )))
    );
    assert_eq!(at(&m, "cases"), &ValueData::Number("125".parse().unwrap()));
    assert_eq!(
        at(&m, "independent_archive_generations"),
        &ValueData::Number("2".parse().unwrap())
    );
    assert_eq!(at(&m, "identical_bytes_and_sha256"), &ValueData::Bool(true));
    assert_eq!(
        s(at(at(&m, "approved_difference"), "id")),
        "strict-weak-key"
    );
    for (name, bytes) in [
        (
            "ed25519-oracle.tsv",
            include_bytes!("fixtures/ed25519-oracle.tsv").as_slice(),
        ),
        (
            "generate_ed25519.py",
            include_bytes!("fixtures/generate_ed25519.py").as_slice(),
        ),
    ] {
        assert_eq!(s(at(at(&m, "files"), name)), hex(&Sha256::digest(bytes)));
    }
}
#[test]
fn exact_crypto_dependency_review_is_bound_to_current_and_previous_lockfiles() {
    let review = json(include_bytes!("../ed25519-dependency-review.json"));
    let old = json(include_bytes!("../dependency-review.json"));
    assert_eq!(
        at(&review, "previous_cargo_lock_sha256"),
        at(&old, "cargo_lock_sha256")
    );
    assert_eq!(
        s(at(&review, "cargo_lock_sha256")),
        s(at(
            &json(include_bytes!("../../nsl-trust/dependency-review.json")),
            "previous_cargo_lock_sha256"
        ))
    );
    let ValueData::Array(packages) = at(&review, "new_packages") else {
        panic!()
    };
    assert_eq!(packages.len(), 9);
    for (name, version, features) in [
        ("ed25519-dalek", "3.0.0", vec![t("zeroize")]),
        ("curve25519-dalek", "5.1.0", vec![t("digest"), t("zeroize")]),
    ] {
        let p = packages.iter().find(|p| s(at(p, "name")) == name).unwrap();
        assert_eq!(s(at(p, "version")), version);
        assert_eq!(at(p, "features"), &ValueData::Array(features));
    }
}

#[test]
fn live_cross_language_gate_binds_all_original_inputs_and_only_approved_differences() {
    let report = json(include_bytes!(
        "fixtures/crypto-cross-language-r12-s02.json"
    ));
    let historical = json(include_bytes!("fixtures/crypto-cross-language.json"));
    assert_eq!(at(&report, "cases"), at(&historical, "cases"));
    assert_eq!(
        s(at(&report, "oracle_commit")),
        "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
    );
    assert_eq!(s(at(&report, "cryptography")), "46.0.7");
    let ValueData::Array(cases) = at(&report, "cases") else {
        panic!()
    };
    assert_eq!(cases.len(), 145);
    let names = cases
        .iter()
        .map(|c| s(at(c, "name")))
        .collect::<std::collections::BTreeSet<_>>();
    assert_eq!(names.len(), cases.len());
    let mut approved = Vec::new();
    for case in cases {
        if at(case, "approved_difference") == &ValueData::Null {
            assert_eq!(at(case, "expected_sha256"), at(case, "actual_sha256"));
        } else {
            assert_eq!(s(at(case, "approved_difference")), "strict-weak-key");
            assert_ne!(at(case, "expected_sha256"), at(case, "actual_sha256"));
            approved.push(s(at(case, "name")));
        }
    }
    approved.sort();
    assert_eq!(
        approved,
        [
            "approved-weak-key/package-ir11",
            "approved-weak-key/raw-0",
            "approved-weak-key/raw-1",
            "approved-weak-key/raw-2"
        ]
    );
    // Additive S05 evidence binds the new optional local edge. Retain and pin
    // the complete S02 report and all original observations above.
    assert_eq!(
        hex(&Sha256::digest(include_bytes!(
            "fixtures/crypto-cross-language-r12-s02.json"
        ))),
        "f5bfa337b8f785fb8e3ff07e0330d17de5993fbe22b48bc7ab70f08152472ca7"
    );
    let current = json(include_bytes!(
        "fixtures/crypto-cross-language-r12-s05.json"
    ));
    assert_eq!(at(&current, "cases"), at(&report, "cases"));
    let report = current;
    for (name, bytes) in [
        (
            "rust-transition/baseline/python-oracle-lock.json",
            include_bytes!("../../../../rust-transition/baseline/python-oracle-lock.json")
                .as_slice(),
        ),
        (
            "rust/Cargo.lock",
            include_bytes!("../../../Cargo.lock").as_slice(),
        ),
        (
            "rust/tools/check_crypto.py",
            include_bytes!("../../../tools/check_crypto.py").as_slice(),
        ),
        (
            "rust/crates/nsl-package/examples/crypto_interop.rs",
            include_bytes!("../examples/crypto_interop.rs").as_slice(),
        ),
        (
            "rust/crates/nsl-package/tests/fixtures/package-oracle.tsv",
            include_bytes!("fixtures/package-oracle.tsv").as_slice(),
        ),
        (
            "rust/crates/nsl-package/tests/fixtures/ed25519-oracle.tsv",
            include_bytes!("fixtures/ed25519-oracle.tsv").as_slice(),
        ),
        (
            "rust/crates/nsl-package/tests/fixtures/ed25519-manifest.json",
            include_bytes!("fixtures/ed25519-manifest.json").as_slice(),
        ),
    ] {
        assert_eq!(
            s(at(at(&report, "inputs"), name)),
            hex(&Sha256::digest(bytes)),
            "{name}"
        );
    }
}
