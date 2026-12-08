mod support;
mod write_support;
use nsl_core::*;
use nsl_replay::*;
use nsl_write::*;
use std::{collections::BTreeMap, sync::atomic::Ordering};
use support::*;
use write_support as w;
#[test]
fn write_replay_lifecycle_hashes_strict_execution_and_approved_bindings_match_frozen_observations()
{
    let rt = tokio::runtime::Builder::new_current_thread()
        .build()
        .unwrap();
    let mut counts = BTreeMap::new();
    for line in include_str!("fixtures/write-replay-oracle.jsonl").lines() {
        let row = w::row(line);
        let kind = w::get(&row, "kind");
        let name = w::get(&row, "name");
        *counts.entry(kind.clone()).or_insert(0) += 1;
        let e = at(&row, "expected");
        let live = w::LiveTripwire::default();
        match kind.as_str() {
            "lifecycle" => {
                let spec = w::spec(at(&row, "spec"));
                let request = w::call(at(&row, "call_request"));
                let micros = text_num(at(&row, "microseconds"));
                let store = w::TestProtectedStore::new(micros);
                let days = text_num(at(&row, "retention_days"));
                let class = w::get(&row, "classification").parse().unwrap();
                let composer =
                    WriteReplayEvidenceComposer::new(&store, (days as i64).into(), class, limits())
                        .unwrap();
                let bundle = composer.compose(&spec).unwrap();
                assert_eq!(bundle.to_data(), *at(e, "bundle"), "{name}");
                assert_eq!(num(store.count()), *at(e, "snapshot_count"));
                assert_eq!(store.puts(), w::values(&spec).len());
                let loader = WriteReplayEvidenceLoader::new(&store, limits());
                let loaded = loader.load(&bundle, &principal()).unwrap();
                assert_eq!(
                    arr(w::values(loaded.metadata())
                        .iter()
                        .map(WriteReplayValue::snapshot_data)),
                    *at(e, "loaded_values"),
                    "{name}"
                );
                for _ in 0..2 {
                    let mut session =
                        ReplayWriteSession::open(&bundle, &loader, &principal(), limits()).unwrap();
                    assert_eq!(
                        session.approval().metadata().decision.as_str(),
                        text(at(e, "approval_decision"))
                    );
                    if spec.write_request.is_some() {
                        let d = rt.block_on(session.execute_write(&request)).unwrap();
                        assert_eq!(w::decision(&d), *at(e, "decision"), "{name}");
                    }
                    assert_eq!(
                        session
                            .verification()
                            .map(|v| WriteReplayValue::VerificationOutcome(v.clone())
                                .snapshot_data())
                            .unwrap_or(ValueData::Null),
                        *at(e, "verification")
                    );
                    session.assert_complete().unwrap();
                    assert_eq!(
                        num(session.write_call_count()),
                        *at(e, "recorded_write_calls")
                    );
                }
            }
            "approved-binding" | "binding-reject" => {
                let spec = w::spec(at(&row, "spec"));
                let store = w::TestProtectedStore::new(0);
                let composer = WriteReplayEvidenceComposer::new(
                    &store,
                    30.into(),
                    DataClassification::Confidential,
                    limits(),
                )
                .unwrap();
                let error = composer.compose(&spec).unwrap_err();
                assert_eq!(error.code(), None);
                assert_eq!(error.path, text(at(&row, "rust_rejection_path")), "{name}");
                assert_eq!(store.puts(), 0);
                assert_eq!(store.count(), 0);
                assert!(ReplayWriteSession::new(&spec, limits()).is_err());
                if kind == "approved-binding" {
                    assert!(boolean(at(e, "compose_accepted")));
                    assert_eq!(*at(e, "snapshot_count"), num(4));
                    let bundle = w::raw_bundle(&store, &spec);
                    let loader = WriteReplayEvidenceLoader::new(&store, limits());
                    let error = loader.load(&bundle, &principal()).unwrap_err();
                    assert_eq!(error.path, text(at(&row, "rust_rejection_path")), "{name}");
                    assert!(
                        ReplayWriteSession::open(&bundle, &loader, &principal(), limits()).is_err()
                    );
                } else {
                    assert!(!boolean(at(e, "compose_accepted")));
                    assert_eq!(*at(e, "snapshot_count"), num(0));
                }
            }
            "strict" => {
                let ValueData::Array(requests) = at(&row, "requests") else {
                    panic!("requests")
                };
                let requests: Vec<_> = requests.iter().map(w::call).collect();
                let exchanges = requests
                    .iter()
                    .map(|r| {
                        let attempt = WriteAttemptRecord::from_request(
                            r,
                            "2026-10-20T09:00:00+00:00".parse().unwrap(),
                        );
                        let outcome = WriteOutcomeRecord::new(WriteOutcomeRecordSpec {
                            requested_record_hash: attempt.record_hash().to_string(),
                            identity: WriteOutcomeIdentity::from_request(r),
                            commit_state: CommitState::Committed,
                            reason_code: None,
                            provider_transaction_id: Some("provider-tx-0060".into()),
                            business_reference: Some("DRAFT-0060".into()),
                            evidence_refs: vec!["commit:evidence:0060".into()],
                            recorded_at: "2026-10-20T09:00:00+00:00".parse().unwrap(),
                        })
                        .unwrap();
                        RecordedWriteExchange::new(attempt, outcome).unwrap()
                    })
                    .collect();
                let executor = MockWriteExecutor::new(exchanges);
                if *at(e, "constructor_error") != ValueData::Null {
                    assert!(executor.is_err(), "{name}");
                    continue;
                }
                let mut executor = executor.unwrap();
                let ValueData::Array(ops) = at(&row, "operations") else {
                    panic!("ops")
                };
                let ValueData::Array(events) = at(e, "events") else {
                    panic!("events")
                };
                for (op, event) in ops.iter().zip(events) {
                    let op = if let ValueData::Number(n) = op {
                        n.as_str().parse::<isize>().unwrap()
                    } else {
                        panic!("op")
                    };
                    let mut changed = requests.first().map(|r| r.metadata().clone());
                    if op < 0 {
                        changed.as_mut().unwrap().invocation_id = "other".into();
                    }
                    let changed =
                        changed.map(|s| WriteCallRequest::new(&s, w::limits_write()).unwrap());
                    let request = if op < 0 {
                        changed.as_ref().unwrap()
                    } else {
                        &requests[op as usize]
                    };
                    let got = rt.block_on(executor.execute(request));
                    assert_eq!(got.is_ok(), boolean(at(event, "ok")), "{name}");
                    if let Ok(got) = got {
                        assert_eq!(
                            WriteReplayValue::CommitOutcome(got.outcome().clone()).snapshot_data(),
                            *at(event, "outcome")
                        );
                        assert_eq!(got.source(), ReplayWriteSource::Mock);
                        assert!(!got.automatic_retry_allowed());
                        assert!(!got.side_effect_performed());
                    }
                }
                assert_eq!(num(executor.call_count()), *at(e, "call_count"), "{name}");
                assert_eq!(
                    executor.assert_consumed().is_ok(),
                    boolean(at(e, "complete")),
                    "{name}"
                );
            }
            _ => panic!("kind"),
        }
        assert_eq!(live.0.load(Ordering::SeqCst), 0);
        assert_eq!(*at(e, "live_write_provider_calls"), num(0));
    }
    println!("R11-S04 frozen Oracle cases: {counts:?}");
    assert_eq!(counts.values().sum::<i32>(), 111);
}
fn text_num(v: &ValueData) -> usize {
    let ValueData::Number(n) = v else {
        panic!("number")
    };
    n.as_str().parse().unwrap()
}

