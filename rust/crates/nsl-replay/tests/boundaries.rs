mod support;
use nsl_audit::*;
use nsl_contract::*;
use nsl_core::*;
use nsl_replay::*;
use nsl_runtime::*;
use std::{collections::BTreeMap, sync::Arc};
use support::*;
fn rt() -> tokio::runtime::Runtime {
    tokio::runtime::Builder::new_current_thread()
        .enable_time()
        .build()
        .unwrap()
}
fn seed() -> Arc<nsl_ir::SkillObject> {
    let row = include_str!("fixtures/replay-oracle.jsonl")
        .lines()
        .map(|l| json(l.as_bytes()))
        .find(|r| text(at(r, "kind")) == "pipeline" && text(at(r, "name")) == "0.2-1-0.1.0")
        .unwrap();
    Arc::new(nsl_ir::NsoCodec::decode(&unhex(text(at(&row, "nso"))), options().nso_limits).unwrap())
}
fn live<'a>(
    r: &tokio::runtime::Runtime,
    skill: Arc<nsl_ir::SkillObject>,
    catalog: &ToolContractCatalog,
    rec: &RecordingToolExecutor<'a>,
) -> ExecutionResult {
    r.block_on(
        RuntimeEngine::new(
            catalog,
            rec,
            &StaticReadAuthorizer::default(),
            &InMemoryToolMeasurementSink::default(),
            options(),
        )
        .execute(skill, execution_request()),
    )
    .unwrap()
}
#[test]
fn request_rejections_precede_provider_and_recording() {
    let rt = rt();
    let c = contract(ty("Int"), DataClassification::Confidential);
    let catalog = catalog(c.clone());
    let store = CountingStore::new();
    let provider = Provider::new(result(&c, Value::Int(7.into())));
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        limits(),
    );
    for mutation in ["unknown", "version", "hash", "names", "type", "value"] {
        let mut req = request(&c);
        match mutation {
            "unknown" => req.tool_id = "OTHER".into(),
            "version" => req.tool_version = "2.0.0".into(),
            "hash" => req.contract_hash = "wrong".into(),
            "names" => req.arguments.clear(),
            "type" => {
                req.arguments.insert(
                    "x".into(),
                    ValueEnvelope::complete(
                        Value::Int(1.into()),
                        ty("String"),
                        DataClassification::Public,
                    ),
                );
            }
            "value" => {
                req.arguments.insert(
                    "x".into(),
                    ValueEnvelope::complete(
                        Value::Bool(true),
                        ty("Int"),
                        DataClassification::Public,
                    ),
                );
            }
            _ => unreachable!(),
        }
        assert!(
            rt.block_on(rec.execute(&req, CancellationSignal::default()))
                .is_err()
        );
    }
    assert_eq!(provider.count(), 0);
    assert_eq!(store.put_count(), 0);
    assert!(rec.recorded_calls().unwrap().is_empty());
    for capability in ["CUSTOM", "TRANSACTION"] {
        let c = ToolContract::new(ToolContractSpec {
            tool_id: "TEST.READ".into(),
            version: "1.0.0".into(),
            capability: capability.into(),
            input_types: vec![],
            output_type: ty("Int"),
            required_scope: "read".into(),
            output_classification: DataClassification::Internal,
            options: ToolContractOptions::default(),
        })
        .unwrap();
        let catalog = catalog::make(c.clone());
        let rec = RecordingToolExecutor::new(
            &provider,
            &catalog,
            &store,
            DataHandlingPolicy::default(),
            limits(),
        );
        assert!(
            rt.block_on(rec.execute(&request(&c), CancellationSignal::default()))
                .is_err()
        );
    }
    assert_eq!(provider.count(), 0);
}
mod catalog {
    pub fn make(c: nsl_contract::ToolContract) -> nsl_contract::ToolContractCatalog {
        nsl_contract::ToolContractCatalog::new([c]).unwrap()
    }
}
#[test]
fn classification_downgrade_is_rejected_by_runtime_before_any_result_persistence() {
    let rt = rt();
    let c = contract(ty("Int"), DataClassification::Confidential);
    let catalog = catalog(c.clone());
    let store = CountingStore::new();
    let mut bad = result(&c, Value::Int(7.into()));
    bad.classification = DataClassification::Public;
    let provider = DynamicProvider(Provider::new(bad));
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        limits(),
    );
    let got = live(&rt, seed(), &catalog, &rec);
    assert_eq!(got.status, ExecutionStatus::ToolError);
    let error = got.error.unwrap();
    assert_eq!(error.code, "NSL-E4101");
    assert_eq!(
        error.detail_code.as_deref(),
        Some("OUTPUT_CONTRACT_VIOLATION")
    );
    assert_eq!(provider.0.count(), 1);
    assert_eq!(store.put_count(), 0);
    assert!(rec.recorded_calls().unwrap().is_empty());
}
#[test]
fn snapshot_failure_provider_failure_and_cancel_cleanup_preserve_outcomes() {
    struct Failure;
    impl ToolExecutionPort for Failure {
        fn execute<'a>(
            &'a self,
            _: &'a ToolCallRequest,
            _: CancellationSignal,
        ) -> ToolExecutionFuture<'a> {
            Box::pin(async { Err(ToolCallError::Cancelled) })
        }
    }
    let rt = rt();
    let c = contract(ty("Int"), DataClassification::Confidential);
    let catalog = catalog(c.clone());
    let mut store = CountingStore::new();
    store.fail = true;
    let provider = Provider::new(result(&c, Value::Int(7.into())));
    let req = request(&c);
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        limits(),
    );
    assert!(
        rt.block_on(rec.execute(&req, CancellationSignal::default()))
            .is_err()
    );
    assert_eq!(store.put_count(), 1);
    assert!(rec.recorded_calls().unwrap().is_empty());
    let store = CountingStore::new();
    let rec = RecordingToolExecutor::new(
        &Failure,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        limits(),
    );
    assert_eq!(
        rt.block_on(rec.execute(&req, CancellationSignal::default())),
        Err(ToolCallError::Cancelled)
    );
    assert_eq!(store.put_count(), 0);
    // A provider may suppress cancellation and return a valid result; do not drop it.
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        limits(),
    );
    let cancel = CancellationSignal::default();
    cancel.request();
    assert!(rt.block_on(rec.execute(&req, cancel)).is_ok());
    assert_eq!(store.put_count(), 1);
    assert_eq!(rec.recorded_calls().unwrap().len(), 1);
}
#[test]
fn bundle_bindings_snapshot_tenants_and_current_permissions_are_rechecked() {
    let rt = rt();
    let c = contract(ty("Int"), DataClassification::Confidential);
    let catalog = catalog(c.clone());
    let store = store();
    let provider = DynamicProvider(Provider::new(result(&c, Value::Int(7.into()))));
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        limits(),
    );
    let skill = seed();
    let req = execution_request();
    let original = live(&rt, skill.clone(), &catalog, &rec);
    let create =
        |original: &ExecutionResult, rec: &RecordingToolExecutor<'_>, store: &dyn SnapshotStore| {
            create_replay_bundle(
                &skill,
                &req,
                original,
                rec,
                store,
                REPLAY_RUNTIME_VERSION,
                limits(),
            )
        };
    let bundle = create(&original, &rec, &store).unwrap();
    assert!(bundle.validate().is_ok());
    for field in [
        "semantic",
        "tenant",
        "execution",
        "runtime",
        "input-tenant",
        "context-tenant",
        "tool-tenant",
        "original-tenant",
    ] {
        let mut b = bundle.clone();
        match field {
            "semantic" => b.semantic_hash.clear(),
            "tenant" => b.tenant_id.clear(),
            "execution" => b.original_execution_id.clear(),
            "runtime" => b.runtime_version.clear(),
            "input-tenant" => b.inputs_ref.tenant_id = "other".into(),
            "context-tenant" => b.context_ref.tenant_id = "other".into(),
            "tool-tenant" => b.tool_calls[0].result_ref.tenant_id = "other".into(),
            "original-tenant" => b.original_result_ref.as_mut().unwrap().tenant_id = "other".into(),
            _ => unreachable!(),
        };
        assert!(b.validate().is_err(), "{field}");
    }
    for mutate in ["exec", "hash"] {
        let mut bad = original.clone();
        if mutate == "exec" {
            bad.execution_id = "other".into();
        } else {
            bad.semantic_hash = "wrong".into();
        }
        assert_eq!(
            create(&bad, &rec, &store).unwrap_err().kind,
            ReplayErrorKind::Binding
        );
    }
    let other = CountingStore::new();
    assert_eq!(
        create(&original, &rec, &other).unwrap_err().kind,
        ReplayErrorKind::Binding
    );
    let other_policy = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::new(DataClassification::Internal, 1.into(), 90.into()).unwrap(),
        limits(),
    );
    assert_eq!(
        create(&original, &other_policy, &store).unwrap_err().kind,
        ReplayErrorKind::Binding
    );
    for mutation in ["tenant", "unverified", "scope"] {
        let mut p = principal();
        match mutation {
            "tenant" => p.tenant_id = "other".into(),
            "unverified" => p.verification = PrincipalVerification::Unverified,
            "scope" => p.scopes.clear(),
            _ => unreachable!(),
        };
        assert!(load_replay_inputs(&bundle, &store, &p, limits()).is_err());
    }
    let reference = store
        .put(
            "tenant-a",
            &SnapshotValue::Encoded(ValueData::Null),
            DataClassification::Public,
            &30.into(),
            None,
        )
        .unwrap();
    let mut bad = bundle.clone();
    bad.inputs_ref = reference;
    assert_eq!(
        load_replay_inputs(&bad, &store, &principal(), limits())
            .unwrap_err()
            .kind,
        ReplayErrorKind::InvalidSnapshot
    );
    let environment = ReplayRuntime {
        catalog: &catalog,
        authorizer: &StaticReadAuthorizer::default(),
        measurements: &InMemoryToolMeasurementSink::default(),
        options: options(),
    };
    for mutation in [
        "version",
        "missing",
        "scalar",
        "nsl",
        "execution",
        "hash",
        "runtime",
    ] {
        let mut b = bundle.clone();
        let mut request = replay_request();
        let version = if mutation == "version" {
            ""
        } else {
            REPLAY_RUNTIME_VERSION
        };
        match mutation {
            "missing" => b.original_result_ref = None,
            "scalar" | "nsl" => {
                b.original_result_ref = Some(
                    store
                        .put(
                            "tenant-a",
                            &if mutation == "scalar" {
                                SnapshotValue::Encoded(num(1))
                            } else {
                                SnapshotValue::Nsl(Value::Record(BTreeMap::new()))
                            },
                            DataClassification::Public,
                            &30.into(),
                            None,
                        )
                        .unwrap(),
                )
            }
            "execution" => request.execution_id = " ",
            "hash" => b.semantic_hash = "wrong".into(),
            "runtime" => {
                request.principal.scopes.remove("nsl:skill:execute");
            }
            _ => {}
        }
        let got = rt.block_on(replay_and_compare(
            &b,
            skill.clone(),
            request,
            &store,
            &environment,
            version,
            limits(),
        ));
        if mutation == "runtime" {
            assert!(got.is_err() || !got.unwrap().matches);
        } else {
            assert!(got.is_err(), "{mutation}");
        }
    }
    assert_eq!(provider.0.count(), 1);
    // Fresh semantic differences are structured, rather than a boolean-only report.
    let mut altered = bundle.clone();
    let mut data = original.semantic_view(100_000).unwrap();
    if let ValueData::Object(o) = &mut data {
        o.insert("extra".into(), num(1));
    }
    altered.original_result_ref = Some(
        store
            .put(
                "tenant-a",
                &SnapshotValue::Encoded(data),
                DataClassification::Public,
                &30.into(),
                None,
            )
            .unwrap(),
    );
    let report = rt
        .block_on(replay_and_compare(
            &altered,
            skill,
            replay_request(),
            &store,
            &environment,
            REPLAY_RUNTIME_VERSION,
            limits(),
        ))
        .unwrap();
    assert!(!report.matches);
    assert_eq!(report.differences[0].path, "/extra");
}
#[test]
fn explicit_comparison_limits_and_detached_replay_values() {
    let v = json(br#"{"a":[0,1]}"#);
    for (bytes, depth, nodes, ok) in [
        (10, 2, 4, false),
        (11, 2, 4, true),
        (12, 2, 4, true),
        (11, 1, 4, false),
        (11, 3, 4, true),
        (11, 2, 3, false),
        (11, 2, 5, true),
        (0, 0, 0, false),
    ] {
        let l = ReplayLimits {
            json: JsonLimits {
                max_bytes: bytes,
                max_depth: depth,
                max_nodes: nodes,
            },
            max_decimal_bytes: bytes,
        };
        assert_eq!(
            compare_replay_values(&v, &v, l).is_ok(),
            ok,
            "{bytes}/{depth}/{nodes}"
        );
    }
    assert!(
        compare_replay_values(
            &ValueData::Null,
            &v,
            ReplayLimits {
                json: JsonLimits {
                    max_bytes: 4,
                    max_depth: 1,
                    max_nodes: 1
                },
                max_decimal_bytes: 4
            }
        )
        .is_err()
    );
    let rt = rt();
    let c = contract(
        TypeRef::new(TypeKind::List(Box::new(ty("Int")))).unwrap(),
        DataClassification::Confidential,
    );
    let catalog = catalog(c.clone());
    let store = store();
    let provider = Provider::new(result(&c, Value::List(vec![Value::Int(1.into())])));
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        limits(),
    );
    let req = request(&c);
    rt.block_on(rec.execute(&req, CancellationSignal::default()))
        .unwrap();
    let calls = rec.recorded_calls().unwrap();
    let exe = ReplayToolExecutor::new(&calls, &store, limits());
    let mut returned = exe.replay(&req).unwrap();
    returned.value = Value::Null;
    assert_eq!(exe.call_count().unwrap(), 1);
    exe.assert_consumed().unwrap();
    let exe = ReplayToolExecutor::new(&calls, &store, limits());
    assert_ne!(exe.replay(&req).unwrap().value, returned.value);
    let mut wrong = req.clone();
    wrong.tool_id = "wrong".into();
    let exe = ReplayToolExecutor::new(&calls, &store, limits());
    assert!(
        rt.block_on(exe.execute(&wrong, CancellationSignal::default()))
            .is_err()
    );
    assert_eq!(
        exe.last_error().unwrap().unwrap().kind,
        ReplayErrorKind::Invocation
    );
    assert_eq!(
        exe.assert_consumed().unwrap_err().kind,
        ReplayErrorKind::Invocation
    );
    let exe = ReplayToolExecutor::new(&[], &store, limits());
    assert!(exe.last_error().unwrap().is_none());
    assert!(
        rt.block_on(exe.execute(&req, CancellationSignal::default()))
            .is_err()
    );
    assert_eq!(
        exe.last_error().unwrap().unwrap().kind,
        ReplayErrorKind::ExtraCall
    );
    assert_eq!(
        exe.assert_consumed().unwrap_err().kind,
        ReplayErrorKind::ExtraCall
    );
    let err = compare_replay_values(
        &v,
        &v,
        ReplayLimits {
            json: JsonLimits {
                max_bytes: 0,
                ..limits().json
            },
            ..limits()
        },
    )
    .unwrap_err();
    assert_eq!(err.code(), None);
    assert!(std::error::Error::source(&err).is_none());
    assert!(err.to_string().contains("$.original"));
}

