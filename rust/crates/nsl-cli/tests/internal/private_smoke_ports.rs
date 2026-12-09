use super::*;
use std::collections::BTreeMap;

fn fixture() -> ValueData {
    config::json(FIXTURE, nsl_integration::MAX_INTEGRATION_DOCUMENT_BYTES).unwrap()
}

#[test]
fn optional_mock_metadata_and_contract_verification_remain_explicit() {
    let optional = ValueData::Object(BTreeMap::from([("value".into(), ValueData::Null)]));
    assert_eq!(data::optional(&optional, "value"), None);
    let mut b = fixture();
    let ValueData::Array(contracts) = child(&mut b, "contracts") else {
        panic!("contracts")
    };
    let write = contracts
        .iter_mut()
        .find(|c| data::get(c, "capability") == "WRITE")
        .unwrap();
    let ValueData::Object(semantics) = child(write, "write_semantics") else {
        panic!("semantics")
    };
    semantics.insert("verification".into(), ValueData::Null);
    assert!(
        data::write_contract(write)
            .write_semantics()
            .unwrap()
            .verification()
            .is_none()
    );
}

fn child<'a>(value: &'a mut ValueData, key: &str) -> &'a mut ValueData {
    let ValueData::Object(fields) = value else {
        panic!("fixture object")
    };
    fields.get_mut(key).unwrap()
}
fn runtime() -> tokio::runtime::Runtime {
    tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap()
}

#[test]
fn smoke_claim_conflicts_and_release_preserve_private_state() {
    let ports = Ports::new(fixture());
    runtime().block_on(async {
        ports.state.lock().unwrap().claimed = true;
        assert_eq!(
            ports
                .claim("execution", &1.into(), "claim")
                .await
                .unwrap_err(),
            ResumeClaimError::Live
        );
        ports
            .release("execution", &1.into(), "claim")
            .await
            .unwrap();
        assert!(!ports.state.lock().unwrap().claimed);
        ports.state.lock().unwrap().consumed = true;
        assert_eq!(
            ports
                .claim("execution", &1.into(), "claim")
                .await
                .unwrap_err(),
            ResumeClaimError::Consumed
        );
        assert_eq!(ports.observation().events, ["claim", "release", "claim"]);
    });
}

#[test]
fn smoke_provider_checks_requested_count_duplicate_and_full_identity() {
    let b = fixture();
    let identity = data::field(data::field(&b, "committed"), "identity");
    let i = data::identity_spec(identity);
    let intent = data::field(&b, "intent");
    let mut spec = WriteCallRequestSpec {
        tenant_id: i.tenant_id,
        execution_id: data::get(data::field(&b, "request"), "execution_id").into(),
        business_operation_id: i.business_operation_id,
        invocation_id: i.invocation_id,
        node_id: i.node_id,
        tool_id: i.tool_id,
        tool_ref: data::get(intent, "tool_ref").into(),
        contract_hash: data::get(data::field(&b, "precondition"), "contract_hash").into(),
        arguments: data::arguments(data::field(intent, "canonical_arguments")),
        idempotency_key: i.idempotency_key,
        payload_hash: i.payload_hash,
        approval_id: data::get(intent, "approval_id").into(),
        approval_request_id: i.approval_request_id,
        write_intent_hash: i.write_intent_hash,
        business_preconditions: data::precondition(data::field(&b, "precondition")).unwrap(),
        trace_refs: vec![],
    };
    runtime().block_on(async {
        let ports = Ports::new(b.clone());
        let request = WriteCallRequest::new(&spec, data::snapshot(data::limits())).unwrap();
        assert_eq!(
            ports
                .execute(&request, WriteCancellationSignal::default())
                .await
                .unwrap_err(),
            WriteProviderError::Timeout
        );
        {
            let mut s = ports.state.lock().unwrap();
            s.observation.requested = 1;
            s.observation.writes = 0;
        }
        assert!(matches!(
            ports
                .execute(&request, WriteCancellationSignal::default())
                .await
                .unwrap(),
            WriteExecutionOutcome::Committed(_)
        ));
        assert_eq!(
            ports
                .execute(&request, WriteCancellationSignal::default())
                .await
                .unwrap_err(),
            WriteProviderError::Timeout
        );
        spec.invocation_id = "different-invocation".into();
        let request = WriteCallRequest::new(&spec, data::snapshot(data::limits())).unwrap();
        ports.state.lock().unwrap().observation.writes = 0;
        assert_eq!(
            ports
                .execute(&request, WriteCancellationSignal::default())
                .await
                .unwrap_err(),
            WriteProviderError::Timeout
        );
    });
}
