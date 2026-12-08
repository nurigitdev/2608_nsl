//! Projections of the embedded, allowlisted synthetic evidence only.
//! External asset equality is checked before using these functions. No generic
//! untrusted fixture parser or live provider is provided by this feature.
use nsl_contract::*;
use nsl_core::*;
use nsl_runtime as rt;
use nsl_write::*;
use std::collections::BTreeMap;
pub fn limits() -> WriteLimits {
    WriteLimits {
        canonical: JsonLimits {
            max_bytes: 1_000_000,
            max_depth: 128,
            max_nodes: 100_000,
        },
        max_decimal_bytes: 100_000,
    }
}
pub fn snapshot(canonical: WriteLimits) -> WriteSnapshotLimits {
    WriteSnapshotLimits {
        canonical,
        metadata: SnapshotMetadataLimits {
            max_depth: 128,
            max_nodes: 100_000,
            max_text_bytes: 1_000_000,
        },
    }
}
pub fn field<'a>(v: &'a ValueData, k: &str) -> &'a ValueData {
    let ValueData::Object(o) = v else { panic!() };
    &o[k]
}
pub fn text(v: &ValueData) -> &str {
    let ValueData::String(s) = v else { panic!() };
    s
}
pub fn get<'a>(v: &'a ValueData, k: &str) -> &'a str {
    text(field(v, k))
}
pub fn arr(v: &ValueData) -> &[ValueData] {
    let ValueData::Array(v) = v else { panic!() };
    v
}
pub fn arguments(d: &ValueData) -> BTreeMap<String, ValueEnvelope> {
    let ValueData::Object(o) = d else { panic!() };
    o.iter()
        .map(|(k, v)| {
            let ValueData::Object(e) = v else { panic!() };
            let ty = e.get("type").or_else(|| e.get("type_info")).unwrap();
            (
                k.clone(),
                ValueEnvelope::new(
                    value(field(v, "value")),
                    TypeRef::from_data(ty).unwrap(),
                    get(v, "presence").parse().unwrap(),
                    get(v, "completeness").parse().unwrap(),
                    get(v, "classification").parse().unwrap(),
                    arr(field(v, "provenance_refs"))
                        .iter()
                        .map(|v| text(v).into())
                        .collect(),
                ),
            )
        })
        .collect()
}
pub fn value(d: &ValueData) -> Value {
    let data = ValueData::Object(BTreeMap::from([("value".into(), d.clone())]));
    nsl_integration::StructuredInputs::from_data(&data, crate::runner_limits())
        .expect("embedded fixture value")
        .to_runtime()
        .remove("value")
        .expect("wrapper")
}
pub fn instant(d: &ValueData, k: &str) -> UtcInstant {
    get(d, k).parse().unwrap()
}
pub fn optional(d: &ValueData, k: &str) -> Option<String> {
    if field(d, k) == &ValueData::Null {
        None
    } else {
        Some(get(d, k).into())
    }
}
pub fn policy(d: &ValueData) -> Result<PolicyDecision, WriteGuardError> {
    PolicyDecision::new(PolicyDecisionSpec {
        decision_id: get(d, "decision_id").into(),
        policy_id: get(d, "policy_id").into(),
        policy_version: get(d, "policy_version").into(),
        effect: get(d, "effect").parse().unwrap(),
        tenant_id: get(d, "tenant_id").into(),
        subject_id: get(d, "subject_id").into(),
        action: get(d, "action").into(),
        tool_id: get(d, "tool_id").into(),
        risk_level: get(d, "risk_level").parse().unwrap(),
        business_operation_id: get(d, "business_operation_id").into(),
        write_node_id: get(d, "write_node_id").into(),
        write_intent_hash: get(d, "write_intent_hash").into(),
        evidence_ref: get(d, "evidence_ref").into(),
        evaluated_at: instant(d, "evaluated_at"),
        expires_at: instant(d, "expires_at"),
    })
}
pub fn precondition(d: &ValueData) -> Result<BusinessPreconditionEvidence, WriteGuardError> {
    BusinessPreconditionEvidence::new(BusinessPreconditionEvidenceSpec {
        evidence_id: get(d, "evidence_id").into(),
        tenant_id: get(d, "tenant_id").into(),
        business_operation_id: get(d, "business_operation_id").into(),
        write_node_id: get(d, "write_node_id").into(),
        tool_id: get(d, "tool_id").into(),
        contract_hash: get(d, "contract_hash").into(),
        payload_hash: get(d, "payload_hash").into(),
        write_intent_hash: get(d, "write_intent_hash").into(),
        mechanism: get(d, "mechanism").parse().unwrap(),
        evidence_ref: get(d, "evidence_ref").into(),
        observed_at: instant(d, "observed_at"),
        expires_at: instant(d, "expires_at"),
        provider_atomic_enforcement: yes(d, "provider_atomic_enforcement"),
    })
}
pub fn write_contract(d: &ValueData) -> ToolContract {
    let w = field(d, "write_semantics");
    let idem = field(w, "idempotency");
    let v = field(w, "verification");
    ToolContract::new(ToolContractSpec {
        tool_id: get(d, "tool_id").into(),
        version: get(d, "version").into(),
        capability: get(d, "capability").into(),
        input_types: arr(field(d, "inputs"))
            .iter()
            .map(|i| {
                (
                    get(i, "name").into(),
                    TypeRef::from_data(field(i, "type")).unwrap(),
                )
            })
            .collect(),
        output_type: TypeRef::from_data(field(d, "output")).unwrap(),
        required_scope: get(d, "required_scope").into(),
        output_classification: get(d, "output_classification").parse().unwrap(),
        options: ToolContractOptions {
            timeout_ms: match field(d, "timeout_ms") {
                ValueData::Number(n) => n.as_str().parse().unwrap(),
                _ => panic!(),
            },
            risk: get(d, "risk").into(),
            empty_is_valid: yes(d, "empty_is_valid"),
            operation_kind: Some(get(d, "operation_kind").into()),
            risk_level: Some(get(d, "risk_level").into()),
            write_semantics: Some(
                WriteSemantics::new(WriteSemanticsSpec {
                    side_effect: true,
                    atomicity: get(w, "atomicity").into(),
                    idempotency: Some(
                        IdempotencySemantics::new(
                            true,
                            get(idem, "scope"),
                            get(idem, "retention"),
                            get(idem, "duplicate_behavior"),
                            get(idem, "payload_conflict_behavior"),
                        )
                        .unwrap(),
                    ),
                    commit: Some(CommitSemantics::new(CommitConfirmation::Explicit)),
                    approval_required: true,
                    preconditions_supported: true,
                    verification: if v == &ValueData::Null {
                        None
                    } else {
                        Some(
                            PostWriteVerification::new(
                                Some(get(v, "tool_id").into()),
                                Some(TypeRef::from_data(field(v, "reference_schema")).unwrap()),
                                Some(get(v, "consistency_hint").into()),
                            )
                            .unwrap(),
                        )
                    },
                })
                .unwrap(),
            ),
        },
    })
    .unwrap()
}
pub fn bindings(d: &ValueData) -> rt::ApprovalBindingsSpec {
    rt::ApprovalBindingsSpec {
        tenant_id: get(d, "tenant_id").into(),
        execution_id: get(d, "execution_id").into(),
        business_operation_id: get(d, "business_operation_id").into(),
        approval_id: get(d, "approval_id").into(),
        approval_request_id: get(d, "approval_request_id").into(),
        skill_semantic_hash: get(d, "skill_semantic_hash").into(),
        payload_hash: get(d, "payload_hash").into(),
        write_intent_hash: get(d, "write_intent_hash").into(),
    }
}
pub fn evidence(d: &ValueData) -> rt::ApprovalEvidence {
    rt::ApprovalEvidence::new(rt::ApprovalEvidenceSpec {
        bindings: bindings(d),
        decision: get(d, "decision").parse().unwrap(),
        approver_id: get(d, "approver_id").into(),
        decided_at: instant(d, "decided_at"),
        expires_at: Some(instant(d, "expires_at")),
        evidence_integrity: get(d, "evidence_integrity").into(),
    })
    .unwrap()
}
pub fn catalog(b: &ValueData) -> ToolContractCatalog {
    ToolContractCatalog::new(
        arr(field(b, "contracts"))
            .iter()
            .map(|d| {
                if get(d, "capability") == "WRITE" {
                    return write_contract(d);
                }
                ToolContract::new(ToolContractSpec {
                    tool_id: get(d, "tool_id").into(),
                    version: get(d, "version").into(),
                    capability: "READ".into(),
                    input_types: arr(field(d, "inputs"))
                        .iter()
                        .map(|d| {
                            (
                                get(d, "name").into(),
                                TypeRef::from_data(field(d, "type")).unwrap(),
                            )
                        })
                        .collect(),
                    output_type: TypeRef::from_data(field(d, "output")).unwrap(),
                    required_scope: get(d, "required_scope").into(),
                    output_classification: get(d, "output_classification").parse().unwrap(),
                    options: ToolContractOptions {
                        timeout_ms: number(field(d, "timeout_ms")).parse().unwrap(),
                        risk: get(d, "risk").into(),
                        risk_level: Some(get(d, "risk_level").into()),
                        empty_is_valid: yes(d, "empty_is_valid"),
                        ..Default::default()
                    },
                })
                .unwrap()
            })
            .collect::<Vec<_>>(),
    )
    .unwrap()
}
pub fn approval(b: &ValueData) -> rt::ApprovalRequest {
    let d = field(b, "approval");
    rt::ApprovalRequest::new(rt::ApprovalRequestSpec {
        bindings: bindings(d),
        skill_id: get(d, "skill_id").into(),
        skill_version: get(d, "skill_version").into(),
        write_node_id: get(d, "write_node_id").into(),
        tool_id: get(d, "tool_id").into(),
        risk_level: get(d, "risk_level").parse().unwrap(),
        message: get(d, "message").into(),
        expires_at: Some(instant(d, "expires_at")),
        display_safe_summary: rt::SafeApprovalSummary::new(
            &rt::ApprovalSummaryInput::Object(BTreeMap::from([(
                "document_type".into(),
                rt::ApprovalSummaryInput::Text("voucher-draft".into()),
            )])),
            rt::ApprovalSummaryLimits {
                max_depth: 128,
                max_nodes: 100_000,
                max_text_bytes: 100_000,
            },
        )
        .unwrap(),
        protected_payload_ref: optional(d, "protected_payload_ref"),
        data_classification: get(d, "data_classification").parse().unwrap(),
    })
    .unwrap()
}
pub fn provider_evidence(b: &ValueData) -> ProviderIdempotencyEvidence {
    let d = field(b, "provider_evidence");
    ProviderIdempotencyEvidence::new(ProviderIdempotencyEvidenceSpec {
        tool_id: get(d, "tool_id").into(),
        contract_hash: get(d, "contract_hash").into(),
        retention_policy: get(d, "retention_policy").into(),
        provider_guarantee_ref: get(d, "provider_guarantee_ref").into(),
        verified_at: instant(d, "verified_at"),
        guaranteed_until: instant(d, "guaranteed_until"),
        durable_duplicate_guarantee: true,
    })
    .unwrap()
}
pub fn number(v: &ValueData) -> &str {
    let ValueData::Number(n) = v else {
        panic!("embedded integer")
    };
    n.as_str()
}
pub fn yes(d: &ValueData, k: &str) -> bool {
    field(d, k) == &ValueData::Bool(true)
}
pub fn identity_spec(d: &ValueData) -> WriteOutcomeIdentitySpec {
    WriteOutcomeIdentitySpec {
        tenant_id: get(d, "tenant_id").into(),
        business_operation_id: get(d, "business_operation_id").into(),
        invocation_id: get(d, "invocation_id").into(),
        node_id: get(d, "node_id").into(),
        tool_id: get(d, "tool_id").into(),
        idempotency_key: get(d, "idempotency_key").into(),
        payload_hash: get(d, "payload_hash").into(),
        approval_request_id: get(d, "approval_request_id").into(),
        write_intent_hash: get(d, "write_intent_hash").into(),
    }
}
pub fn refs(d: &ValueData) -> Vec<String> {
    arr(field(d, "evidence_refs"))
        .iter()
        .map(|v| text(v).into())
        .collect()
}
pub fn result(d: &ValueData) -> Result<WriteResultEnvelope, WriteExecutionError> {
    let mut values = arguments(&ValueData::Object(BTreeMap::from([(
        "value".into(),
        field(d, "value").clone(),
    )])));
    WriteResultEnvelope::new(WriteResultEnvelopeSpec {
        identity: WriteOutcomeIdentity::new(identity_spec(field(d, "identity")))?,
        value: values.remove("value").unwrap(),
        business_reference: get(d, "business_reference").into(),
        provider_transaction_id: optional(d, "provider_transaction_id"),
        committed_at: instant(d, "committed_at"),
        evidence_refs: refs(d),
    })
}
