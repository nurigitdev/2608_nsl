mod wire_support;
use nsl_core::*;
use nsl_integration::*;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use wire_support::*;
#[test]
fn frozen_wire_contracts_canonical_bytes_rejections_and_approved_result_security() {
    let mut counts = BTreeMap::new();
    let mut approved = 0;
    for row in rows() {
        let kind = get(&row, "kind");
        let name = get(&row, "name");
        *counts.entry(kind.clone()).or_insert(0) += 1;
        let expected = at(&row, "expected");
        let ok = yes(at(expected, "ok"));
        if kind.ends_with("-bytes") {
            let b = hex(txt(at(&row, "input_hex")));
            let got = if kind == "job-bytes" {
                SkillExecutionJob::from_bytes(&b, limits()).map(|_| ())
            } else {
                ProgressEvent::from_bytes(&b, limits()).map(|_| ())
            };
            assert_eq!(got.is_ok(), ok, "{kind}/{name}");
            continue;
        }
        let input = if kind == "result" {
            at(&row, "result").clone()
        } else if let ValueData::Object(o) = &row {
            if let Some(r) = o.get("recipe") {
                recipe(r)
            } else {
                at(&row, "input").clone()
            }
        } else {
            unreachable!()
        };
        let got: Result<ValueData, IntegrationError> = match kind.as_str() {
            "job" => SkillExecutionJob::from_data(&input, limits()).map(|m| {
                assert_eq!(
                    SkillExecutionJob::from_bytes(&canonical_json(&input).unwrap(), limits())
                        .is_ok(),
                    yes(at(&row, "canonical_input_accepted")),
                    "{name}"
                );
                assert_eq!(
                    m.to_runtime_request().unwrap().inputs(),
                    m.spec().inputs.values()
                );
                assert_eq!(
                    m.to_runtime_request().unwrap().runtime_context(),
                    m.spec().runtime_context.values()
                );
                assert_eq!(
                    m.to_runtime_request()
                        .unwrap()
                        .security_context()
                        .data_policy,
                    *m.spec().data_policy.policy()
                );
                assert_eq!(
                    SkillExecutionJob::from_bytes(&m.to_bytes(), limits())
                        .unwrap()
                        .to_data(),
                    m.to_data()
                );
                m.to_data()
            }),
            "progress" => ProgressEvent::from_data(&input, limits()).map(|m| {
                assert_eq!(
                    ProgressEvent::from_bytes(&canonical_json(&input).unwrap(), limits()).is_ok(),
                    yes(at(&row, "canonical_input_accepted")),
                    "{name}"
                );
                assert_eq!(
                    ProgressEvent::from_bytes(&m.to_bytes(), limits())
                        .unwrap()
                        .to_data(),
                    m.to_data()
                );
                assert!(!m.spec().execution_id.is_empty());
                m.to_data()
            }),
            "inputs" => StructuredInputs::from_data(&input, limits()).map(|m| m.to_data()),
            "context" => StructuredRuntimeContext::from_data(&input, limits()).map(|m| {
                assert_eq!(m.to_runtime(), *m.values());
                m.to_data()
            }),
            "principal" => VerifiedPrincipalContext::from_data(&input).map(|m| m.to_data()),
            "policy" => ExplicitDataHandlingPolicy::from_data(&input).map(|m| m.to_data()),
            "provenance" => InputProvenance::from_data(&input).map(|m| m.to_data()),
            "result" => {
                let result = result(&input);
                assert_eq!(result.to_data(8_388_608).unwrap(), input);
                RuntimeResultEnvelope::new(&result, limits()).map(|m| {
                    assert_eq!(m.to_bytes(), canonical_json(&m.to_data()).unwrap());
                    m.to_data()
                })
            }
            _ => panic!("kind"),
        };
        if kind == "result" && *at(&row, "rust_rejection_path") != ValueData::Null {
            assert!(ok);
            let e = got.unwrap_err();
            assert_eq!(e.kind, IntegrationErrorKind::Credential);
            assert_eq!(e.path, txt(at(&row, "rust_rejection_path")), "{name}");
            assert_eq!(e.code(), None);
            assert!(!e.to_string().contains("SYNTHETIC_TEST_ONLY"));
            approved += 1;
            continue;
        }
        assert_eq!(got.is_ok(), ok, "{kind}/{name}: {got:?}");
        if let Ok(data) = got {
            let bytes = canonical_json(&data).unwrap();
            assert_eq!(bytes.len(), usize_n(at(expected, "size")), "{kind}/{name}");
            assert_eq!(
                Sha256::digest(&bytes)
                    .iter()
                    .map(|b| format!("{b:02x}"))
                    .collect::<String>(),
                get(expected, "sha256"),
                "{kind}/{name}"
            );
            if let ValueData::Object(e) = expected
                && let Some(v) = e.get("data")
            {
                assert_eq!(&data, v, "{kind}/{name}");
            }
        }
    }
    assert_eq!(approved, 21);
    assert_eq!(counts.values().sum::<usize>(), 368);
}