#[test]
fn malformed_or_oversized_result_snapshots_are_rejected_without_live_fallback() {
    struct Replacement<'a> {
        inner: &'a dyn SnapshotStore,
        value: SnapshotValue,
    }
    impl SnapshotStore for Replacement<'_> {
        fn put(
            &self,
            t: &str,
            v: &SnapshotValue,
            c: DataClassification,
            d: &Integer,
            h: Option<&SnapshotValue>,
        ) -> SnapshotResult<SnapshotRef> {
            self.inner.put(t, v, c, d, h)
        }
        fn get(&self, r: &SnapshotRef, p: &dyn SnapshotPrincipal) -> SnapshotResult<SnapshotValue> {
            self.inner.get(r, p)?;
            Ok(self.value.clone())
        }
        fn delete(&self, r: &SnapshotRef, p: &dyn SnapshotPrincipal) -> SnapshotResult<()> {
            self.inner.delete(r, p)
        }
        fn purge_expired(&self) -> SnapshotResult<usize> {
            self.inner.purge_expired()
        }
    }
    let rt = rt();
    let c = contract(ty("Int"), DataClassification::Confidential);
    let catalog = catalog(c.clone());
    let store = store();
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
    let calls = rec.recorded_calls().unwrap();
    let raw = store.get(&calls[0].result_ref, &principal()).unwrap();
    for mutation in [
        "encoded",
        "scalar",
        "short",
        "missing-value",
        "missing-type",
        "invalid-type",
        "snapshot",
        "missing-snapshot",
        "missing-text",
        "text-type",
        "presence",
        "completeness",
        "classification",
        "bounded",
    ] {
        let mut value = raw.clone();
        let mut l = limits();
        match mutation {
            "encoded" => value = SnapshotValue::Encoded(ValueData::Null),
            "scalar" => value = SnapshotValue::Nsl(Value::Null),
            "bounded" => l.json.max_bytes = 1,
            _ => {
                let SnapshotValue::Nsl(Value::Record(o)) = &mut value else {
                    unreachable!()
                };
                match mutation {
                    "short" => {
                        o.remove("value");
                    }
                    "missing-value" | "missing-type" | "missing-snapshot" | "missing-text" => {
                        let key = match mutation {
                            "missing-value" => "value",
                            "missing-type" => "type_info",
                            "missing-snapshot" => "snapshot_ref",
                            _ => "tool_id",
                        };
                        o.remove(key);
                        o.insert("unexpected".into(), Value::Null);
                    }
                    "invalid-type" => {
                        o.insert("type_info".into(), Value::Null);
                    }
                    "snapshot" => {
                        o.insert("snapshot_ref".into(), Value::Int(1.into()));
                    }
                    "text-type" => {
                        o.insert("tool_id".into(), Value::Null);
                    }
                    key => {
                        o.insert(key.into(), Value::String("INVALID_METADATA".into()));
                    }
                }
            }
        }
        let adapter = Replacement {
            inner: &store,
            value,
        };
        let exe = ReplayToolExecutor::new(&calls, &adapter, l);
        assert!(exe.replay(&req).is_err(), "{mutation}");
    }
    assert_eq!(provider.count(), 1);
    // Byte/depth/node budget failures are prior to persistence too.
    let constrained = ReplayLimits {
        json: JsonLimits {
            max_bytes: 1,
            ..limits().json
        },
        ..limits()
    };
    let store = CountingStore::new();
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        constrained,
    );
    assert!(
        rt.block_on(rec.execute(&req, CancellationSignal::default()))
            .is_err()
    );
    assert_eq!(store.put_count(), 0);
    let huge = Provider::new(result(&c, Value::Int(7.into())));
    let mut l = limits();
    l.max_decimal_bytes = 0;
    let rec = RecordingToolExecutor::new(&huge, &catalog, &store, DataHandlingPolicy::default(), l);
    assert!(
        rt.block_on(rec.execute(&req, CancellationSignal::default()))
            .is_ok()
    );
}

