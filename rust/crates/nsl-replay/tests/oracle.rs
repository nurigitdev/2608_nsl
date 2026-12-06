mod support;
use nsl_audit::*;
use nsl_core::*;
use nsl_replay::*;
use nsl_runtime::*;
use std::sync::Arc;
use support::*;

#[test]
fn frozen_oracle_record_replay_pipeline_and_comparison() {
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_time()
        .build()
        .unwrap();
    let mut counts = std::collections::BTreeMap::new();
    for line in include_str!("fixtures/replay-oracle.jsonl").lines() {
        let row = json(line.as_bytes());
        let name = text(at(&row, "name"));
        let kind = text(at(&row, "kind"));
        *counts.entry(kind.to_string()).or_insert(0) += 1;
        let expected = at(&row, "expected");
        let store = store();
        let p = principal();
        match kind {
            "record" => {
                let ty = if name.starts_with("empty-record-") {
                    TypeRef::new(TypeKind::Record {
                        name: "R".into(),
                        fields: vec![],
                    })
                    .unwrap()
                } else {
                    TypeRef::from_data(at(&row, "type")).unwrap()
                };
                let value = value(at(&row, "value"));
                let c = contract(ty, text(at(&row, "classification")).parse().unwrap());
                let catalog = catalog(c.clone());
                let req = request(&c);
                let mut result = result(&c, value);
                result.completeness = text(at(&row, "completeness")).parse().unwrap();
                let provider = Provider::new(result);
                let rec = RecordingToolExecutor::new(
                    &provider,
                    &catalog,
                    &store,
                    DataHandlingPolicy::default(),
                    limits(),
                );
                let got = rt
                    .block_on(rec.execute(&req, CancellationSignal::default()))
                    .unwrap();
                assert_eq!(summary(&got), *at(expected, "result"), "{name}");
                assert_eq!(
                    arr(rec
                        .recorded_calls()
                        .unwrap()
                        .iter()
                        .map(RecordedToolCall::to_data)),
                    *at(expected, "calls"),
                    "{name}"
                );
                assert_eq!(provider.count(), 1);
                let calls = rec.recorded_calls().unwrap();
                let replay = ReplayToolExecutor::new(&calls, &store, limits());
                let replayed = replay.replay(&req).unwrap();
                assert_eq!(summary(&got), summary(&replayed));
                replay.assert_consumed().unwrap();
            }
            "approved-record-rejection" => {
                let c = contract(ty("Int"), DataClassification::Confidential);
                let catalog = catalog(c.clone());
                let req = request(&c);
                let mut bad = result(&c, Value::Int(7.into()));
                let code = match name {
                    "invocation" => {
                        bad.invocation_id = "wrong".into();
                        "TOOL_RESULT_IDENTITY_MISMATCH"
                    }
                    "tool" => {
                        bad.tool_id = "OTHER".into();
                        "TOOL_RESULT_IDENTITY_MISMATCH"
                    }
                    "version" => {
                        bad.tool_version = "2.0.0".into();
                        "TOOL_RESULT_IDENTITY_MISMATCH"
                    }
                    "classification" => {
                        bad.classification = DataClassification::Public;
                        "OUTPUT_CONTRACT_VIOLATION"
                    }
                    "type" => {
                        bad.type_info = ty("String");
                        "OUTPUT_CONTRACT_VIOLATION"
                    }
                    "value" => {
                        bad.value = Value::Bool(true);
                        "OUTPUT_CONTRACT_VIOLATION"
                    }
                    "hash" => {
                        bad.result_hash = format!("sha256:{}", "0".repeat(64));
                        "TOOL_RESULT_HASH_MISMATCH"
                    }
                    "snapshot" => {
                        bad.snapshot_ref = Some(String::new());
                        "MALFORMED_TOOL_RESULT"
                    }
                    _ => panic!("{name}"),
                };
                let store = CountingStore::new();
                let provider = Provider::new(bad);
                let rec = RecordingToolExecutor::new(
                    &provider,
                    &catalog,
                    &store,
                    DataHandlingPolicy::default(),
                    limits(),
                );
                let ToolCallError::Execution(error) = rt
                    .block_on(rec.execute(&req, CancellationSignal::default()))
                    .unwrap_err()
                else {
                    panic!("{name}")
                };
                assert_eq!(error.code, code);
                assert_eq!(provider.count(), 1);
                assert!(rec.recorded_calls().unwrap().is_empty());
                assert_eq!(store.put_count(), 0);
                assert_eq!(*at(expected, "oracle_records"), num(1));
            }
            "replay" => {
                let c = contract(ty("Int"), DataClassification::Confidential);
                let catalog = catalog(c.clone());
                let req = request(&c);
                let provider = Provider::new(result(&c, Value::Int(7.into())));
                let rec = RecordingToolExecutor::new(
                    &provider,
                    &catalog,
                    &store,
                    DataHandlingPolicy::default(),
                    limits(),
                );
                rt.block_on(rec.execute(&req, CancellationSignal::default()))
                    .unwrap();
                let mut calls = rec.recorded_calls().unwrap();
                if name == "malformed" {
                    calls[0].result_ref = store
                        .put(
                            "tenant-a",
                            &SnapshotValue::Encoded(obj([("not", txt("envelope"))])),
                            DataClassification::Confidential,
                            &30.into(),
                            None,
                        )
                        .unwrap();
                }
                let expired = ExpiredStore(&store);
                let source: &dyn SnapshotStore = if name == "expiry" { &expired } else { &store };
                let exe = ReplayToolExecutor::new(&calls, source, limits());
                let mut req = req;
                req.invocation_id = "new-inv".into();
                match name {
                    "tool" => req.tool_id = "OTHER".into(),
                    "version" => req.tool_version = "2.0.0".into(),
                    "arguments" => {
                        req.arguments.insert(
                            "x".into(),
                            ValueEnvelope::complete(
                                Value::Int(2.into()),
                                ty("Int"),
                                DataClassification::Public,
                            ),
                        );
                    }
                    "tenant" => req.principal.tenant_id = "tenant-b".into(),
                    "unverified" => req.principal.verification = PrincipalVerification::Unverified,
                    "scope" => req.principal.scopes.clear(),
                    _ => {}
                }
                let mut got = None;
                let mut failed = false;
                if name != "unconsumed" {
                    match exe.replay(&req) {
                        Ok(v) => got = Some(summary(&v)),
                        Err(_) => failed = true,
                    }
                }
                if name == "extra" {
                    assert!(exe.replay(&req).is_err());
                    failed = true;
                }
                assert_eq!(
                    got.unwrap_or(ValueData::Null),
                    *at(expected, "result"),
                    "{name}"
                );
                assert_eq!(failed, *at(expected, "error") != ValueData::Null, "{name}");
                // S05 approved difference: frozen observations stay intact;
                // protocol-failed sessions are no longer "consumed successfully".
                if failed {
                    assert!(boolean(at(expected, "consumed")), "{name}");
                    assert!(exe.assert_consumed().is_err(), "{name}");
                    assert!(exe.last_error().unwrap().is_some());
                } else {
                    assert_eq!(
                        exe.assert_consumed().is_ok(),
                        boolean(at(expected, "consumed")),
                        "{name}"
                    );
                }
                assert_eq!(num(exe.call_count().unwrap()), *at(expected, "call_count"));
                assert_eq!(provider.count(), 1);
            }
            "pipeline" => {
                let c = contract(ty("Int"), DataClassification::Confidential);
                let catalog = catalog(c.clone());
                let skill = Arc::new(
                    nsl_ir::NsoCodec::decode(&unhex(text(at(&row, "nso"))), options().nso_limits)
                        .unwrap(),
                );
                let request = execution_request();
                let provider = DynamicProvider(Provider::new(result(&c, Value::Int(7.into()))));
                let rec = RecordingToolExecutor::new(
                    &provider,
                    &catalog,
                    &store,
                    DataHandlingPolicy::default(),
                    limits(),
                );
                let auth = StaticReadAuthorizer::default();
                let measurements = InMemoryToolMeasurementSink::default();
                let original = rt
                    .block_on(
                        RuntimeEngine::new(&catalog, &rec, &auth, &measurements, options())
                            .execute(skill.clone(), request.clone()),
                    )
                    .unwrap();
                assert_eq!(
                    original.semantic_view(100_000).unwrap(),
                    *at(expected, "original"),
                    "{name}"
                );
                let bundle = create_replay_bundle(
                    &skill,
                    &request,
                    &original,
                    &rec,
                    &store,
                    REPLAY_RUNTIME_VERSION,
                    limits(),
                )
                .unwrap();
                assert_eq!(bundle.to_data(), *at(expected, "bundle"), "{name}");
                let environment = ReplayRuntime {
                    catalog: &catalog,
                    authorizer: &auth,
                    measurements: &measurements,
                    options: options(),
                };
                let report = rt
                    .block_on(replay_and_compare(
                        &bundle,
                        skill,
                        replay_request(),
                        &store,
                        &environment,
                        text(at(&row, "version")),
                        limits(),
                    ))
                    .unwrap();
                assert_eq!(
                    report.execution.result.semantic_view(100_000).unwrap(),
                    *at(expected, "replayed"),
                    "{name}"
                );
                assert_eq!(report.matches, boolean(at(expected, "matches")));
                assert_eq!(
                    num(report.execution.tool_call_count),
                    *at(expected, "tool_call_count")
                );
                assert_eq!(num(provider.0.count()), *at(expected, "provider_calls"));
                assert_eq!(
                    report.runtime_version_changed,
                    boolean(at(expected, "version_changed"))
                );
                assert!(report.differences.is_empty());
                assert_eq!(
                    load_replay_inputs(&bundle, &store, &p, limits())
                        .unwrap()
                        .0
                        .len(),
                    1
                );
            }
            "comparison" => assert_eq!(
                arr(
                    compare_replay_values(at(&row, "original"), at(&row, "replayed"), limits())
                        .unwrap()
                        .iter()
                        .map(ReplayDifference::to_data)
                ),
                *expected,
                "{name}"
            ),
            _ => panic!("{kind}"),
        }
    }
    println!("R11-S03 Oracle case counts: {counts:?}");
    assert_eq!(counts.values().sum::<i32>(), 215);
}