#[test]
fn write_replay_corpus_oracle_lock_dependency_chain_and_previous_security_evidence_are_preserved() {
    let sha = |b: &[u8]| {
        txt(nsl_ir::artifact_sha256(b)
            .as_str()
            .strip_prefix("sha256:")
            .unwrap())
    };
    let m = json(include_bytes!("fixtures/write-replay-manifest.json"));
    assert_eq!(
        *at(&m, "oracle_commit"),
        txt("28a949ec96581cbdc52c8133527b23bb5b72ee0a")
    );
    assert_eq!(*at(&m, "case_count"), num(111));
    assert_eq!(
        *at(&m, "oracle_lock_sha256"),
        sha(include_bytes!(
            "../../../../rust-transition/baseline/python-oracle-lock.json"
        ))
    );
    assert!(boolean(at(&m, "identical_bytes_and_sha256")));
    for (name, bytes) in [
        (
            "generate_write_replay.py",
            include_bytes!("fixtures/generate_write_replay.py").as_slice(),
        ),
        (
            "write-replay-oracle.jsonl",
            include_bytes!("fixtures/write-replay-oracle.jsonl").as_slice(),
        ),
    ] {
        assert_eq!(*at(at(&m, "files"), name), sha(bytes));
    }
    let review = json(include_bytes!("../write-dependency-review.json"));
    // Historical S04 evidence links through the additive runner edge review.
    let runner = json(include_bytes!("../../nsl-cli/dependency-review.json"));
    assert_eq!(
        *at(&review, "cargo_lock_sha256"),
        *at(&runner, "previous_cargo_lock_sha256")
    );
    assert_eq!(
        *at(&runner, "cargo_lock_sha256"),
        *at(
            &json(include_bytes!(
                "../../nsl-cli/bridge-dependency-review.json"
            )),
            "previous_cargo_lock_sha256"
        )
    );
    assert_eq!(
        *at(
            &json(include_bytes!(
                "../../nsl-cli/bridge-dependency-review.json"
            )),
            "cargo_lock_sha256"
        ),
        sha(include_bytes!("../../../Cargo.lock"))
    );
    assert_eq!(
        *at(&review, "previous_cargo_lock_sha256"),
        *at(
            &json(include_bytes!("../dependency-review.json")),
            "cargo_lock_sha256"
        )
    );
    for (old, new, key) in [
        (
            include_bytes!("../../nsl-package/tests/fixtures/crypto-cross-language-r11-s03.json")
                .as_slice(),
            include_bytes!("../../nsl-package/tests/fixtures/crypto-cross-language.json")
                .as_slice(),
            "cases",
        ),
        (
            include_bytes!("../../nsl-package/tests/fixtures/security-gate-r11-s03.json")
                .as_slice(),
            include_bytes!("../../nsl-package/tests/fixtures/security-gate.json").as_slice(),
            "fuzz",
        ),
    ] {
        assert_eq!(at(&json(old), key), at(&json(new), key));
    }
}