#[test]
fn missing_context_paths_native_empty_types_and_serialization_limits() {
    let rt = rt();
    let c = contract(ty("Int"), DataClassification::Confidential);
    let catalog = catalog(c.clone());
    let store = store();
    let provider = DynamicProvider(Provider::new(result(&c, Value::Int(7.into()))));
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        limits(),
    );
    let skill = seed();
    let original = live(&rt, skill.clone(), &catalog, &rec);
    for context in [
        BTreeMap::new(),
        BTreeMap::from([("user".into(), Value::String("scalar".into()))]),
        BTreeMap::from([("user".into(), Value::Record(BTreeMap::new()))]),
    ] {
        let request = ExecutionRequest::new(
            "exec-a".into(),
            execution_request().inputs().clone(),
            context,
            execution_request().security_context().clone(),
            None,
        )
        .unwrap();
        let b = create_replay_bundle(
            &skill,
            &request,
            &original,
            &rec,
            &store,
            REPLAY_RUNTIME_VERSION,
            limits(),
        )
        .unwrap();
        assert!(
            load_replay_inputs(&b, &store, &principal(), limits())
                .unwrap()
                .1
                .is_empty()
        );
    }
    let mut no_declarations = (*skill).clone();
    no_declarations.inputs.clear();
    no_declarations.contexts.clear();
    no_declarations.outputs.clear();
    let b = create_replay_bundle(
        &no_declarations,
        &execution_request(),
        &original,
        &rec,
        &store,
        REPLAY_RUNTIME_VERSION,
        limits(),
    )
    .unwrap();
    assert_eq!(b.inputs_ref.classification, DataClassification::Public);
    assert_eq!(
        b.original_result_ref.unwrap().classification,
        DataClassification::Public
    );
    let mut wrong = original.clone();
    wrong.outputs = vec![
        EmitRecord::new(vec![(
            "value".into(),
            ValueEnvelope::complete(
                Value::Decimal("1.234".parse().unwrap()),
                ty("Decimal"),
                DataClassification::Public,
            ),
        )])
        .unwrap(),
    ];
    let constrained = ReplayLimits {
        max_decimal_bytes: 1,
        ..limits()
    };
    assert_eq!(
        create_replay_bundle(
            &skill,
            &execution_request(),
            &wrong,
            &rec,
            &store,
            REPLAY_RUNTIME_VERSION,
            constrained
        )
        .unwrap_err()
        .kind,
        ReplayErrorKind::Encoding
    );
    let mut old = result(&c, Value::Int(7.into()));
    old.snapshot_ref = Some("preexisting-result-ref".into());
    let provider = Provider::new(old);
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        limits(),
    );
    let req = request(&c);
    let recorded = rt
        .block_on(rec.execute(&req, CancellationSignal::default()))
        .unwrap();
    let calls = rec.recorded_calls().unwrap();
    assert_eq!(
        ReplayToolExecutor::new(&calls, &store, limits())
            .replay(&req)
            .unwrap(),
        recorded
    );
    let empty_enum = TypeRef::new(TypeKind::Enum {
        name: "Empty".into(),
        values: vec![],
    })
    .unwrap();
    for ty in [
        TypeRef::new(TypeKind::List(Box::new(empty_enum))).unwrap(),
        TypeRef::new(TypeKind::List(Box::new(
            TypeRef::new(TypeKind::Record {
                name: "Empty".into(),
                fields: vec![],
            })
            .unwrap(),
        )))
        .unwrap(),
    ] {
        let c = contract(ty, DataClassification::Confidential);
        let catalog = catalog::make(c.clone());
        let provider = Provider::new(result(&c, Value::List(vec![])));
        let rec = RecordingToolExecutor::new(
            &provider,
            &catalog,
            &store,
            DataHandlingPolicy::default(),
            limits(),
        );
        let req = request(&c);
        let original = rt
            .block_on(rec.execute(&req, CancellationSignal::default()))
            .unwrap();
        let calls = rec.recorded_calls().unwrap();
        assert_eq!(
            ReplayToolExecutor::new(&calls, &store, limits())
                .replay(&req)
                .unwrap(),
            original
        );
    }
    let bundle = create_replay_bundle(
        &skill,
        &execution_request(),
        &original,
        &rec,
        &store,
        REPLAY_RUNTIME_VERSION,
        limits(),
    )
    .unwrap();
    let mut limited = options();
    limited.nso_limits.max_bytes = 0;
    let environment = ReplayRuntime {
        catalog: &catalog,
        authorizer: &StaticReadAuthorizer::default(),
        measurements: &InMemoryToolMeasurementSink::default(),
        options: limited,
    };
    assert_eq!(
        rt.block_on(replay_previous_execution(
            &bundle,
            skill,
            replay_request(),
            &store,
            &environment,
            limits()
        ))
        .unwrap_err()
        .kind,
        ReplayErrorKind::Runtime
    );
}

