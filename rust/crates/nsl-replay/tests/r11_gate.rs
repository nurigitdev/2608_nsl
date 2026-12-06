mod support;
mod write_support;
use nsl_audit::*;
use nsl_core::*;
use nsl_replay::*;
use nsl_runtime::*;
use std::{
    collections::BTreeMap,
    sync::{Arc, Mutex, atomic::Ordering},
};
use support::*;
use write_support as w;
fn array(v: &ValueData) -> &[ValueData] {
    let ValueData::Array(a) = v else {
        panic!("array")
    };
    a
}
fn call_data(r: &ToolCallRequest) -> ValueData {
    obj([
        ("execution_id", txt(&r.execution_id)),
        ("invocation_id", txt(&r.invocation_id)),
        ("node_id", txt(&r.node_id)),
        ("tool_id", txt(&r.tool_id)),
        ("tool_version", txt(&r.tool_version)),
        ("contract_hash", txt(&r.contract_hash)),
        (
            "authorization_decision_ref",
            txt(&r.authorization_decision_ref),
        ),
        (
            "arguments",
            ValueData::Object(
                r.arguments
                    .iter()
                    .map(|(k, v)| {
                        (
                            k.clone(),
                            obj([
                                ("value", v.value().to_data(100_000).unwrap()),
                                ("type", v.type_ref().to_data().unwrap()),
                                ("presence", txt(v.presence().as_str())),
                                ("completeness", txt(v.completeness().as_str())),
                                ("classification", txt(v.classification().as_str())),
                                (
                                    "provenance_refs",
                                    arr(v.provenance_refs().iter().map(|s| txt(s))),
                                ),
                            ]),
                        )
                    })
                    .collect(),
            ),
        ),
    ])
}
struct ProviderLog {
    calls: Mutex<Vec<ToolCallRequest>>,
    fail_at: Option<usize>,
}
impl ToolExecutionPort for ProviderLog {
    fn execute<'a>(
        &'a self,
        r: &'a ToolCallRequest,
        _: CancellationSignal,
    ) -> ToolExecutionFuture<'a> {
        Box::pin(async move {
            let mut calls = self.calls.lock().unwrap();
            calls.push(r.clone());
            if self.fail_at == Some(calls.len()) {
                return Err(ToolCallError::Provider("synthetic provider failure".into()));
            }
            let mut out = result(
                &contract(ty("Int"), DataClassification::Confidential),
                Value::Int(7.into()),
            );
            out.invocation_id = r.invocation_id.clone();
            Ok(out)
        })
    }
}
fn request_clean() -> ExecutionRequest {
    ExecutionRequest::new(
        "exec-a".into(),
        BTreeMap::from([("n".into(), Value::Int(1.into()))]),
        BTreeMap::from([(
            "user".into(),
            Value::Record(BTreeMap::from([(
                "label".into(),
                Value::String("검증😀".into()),
            )])),
        )]),
        ExecutionSecurityContext {
            principal: principal(),
            data_policy: DataHandlingPolicy::default(),
        },
        None,
    )
    .unwrap()
}
fn mutate(bundle: &mut ReplayBundle, row: &ValueData, store: &dyn SnapshotStore) {
    let mode = text(at(row, "mode"));
    match mode {
        "extra" => bundle.tool_calls.clear(),
        "unconsumed" => bundle.tool_calls.push(bundle.tool_calls[0].clone()),
        "tool" => bundle.tool_calls[0].tool_id = "OTHER".into(),
        "version" => bundle.tool_calls[0].tool_version = "2.0.0".into(),
        "arguments" => bundle.tool_calls[0].argument_hash = format!("sha256:{}", "9".repeat(64)),
        "missing" => bundle.tool_calls[0].result_ref.snapshot_id = "missing".into(),
        "result-tool"
        | "result-version"
        | "result-hash"
        | "result-type"
        | "result-class"
        | "semantic-difference"
        | "malformed" => {
            let r = at(row, "mutated_result");
            let mut fields = BTreeMap::new();
            for (key, v) in match r {
                ValueData::Object(o) => o,
                _ => panic!("result"),
            } {
                fields.insert(
                    if key == "type" {
                        "type_info".into()
                    } else {
                        key.clone()
                    },
                    value(v),
                );
            }
            let stored = if mode == "malformed" {
                SnapshotValue::Encoded(obj([("bad", ValueData::Bool(true))]))
            } else {
                SnapshotValue::Nsl(Value::Record(fields))
            };
            let material = SnapshotValue::Encoded(ValueData::Object(
                [
                    "tool_id",
                    "tool_version",
                    "value",
                    "presence",
                    "completeness",
                    "result_hash",
                ]
                .map(|k| (k.into(), at(r, k).clone()))
                .into(),
            ));
            bundle.tool_calls[0].result_ref = store
                .put(
                    "tenant-a",
                    &stored,
                    text(at(r, "classification")).parse().unwrap(),
                    &30.into(),
                    if mode == "malformed" {
                        None
                    } else {
                        Some(&material)
                    },
                )
                .unwrap();
        }
        _ => {}
    }
}
// Actual Runtime audit inputs captured by the frozen Python execution are fed
// through the Rust Audit port. This certifies codec/redaction/hash compatibility,
// not automatic event emission by the Rust Runtime host adapter.
fn audit_frames(frames: &ValueData, semantic_hash: &str, exec: &str, skill: &str) {
    let sink = InMemoryAuditSink::default();
    let mut recorder = AuditRecorder::new(
        &sink,
        AuditPolicy::default(),
        AuditCorrelation {
            execution_id: exec.into(),
            skill_id: skill.into(),
            skill_version: "1.0.0".into(),
            semantic_hash: semantic_hash.into(),
            runtime_version: REPLAY_RUNTIME_VERSION.into(),
            principal: AuditPrincipal {
                tenant_id: Some("tenant-a".into()),
                subject_id: Some("subject-a".into()),
                auth_context_ref: Some("auth:reference".into()),
            },
        },
        limits().json,
    )
    .unwrap();
    for frame in array(frames) {
        let snapshot = if *at(frame, "snapshot") == ValueData::Null {
            None
        } else {
            let r = at(frame, "snapshot");
            Some(AuditSnapshotEvidence {
                snapshot_id: text(at(r, "snapshot_id")).into(),
                value_hash: text(at(r, "value_hash")).into(),
                classification: text(at(r, "classification")).parse().unwrap(),
            })
        };
        let meta = if *at(frame, "redacted_metadata") == ValueData::Null {
            None
        } else {
            Some(AuditInput::from(at(frame, "redacted_metadata")))
        };
        recorder
            .emit(
                text(at(frame, "event_type")),
                &AuditInput::from(at(frame, "payload")),
                text(at(frame, "classification")).parse().unwrap(),
                snapshot.as_ref(),
                meta.as_ref(),
            )
            .unwrap();
        let event = sink.events().unwrap().pop().unwrap();
        assert_eq!(event.to_data(), *at(frame, "expected"));
        let bytes = event.encode(limits().json).unwrap();
        assert_eq!(bytes, canonical_json(at(frame, "expected")).unwrap());
        let decoded = AuditEvent::decode(&bytes, limits().json).unwrap();
        decoded.verify(limits().json).unwrap();
        assert_eq!(decoded.event_hash(), event.event_hash());
    }
    let events = sink.events().unwrap();
    for (i, e) in events.iter().enumerate() {
        assert_eq!(e.fields().sequence, ((i + 1) as i64).into());
        assert_eq!(
            e.fields().previous_event_hash.as_deref(),
            i.checked_sub(1).map(|j| events[j].event_hash())
        );
    }
}
#[test]
fn r11_runtime_audit_read_replay_differential_gate() {
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_time()
        .build()
        .unwrap();
    let mut counts = BTreeMap::new();
    let mut false_matches = 0;
    for line in include_str!("fixtures/r11-gate-oracle.jsonl").lines() {
        let row = w::row(line);
        if text(at(&row, "kind")) != "runtime" {
            continue;
        }
        let name = text(at(&row, "name"));
        let mode = text(at(&row, "mode"));
        *counts
            .entry(text(at(&row, "language")).to_owned())
            .or_insert(0) += 1;
        let c = contract(ty("Int"), DataClassification::Confidential);
        let catalog = catalog(c);
        let skill = Arc::new(
            nsl_ir::NsoCodec::decode(&unhex(text(at(&row, "nso"))), options().nso_limits).unwrap(),
        );
        let store = store();
        let request = request_clean();
        let count: usize = text_num(at(&row, "count"));
        let provider = ProviderLog {
            calls: Mutex::new(vec![]),
            fail_at: if mode == "provider-failure" {
                Some(count)
            } else {
                None
            },
        };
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
            *at(&row, "original"),
            "{name}"
        );
        let calls = provider.calls.lock().unwrap().clone();
        assert_eq!(
            arr(calls.iter().map(call_data)),
            *at(&row, "provider_requests"),
            "{name}"
        );
        let records = rec.recorded_calls().unwrap();
        for (i, call) in calls.iter().enumerate().take(records.len()) {
            let replay = ReplayToolExecutor::new(&records[i..i + 1], &store, limits())
                .with_catalog(&catalog);
            assert_eq!(
                summary(&replay.replay(call).unwrap()),
                {
                    let mut r = at(&row, "provider_results").clone();
                    let ValueData::Array(ref mut a) = r else {
                        unreachable!()
                    };
                    let ValueData::Object(ref mut o) = a[i] else {
                        unreachable!()
                    };
                    o.insert(
                        "snapshot_ref".into(),
                        txt(&records[i].result_ref.snapshot_id),
                    );
                    a[i].clone()
                },
                "{name}"
            );
        }
        let mut bundle = create_replay_bundle(
            &skill,
            &request,
            &original,
            &rec,
            &store,
            REPLAY_RUNTIME_VERSION,
            limits(),
        )
        .unwrap();
        mutate(&mut bundle, &row, &store);
        assert_eq!(bundle.to_data(), *at(&row, "bundle"), "{name}");
        // Bind captured audit argument/result identities to actual native calls
        // and snapshots, rather than verifying unrelated golden event streams.
        for frame in array(at(&row, "original_audit")) {
            let p = at(frame, "payload");
            match text(at(frame, "event_type")) {
                "TOOL_STARTED" => {
                    let i = calls
                        .iter()
                        .position(|c| c.invocation_id == text(at(p, "invocation_id")))
                        .unwrap();
                    let call = &calls[i];
                    assert_eq!(text(at(p, "tool_id")), call.tool_id);
                    assert_eq!(text(at(p, "node_id")), call.node_id);
                    assert_eq!(
                        text(at(p, "argument_hash")),
                        argument_hash(call, limits()).unwrap()
                    );
                }
                "TOOL_COMPLETED" => {
                    let i = calls
                        .iter()
                        .position(|c| c.invocation_id == text(at(p, "invocation_id")))
                        .unwrap();
                    assert_eq!(
                        text(at(p, "snapshot_ref")),
                        records[i].result_ref.snapshot_id
                    );
                    assert_eq!(
                        at(p, "result_hash"),
                        at(&array(at(&row, "provider_results"))[i], "result_hash")
                    );
                }
                "EXECUTION_STARTED" => {
                    assert_eq!(text(at(p, "input_hash")), bundle.inputs_ref.value_hash);
                    assert_eq!(text(at(p, "context_hash")), bundle.context_ref.value_hash);
                }
                "EXECUTION_COMPLETED" | "EXECUTION_FAILED" => {
                    assert_eq!(
                        at(p, "status"),
                        at(&original.semantic_view(100_000).unwrap(), "status")
                    );
                }
                _ => {}
            }
        }
        audit_frames(
            at(&row, "original_audit"),
            skill.semantic_hash.as_str(),
            "exec-a",
            "TEST.R11_GATE",
        );
        audit_frames(
            at(&row, "replay_audit"),
            skill.semantic_hash.as_str(),
            "exec-b",
            "TEST.R11_GATE",
        );
        let env = ReplayRuntime {
            catalog: &catalog,
            authorizer: &auth,
            measurements: &measurements,
            options: options(),
        };
        let got = rt.block_on(replay_and_compare(
            &bundle,
            skill,
            replay_request(),
            &store,
            &env,
            REPLAY_RUNTIME_VERSION,
            limits(),
        ));
        if *at(&row, "rust_rejection") != ValueData::Null {
            let e = got.unwrap_err();
            let expected = at(&row, "rust_rejection");
            assert_eq!(
                format!("{:?}", e.kind),
                text(at(expected, "kind")),
                "{name}"
            );
            assert_eq!(e.path, text(at(expected, "path")), "{name}");
            assert_eq!(e.code(), None);
            if mode == "provider-failure" {
                assert!(boolean(at(at(&row, "oracle_report"), "matches")));
                false_matches += 1;
            }
        } else {
            let got = got.unwrap();
            let expected = at(&row, "oracle_report");
            assert_eq!(got.matches, boolean(at(expected, "matches")), "{name}");
            assert_eq!(
                got.execution.result.semantic_view(100_000).unwrap(),
                *at(expected, "result"),
                "{name}"
            );
            assert_eq!(
                num(got.execution.tool_call_count),
                *at(expected, "tool_call_count")
            );
            assert_eq!(
                arr(got.differences.iter().map(ReplayDifference::to_data)),
                *at(expected, "differences"),
                "{name}"
            );
        }
        assert_eq!(provider.calls.lock().unwrap().len(), count); // Replay cannot reach the live provider.
        assert_eq!(*at(&row, "live_write_provider_calls"), num(0));
    }
    assert_eq!(
        counts,
        BTreeMap::from([("0.1".into(), 21), ("0.2".into(), 21)])
    );
    assert_eq!(false_matches, 4);
}
fn text_num(v: &ValueData) -> usize {
    let ValueData::Number(n) = v else {
        panic!("number")
    };
    n.as_str().parse().unwrap()
}
#[test]
fn r11_recorded_write_replay_audit_hashes_and_no_live_write_gate() {
    let rt = tokio::runtime::Builder::new_current_thread()
        .build()
        .unwrap();
    let mut count = 0;
    let seed = w::seed();
    let request = w::call(at(&seed, "call_request"));
    let live = w::LiveTripwire::default();
    for line in include_str!("fixtures/r11-gate-oracle.jsonl").lines() {
        let row = w::row(line);
        if text(at(&row, "kind")) != "write" {
            continue;
        }
        count += 1;
        let spec = w::spec(at(&row, "spec"));
        let store = w::TestProtectedStore::new(0);
        let bundle = WriteReplayEvidenceComposer::new(
            &store,
            30.into(),
            DataClassification::Confidential,
            limits(),
        )
        .unwrap()
        .compose(&spec)
        .unwrap();
        assert_eq!(bundle.to_data(), *at(&row, "bundle"));
        let loader = WriteReplayEvidenceLoader::new(&store, limits());
        for _ in 0..2 {
            let mut session =
                ReplayWriteSession::open(&bundle, &loader, &principal(), limits()).unwrap();
            let d = if spec.write_request.is_some() {
                Some(rt.block_on(session.execute_write(&request)).unwrap())
            } else {
                None
            };
            session.assert_complete().unwrap();
            let payload = obj([
                ("manifest_hash", txt(bundle.manifest_hash())),
                ("write_call_count", num(session.write_call_count())),
                (
                    "automatic_retry_allowed",
                    ValueData::Bool(d.as_ref().is_some_and(|d| d.automatic_retry_allowed())),
                ),
                (
                    "side_effect_performed",
                    ValueData::Bool(d.as_ref().is_some_and(|d| d.side_effect_performed())),
                ),
                (
                    "reconciliation_required",
                    ValueData::Bool(d.as_ref().is_some_and(|d| d.reconciliation_required())),
                ),
                (
                    "commit_state",
                    d.as_ref().map_or(ValueData::Null, |d| {
                        txt(d.outcome().metadata().commit_state.as_str())
                    }),
                ),
                (
                    "verification_status",
                    session
                        .verification()
                        .map_or(ValueData::Null, |v| txt(v.metadata().status.as_str())),
                ),
            ]);
            assert_eq!(payload, *at(&row, "payload"));
            let mut frames = array(at(&row, "audit")).to_vec();
            for (frame, record) in frames.iter_mut().zip(bundle.records()) {
                let ValueData::Object(f) = frame else {
                    unreachable!()
                };
                f.insert("payload".into(), record.to_data());
                f.insert("snapshot".into(), record.snapshot_ref().to_data());
            }
            let ValueData::Object(last) = frames.last_mut().unwrap() else {
                unreachable!()
            };
            last.insert("payload".into(), payload);
            audit_frames(
                &ValueData::Array(frames),
                spec.identity.metadata().skill_semantic_hash.as_str(),
                spec.identity.metadata().execution_id.as_str(),
                "TEST.WRITE_REPLAY",
            );
        }
        assert_eq!(live.0.load(Ordering::SeqCst), 0);
        assert_eq!(*at(&row, "live_write_provider_calls"), num(0));
    }
    assert_eq!(count, 7);
}
