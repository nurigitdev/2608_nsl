#![cfg(feature = "bridge-smoke")]
use nsl_cli::{bridge_smoke::*, *};
use nsl_core::*;
use nsl_integration::SkillExecutionJob;
use std::{collections::BTreeMap, path::Path};
const BASE: &str = "tests/fixtures/bridge";
struct Assets(BTreeMap<String, Vec<u8>>);
impl AssetSource for Assets {
    fn read(&self, p: &str, _: usize) -> Result<Vec<u8>, RunnerError> {
        self.0
            .get(p)
            .cloned()
            .ok_or(RunnerError(RunnerErrorKind::Configuration))
    }
}
fn assets() -> Assets {
    Assets(
        [
            (
                "skill.nsp",
                include_bytes!("fixtures/bridge/skill.nsp").as_slice(),
            ),
            (
                "trust.json",
                include_bytes!("fixtures/bridge/trust.json").as_slice(),
            ),
            (
                "controlled.json",
                include_bytes!("fixtures/bridge/controlled.json").as_slice(),
            ),
        ]
        .into_iter()
        .map(|(k, v)| (k.into(), v.to_vec()))
        .collect(),
    )
}
fn profile() -> Vec<u8> {
    include_bytes!("fixtures/bridge/host.json").to_vec()
}
fn job() -> SkillExecutionJob {
    SkillExecutionJob::from_bytes(include_bytes!("fixtures/bridge/job.json"), runner_limits())
        .unwrap()
}
#[test]
fn native_write_and_oracle_result_and_default_host_refusal() {
    let h = ControlledMockHost::from_profile(&profile(), &assets()).unwrap();
    let mut out = vec![];
    serve_one(
        &mut include_bytes!("fixtures/bridge/job.json").as_slice(),
        &mut out,
        &h,
    )
    .unwrap();
    let oracle = parse_json_with_limits(
        include_bytes!("fixtures/bridge/oracle.json"),
        JsonLimits {
            max_bytes: 1_000_000,
            max_depth: 128,
            max_nodes: 100_000,
        },
    )
    .unwrap();
    let ValueData::Object(o) = oracle else {
        panic!()
    };
    let ValueData::String(hex) = &o["expected_result_hex"] else {
        panic!()
    };
    let expected = (0..hex.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&hex[i..i + 2], 16).unwrap())
        .collect::<Vec<_>>();
    assert_eq!(out, expected);
    assert_eq!(
        h.observation(),
        SmokeObservation {
            events: vec![
                "save",
                "publish",
                "claim",
                "verify",
                "consume",
                "policy",
                "reserve",
                "requested",
                "provider",
                "outcome",
                "verification"
            ],
            writes: 1,
            requested: 1,
            outcomes: 1
        }
    );
    assert!(load_host_profile(Path::new(BASE).join("host.json").as_path()).is_err());
    let mut output = vec![];
    let default = load_runner_host_profile(Path::new("examples/runner/host.json")).unwrap();
    serve_one(
        &mut include_bytes!("../examples/runner/job.json").as_slice(),
        &mut output,
        default.as_ref(),
    )
    .unwrap();
    assert_eq!(output, include_bytes!("../examples/runner/result.json"));
}
#[test]
fn job_drift_cannot_create_any_mock_write() {
    let h = ControlledMockHost::from_profile(&profile(), &assets()).unwrap();
    for field in [
        "execution_id",
        "skill_id",
        "skill_version",
        "expected_semantic_hash",
        "principal",
        "inputs",
        "runtime_context",
        "data_policy",
    ] {
        let mut d = parse_json_with_limits(&job().to_bytes(), runner_limits().json).unwrap();
        let ValueData::Object(ref mut o) = d else {
            panic!()
        };
        match field {
            "expected_semantic_hash" => {
                o.insert(
                    field.into(),
                    ValueData::String(format!("sha256:{}", "f".repeat(64))),
                );
            }
            "principal" => {
                let ValueData::Object(p) = o.get_mut(field).unwrap() else {
                    panic!()
                };
                p.insert(
                    "scopes".into(),
                    ValueData::Array(vec!["nsl:skill:execute".into()]),
                );
            }
            "inputs" => {
                let ValueData::Object(p) = o.get_mut(field).unwrap() else {
                    panic!()
                };
                p.insert("account_code".into(), "OTHER".into());
            }
            "runtime_context" => {
                o.insert(field.into(), ValueData::Object(BTreeMap::new()));
            }
            "data_policy" => {
                let ValueData::Object(p) = o.get_mut(field).unwrap() else {
                    panic!()
                };
                p.insert(
                    "snapshot_retention_days".into(),
                    ValueData::Number(1.into()),
                );
            }
            _ => {
                o.insert(field.into(), "different".into());
            }
        }
        let j =
            SkillExecutionJob::from_bytes(&canonical_json(&d).unwrap(), runner_limits()).unwrap();
        assert!(h.execute(&j).is_err(), "{field}");
        assert_eq!(h.observation(), SmokeObservation::default());
    }
}
#[test]
fn proof_binding_scope_and_missing_storage_evidence_are_not_configurable() {
    for field in [
        "proof",
        "intent",
        "policy",
        "precondition",
        "provider_evidence",
        "request",
    ] {
        let mut a = assets();
        let mut d = parse_json_with_limits(&a.0["controlled.json"], runner_limits().json).unwrap();
        let ValueData::Object(ref mut o) = d else {
            panic!()
        };
        o.remove(field);
        a.0.insert("controlled.json".into(), canonical_json(&d).unwrap());
        assert!(ControlledMockHost::from_profile(&profile(), &a).is_err());
    }
    let mut a = assets();
    a.0.get_mut("skill.nsp").unwrap()[0] ^= 1;
    assert!(ControlledMockHost::from_profile(&profile(), &a).is_err());
    for p in [b"{}".as_slice(), b"null", b"[]"] {
        assert!(ControlledMockHost::from_profile(p, &assets()).is_err())
    }
    let mut a = assets();
    a.0.remove("trust.json");
    assert!(ControlledMockHost::from_profile(&profile(), &a).is_err());
}
#[test]
fn feature_bootstrap_rejects_mode_trust_and_asset_identity_drift() {
    fn change(raw: &[u8], field: &str, value: ValueData) -> Vec<u8> {
        let mut d = parse_json_with_limits(raw, runner_limits().json).unwrap();
        let ValueData::Object(o) = &mut d else {
            panic!()
        };
        o.insert(field.into(), value);
        canonical_json(&d).unwrap()
    }
    for (field, value) in [
        ("mode", "OTHER"),
        ("format", "OTHER"),
        ("schema_version", "2.0"),
        ("evidence", "../escape"),
    ] {
        assert!(
            ControlledMockHost::from_profile(&change(&profile(), field, value.into()), &assets())
                .is_err()
        );
    }
    for (field, value) in [
        ("allow_unsigned_development", ValueData::Bool(true)),
        ("verification_keys", ValueData::Array(vec![])),
    ] {
        let mut a = assets();
        a.0.insert(
            "trust.json".into(),
            change(&a.0["trust.json"], field, value),
        );
        assert!(ControlledMockHost::from_profile(&profile(), &a).is_err());
    }
    // A genuine signed, different artifact must not enter the allowlisted Skill.
    let row = parse_json_with_limits(
        include_bytes!("fixtures/runner-oracle.jsonl")
            .split(|b| *b == b'\n')
            .find(|line| {
                std::str::from_utf8(line)
                    .unwrap()
                    .contains("0.2-1-normal-True-INTERNAL-COMPLETE")
            })
            .unwrap(),
        runner_limits().json,
    )
    .unwrap();
    let ValueData::Object(o) = row else { panic!() };
    let ValueData::Object(a) = &o["assets_hex"] else {
        panic!()
    };
    let ValueData::String(h) = &a["skill.nsp"] else {
        panic!()
    };
    let mut a = assets();
    a.0.insert(
        "skill.nsp".into(),
        (0..h.len())
            .step_by(2)
            .map(|i| u8::from_str_radix(&h[i..i + 2], 16).unwrap())
            .collect(),
    );
    assert_eq!(
        ControlledMockHost::from_profile(&profile(), &a)
            .err()
            .unwrap()
            .0,
        RunnerErrorKind::Identity
    );
    assert!(load_runner_host_profile(Path::new("missing-smoke-profile.json")).is_err());
    assert!(load_runner_host_profile(Path::new("tests/fixtures/bridge")).is_err());
}