#[test]
fn oversized_provider_values_and_decimal_expansion_fail_before_store_calls() {
    let rt = rt();
    let store = CountingStore::new();
    for (ty, value, bytes, decimal) in [
        (ty("String"), Value::String("a".repeat(100)), 30, 1000),
        (
            ty("Decimal"),
            Value::Decimal("1.234".parse().unwrap()),
            1000,
            1,
        ),
    ] {
        let c = contract(ty, DataClassification::Confidential);
        let catalog = catalog(c.clone());
        let provider = Provider::new(result(&c, value));
        let l = ReplayLimits {
            json: JsonLimits {
                max_bytes: bytes,
                ..limits().json
            },
            max_decimal_bytes: decimal,
        };
        let rec = RecordingToolExecutor::new(
            &provider,
            &catalog,
            &store,
            DataHandlingPolicy::default(),
            l,
        );
        assert!(
            rt.block_on(rec.execute(&request(&c), CancellationSignal::default()))
                .is_err()
        );
        assert_eq!(provider.count(), 1);
        assert_eq!(store.put_count(), 0);
        assert!(rec.recorded_calls().unwrap().is_empty());
    }
}

#[test]
fn oracle_control_character_whitespace_ids_fail_before_snapshot_access() {
    let rt = rt();
    let c = contract(ty("Int"), DataClassification::Confidential);
    let catalog = catalog(c.clone());
    let store = store();
    let provider = DynamicProvider(Provider::new(result(&c, Value::Int(7.into()))));
    let rec = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        limits(),
    );
    let skill = seed();
    let original = live(&rt, skill.clone(), &catalog, &rec);
    let bundle = create_replay_bundle(
        &skill,
        &execution_request(),
        &original,
        &rec,
        &store,
        REPLAY_RUNTIME_VERSION,
        limits(),
    )
    .unwrap();
    let denied = ExpiredStore(&store);
    let environment = ReplayRuntime {
        catalog: &catalog,
        authorizer: &StaticReadAuthorizer::default(),
        measurements: &InMemoryToolMeasurementSink::default(),
        options: options(),
    };
    // Python str.strip includes these four C0 separators beyond Rust str.trim.
    // An expired store proves that admission wins over any attempted snapshot read.
    for execution_id in [
        "", " ", "\u{1c}", "\u{1d}", "\u{1e}", "\u{1f}", "\u{85}", "\u{a0}",
    ] {
        let request = ReplayRequest {
            execution_id,
            ..replay_request()
        };
        let error = rt
            .block_on(replay_previous_execution(
                &bundle,
                skill.clone(),
                request,
                &denied,
                &environment,
                limits(),
            ))
            .unwrap_err();
        assert_eq!(error.kind, ReplayErrorKind::Identity);
        assert_eq!(error.path, "$.replay_execution_id");
    }
}
