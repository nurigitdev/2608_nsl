use super::*;
use nsl_audit::SnapshotValue;
use nsl_core::*;
use std::panic::{AssertUnwindSafe, catch_unwind};
#[path = "../support/mod.rs"]
mod h;

#[test]
fn private_restore_rechecks_all_recorded_identities_and_corrupt_result_fields() {
    let contract = h::contract(h::ty("Int"), DataClassification::Internal);
    let catalog = h::catalog(contract.clone());
    let store = h::store();
    let request = h::request(&contract);
    let original = h::result(&contract, Value::Int(7.into()));
    let reference = store
        .put(
            "tenant-a",
            &crate::envelope::encode(&original, h::limits()).unwrap(),
            DataClassification::Internal,
            &90.into(),
            None,
        )
        .unwrap();
    let expected = RecordedToolCall {
        tool_id: request.tool_id.clone(),
        tool_version: request.tool_version.clone(),
        argument_hash: argument_hash(&request, h::limits()).unwrap(),
        result_ref: reference,
    };
    let replay = ReplayToolExecutor::new(&[], &store, h::limits()).with_catalog(&catalog);
    assert!(
        ReplayToolExecutor::new(&[], &store, h::limits())
            .restore(0, &expected, &request)
            .is_ok()
    );
    assert!(replay.restore(0, &expected, &request).is_ok());
    for field in ["tool_id", "tool_version", "argument_hash"] {
        let mut expected = expected.clone();
        match field {
            "tool_id" => expected.tool_id = "OTHER".into(),
            "tool_version" => expected.tool_version = "2.0.0".into(),
            _ => expected.argument_hash = "wrong".into(),
        }
        assert_eq!(
            replay.restore(3, &expected, &request).unwrap_err().kind,
            ReplayErrorKind::Invocation
        );
    }
    let empty = nsl_contract::ToolContractCatalog::new([]).unwrap();
    let replay_empty = ReplayToolExecutor::new(&[], &store, h::limits()).with_catalog(&empty);
    assert_eq!(
        replay_empty
            .restore(3, &expected, &request)
            .unwrap_err()
            .path,
        "$.calls[3].contract"
    );
    let mut bad_request = request.clone();
    bad_request.contract_hash = "wrong".into();
    assert_eq!(
        replay.restore(3, &expected, &bad_request).unwrap_err().path,
        "$.calls[3].request"
    );
    let mut huge = request.clone();
    huge.arguments.insert(
        "x".into(),
        ValueEnvelope::complete(
            Value::Decimal("1E100001".parse().unwrap()),
            h::ty("Decimal"),
            DataClassification::Public,
        ),
    );
    assert!(
        replay
            .restore(3, &expected, &huge)
            .unwrap_err()
            .path
            .starts_with("$.calls[3].arguments")
    );
    let custom = nsl_contract::ToolContract::new(nsl_contract::ToolContractSpec {
        tool_id: contract.tool_id().into(),
        version: contract.version().into(),
        capability: "CUSTOM".into(),
        input_types: vec![],
        output_type: h::ty("Int"),
        required_scope: "read".into(),
        output_classification: DataClassification::Internal,
        options: nsl_contract::ToolContractOptions::default(),
    })
    .unwrap();
    let custom_catalog = h::catalog(custom);
    let custom_replay =
        ReplayToolExecutor::new(&[], &store, h::limits()).with_catalog(&custom_catalog);
    assert_eq!(
        custom_replay
            .restore(3, &expected, &request)
            .unwrap_err()
            .path,
        "$.calls[3].contract.capability"
    );
    for field in [
        "tool_id",
        "tool_version",
        "value",
        "result_hash",
        "classification",
        "type_info",
        "snapshot_ref",
    ] {
        let mut result = original.clone();
        match field {
            "tool_id" => result.tool_id = "OTHER".into(),
            "tool_version" => result.tool_version = "2.0.0".into(),
            "value" => result.value = Value::Bool(false),
            "result_hash" => result.result_hash = format!("sha256:{}", "f".repeat(64)),
            "classification" => result.classification = DataClassification::Confidential,
            "snapshot_ref" => result.snapshot_ref = Some(String::new()),
            _ => result.type_info = h::ty("String"),
        }
        let value: SnapshotValue = crate::envelope::encode(&result, h::limits()).unwrap();
        let reference = store
            .put(
                "tenant-a",
                &value,
                DataClassification::Internal,
                &90.into(),
                None,
            )
            .unwrap();
        let mut changed = expected.clone();
        changed.result_ref = reference;
        let error = replay.restore(3, &changed, &request).unwrap_err();
        assert!(error.path.starts_with("$.calls[3]"), "{field}: {error:?}");
        assert!(error.code().is_none());
    }
    let first = error(ReplayErrorKind::Invocation, "$.calls[0].arguments");
    assert_eq!(replay.complete(Err(first.clone())), Err(first.clone()));
    assert_eq!(replay.complete(Ok(original)), Err(first));
}

#[test]
fn poisoned_recording_and_completion_locks_return_safe_errors() {
    let contract = h::contract(h::ty("Int"), DataClassification::Internal);
    let catalog = h::catalog(contract.clone());
    let store = h::store();
    let provider = h::Provider::new(h::result(&contract, Value::Int(7.into())));
    let recorder = RecordingToolExecutor::new(
        &provider,
        &catalog,
        &store,
        DataHandlingPolicy::default(),
        h::limits(),
    );
    let _ = catch_unwind(AssertUnwindSafe(|| {
        let _lock = recorder.calls.lock().unwrap();
        panic!("synthetic recording lock poison");
    }));
    assert_eq!(
        recorder.recorded_calls().unwrap_err().kind,
        ReplayErrorKind::State
    );
    let runtime = tokio::runtime::Builder::new_current_thread()
        .build()
        .unwrap();
    assert!(
        runtime
            .block_on(recorder.execute(&h::request(&contract), CancellationSignal::default()))
            .is_err()
    );
    assert_eq!(provider.count(), 1);
    let replay = ReplayToolExecutor::new(&[], &store, h::limits());
    let _ = catch_unwind(AssertUnwindSafe(|| {
        let _lock = replay.state.lock().unwrap();
        panic!("synthetic completion lock poison");
    }));
    assert_eq!(
        replay
            .complete(Ok(h::result(&contract, Value::Int(7.into()))))
            .unwrap_err()
            .kind,
        ReplayErrorKind::State
    );
}

#[test]
fn snapshot_value_and_type_decimal_expansion_fail_before_projection() {
    let contract = h::contract(h::ty("Int"), DataClassification::Internal);
    let original = h::result(&contract, Value::Int(7.into()));
    let mut huge = original.clone();
    huge.value = Value::Decimal("1E100001".parse().unwrap());
    assert_eq!(
        crate::envelope::encode(&huge, h::limits())
            .unwrap_err()
            .kind,
        ReplayErrorKind::Encoding
    );
    let mut value = crate::envelope::encode(&original, h::limits()).unwrap();
    let SnapshotValue::Nsl(Value::Record(fields)) = &mut value else {
        panic!("snapshot record")
    };
    fields.insert(
        "type_info".into(),
        Value::Decimal("1E10001".parse().unwrap()),
    );
    let limits = ReplayLimits {
        max_decimal_bytes: 8,
        ..h::limits()
    };
    assert_eq!(
        crate::envelope::decode(value, limits).unwrap_err().kind,
        ReplayErrorKind::InvalidSnapshot
    );
}