#[test]
fn corpus_hashes_oracle_lock_and_dependency_review_remain_bound() {
    let sha = |bytes: &[u8]| {
        txt(nsl_ir::artifact_sha256(bytes)
            .as_str()
            .strip_prefix("sha256:")
            .unwrap())
    };
    let manifest = json(include_bytes!("fixtures/replay-manifest.json"));
    assert_eq!(
        *at(&manifest, "oracle_commit"),
        txt("28a949ec96581cbdc52c8133527b23bb5b72ee0a")
    );
    assert_eq!(
        *at(&manifest, "oracle_lock_sha256"),
        sha(include_bytes!(
            "../../../../rust-transition/baseline/python-oracle-lock.json"
        ))
    );
    assert!(boolean(at(&manifest, "identical_bytes_and_sha256")));
    for (name, bytes) in [
        (
            "generate_replay.py",
            include_bytes!("fixtures/generate_replay.py").as_slice(),
        ),
        (
            "replay-oracle.jsonl",
            include_bytes!("fixtures/replay-oracle.jsonl").as_slice(),
        ),
    ] {
        assert_eq!(*at(at(&manifest, "files"), name), sha(bytes));
    }
    let review = json(include_bytes!("../dependency-review.json"));
    assert_eq!(
        *at(&review, "cargo_lock_sha256"),
        at(
            &json(include_bytes!("../write-dependency-review.json")),
            "previous_cargo_lock_sha256"
        )
        .clone()
    );
    assert_eq!(
        *at(&review, "previous_cargo_lock_sha256"),
        *at(
            &json(include_bytes!(
                "../../nsl-audit/snapshot-dependency-review.json"
            )),
            "cargo_lock_sha256"
        )
    );
    for (old, new, key) in [
        (
            include_bytes!("../../nsl-package/tests/fixtures/crypto-cross-language-r11-s02.json")
                .as_slice(),
            include_bytes!("../../nsl-package/tests/fixtures/crypto-cross-language.json")
                .as_slice(),
            "cases",
        ),
        (
            include_bytes!("../../nsl-package/tests/fixtures/security-gate-r11-s02.json")
                .as_slice(),
            include_bytes!("../../nsl-package/tests/fixtures/security-gate.json").as_slice(),
            "fuzz",
        ),
    ] {
        assert_eq!(at(&json(old), key), at(&json(new), key));
    }
}
