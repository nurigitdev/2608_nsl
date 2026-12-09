use super::*;
use std::collections::BTreeMap;

struct Assets(BTreeMap<String, Vec<u8>>);
impl crate::AssetSource for Assets {
    fn read(&self, path: &str, _: usize) -> Result<Vec<u8>> {
        self.0.get(path).cloned().ok_or_else(config::bad)
    }
}
fn assets() -> Assets {
    Assets(BTreeMap::from([
        (
            "skill.nsp".into(),
            include_bytes!("../fixtures/bridge/skill.nsp").to_vec(),
        ),
        (
            "trust.json".into(),
            include_bytes!("../fixtures/bridge/trust.json").to_vec(),
        ),
        ("controlled.json".into(), FIXTURE.to_vec()),
    ]))
}
const PROFILE: &[u8] = include_bytes!("../fixtures/bridge/host.json");
fn replace(value: &mut ValueData, key: &str, replacement: ValueData) {
    let ValueData::Object(fields) = value else {
        panic!("fixture object")
    };
    fields.insert(key.into(), replacement);
}
fn child<'a>(value: &'a mut ValueData, key: &str) -> &'a mut ValueData {
    let ValueData::Object(fields) = value else {
        panic!("fixture object")
    };
    fields.get_mut(key).unwrap()
}

#[test]
fn signed_package_count_and_each_skill_binding_are_rechecked() {
    let source = assets();
    let store = Ed25519TrustStore::new(BTreeMap::from([(
        "synthetic-runner-key".into(),
        Ed25519PackageSigner::new("synthetic-runner-key".into(), &[17; 32])
            .unwrap()
            .public_key_bytes()
            .to_vec(),
    )]))
    .unwrap();
    let package = NspVerifier::new(
        NspVerificationPolicy::production(),
        package_limits(),
        Some(&store),
    )
    .verify(&source.0["skill.nsp"])
    .unwrap();
    let original = trusted_artifacts(
        &package,
        "synthetic-runner-publisher".into(),
        "synthetic-runner-policy".into(),
        data::instant(&config::json(FIXTURE, 1_000_000).unwrap(), "now"),
    )
    .unwrap()
    .remove(0)
    .skill()
    .clone();
    for field in ["id", "version", "semantic", "count"] {
        let mut model = original.clone();
        match field {
            "id" | "count" => model.skill_id = "OTHER.SKILL".into(),
            "version" => model.skill_version = "2.0.0".into(),
            _ => {
                let approval = model
                    .body
                    .iter_mut()
                    .find_map(|s| {
                        if let nsl_ir::StatementKind::Approval(a) = &mut s.kind {
                            Some(a)
                        } else {
                            None
                        }
                    })
                    .unwrap();
                approval.message.push_str(" changed");
            }
        }
        model.semantic_hash = model
            .compute_semantic_sha256_with_limits(package_limits().nso)
            .unwrap();
        let changed = nsl_ir::NsoCodec::encode_with_limits(&model, package_limits().nso).unwrap();
        let old = nsl_ir::NsoCodec::encode_with_limits(&original, package_limits().nso).unwrap();
        let members = if field == "count" {
            vec![old.as_slice(), changed.as_slice()]
        } else {
            vec![changed.as_slice()]
        };
        let unsigned = NspBuilder::build(&members, package_limits()).unwrap();
        let signer = Ed25519PackageSigner::new("synthetic-runner-key".into(), &[17; 32]).unwrap();
        let signature = NspSignatureMetadata::create(
            unsigned.package_hash(),
            &signer,
            package_limits().manifest,
        )
        .unwrap();
        let wire =
            NspBuilder::build_with_signature(&members, Some(&signature), package_limits()).unwrap();
        let mut source = assets();
        source.0.insert("skill.nsp".into(), wire.data().to_vec());
        assert!(
            ControlledMockHost::from_profile(PROFILE, &source).is_err(),
            "{field}"
        );
    }
}

#[test]
fn private_host_dependency_faults_retain_zero_or_one_mock_write() {
    let job = SkillExecutionJob::from_bytes(JOB, runner_limits()).unwrap();
    for fault in ["catalog", "suspension", "resume", "policy", "provider"] {
        let mut host = ControlledMockHost::from_profile(PROFILE, &assets()).unwrap();
        match fault {
            "catalog" => host.catalog = ToolContractCatalog::new([]).unwrap(),
            "suspension" => replace(
                child(&mut host.fixture, "approval"),
                "write_node_id",
                "wrong-write".into(),
            ),
            "resume" => replace(
                child(&mut host.fixture, "intent"),
                "node_id",
                "wrong-write".into(),
            ),
            "policy" => replace(child(&mut host.fixture, "policy"), "effect", "DENY".into()),
            _ => replace(
                child(child(&mut host.fixture, "committed"), "identity"),
                "invocation_id",
                "wrong-invocation".into(),
            ),
        }
        assert!(host.execute(&job).is_err(), "{fault}");
        assert_eq!(host.observation().writes, usize::from(fault == "provider"));
    }
}
