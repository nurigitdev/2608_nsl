use crate::{guard_support as g, support::*};
use nsl_core::*;
use nsl_ir::RequiredToolKind;
use nsl_write::*;
use std::sync::atomic::{AtomicUsize, Ordering};

struct Policy {
    calls: AtomicUsize,
    decision: PolicyDecision,
}
impl RuntimePolicyPort for Policy {
    fn authorize_write(
        &self,
        _: &WritePolicyRequest,
    ) -> Result<PolicyDecision, RuntimePolicyError> {
        self.calls.fetch_add(1, Ordering::SeqCst);
        Ok(self.decision.clone())
    }
}
fn set(d: &mut ValueData, key: &str, v: ValueData) {
    let ValueData::Object(d) = d else {
        panic!("object")
    };
    d.insert(key.into(), v);
}
#[test]
fn every_current_contract_and_declaration_binding_is_admitted_before_policy() {
    let baseline = g::baseline();
    let good = g::Setup::new(baseline.clone());
    let original_hash = good.ce.metadata().contract_hash.clone();
    let bad_hash = format!(
        "{}{}",
        &original_hash[..original_hash.len() - 64],
        "f".repeat(64)
    );
    assert_eq!(
        WriteGuard::default()
            .evaluate(good.request(), good.now)
            .unwrap()
            .eligibility(),
        PreWriteEligibility::Allowed
    );
    for mutation in [
        "tenant",
        "business-none",
        "business-other",
        "evidence-tool",
        "evidence-capability",
        "evidence-precondition",
        "current-tool",
        "current-capability",
        "current-risk",
        "evidence-hash",
        "empty-scope",
        "scope",
        "skill-hash",
        "missing-declaration",
        "duplicate-declaration",
        "decl-tool",
        "decl-version",
        "decl-hash",
        "decl-capability",
        "decl-risk",
        "decl-scope",
    ] {
        let mut data = baseline.clone();
        for (name, field_name, value) in [
            ("current-tool", "tool_id", "DIFFERENT.WRITE"),
            ("current-capability", "capability", "READ"),
            ("current-risk", "risk_level", "R4"),
            ("empty-scope", "required_scope", ""),
            ("scope", "required_scope", "other-scope"),
        ] {
            if mutation == name {
                let ValueData::Object(root) = &mut data else {
                    panic!()
                };
                set(
                    root.get_mut("current_contract").unwrap(),
                    field_name,
                    txt(value),
                );
            }
        }
        let mut s = g::Setup::new(data);
        let mut ce = s.ce.metadata().clone();
        if matches!(mutation, "empty-scope" | "scope") {
            ce.contract_hash = s.c.contract_hash().unwrap().to_string();
        }
        match mutation {
            "tenant" => s.principal.tenant = "other-tenant".into(),
            "business-none" => s.business = None,
            "business-other" => s.business = Some("other-operation".into()),
            "evidence-tool" => ce.tool_id = "OTHER.WRITE".into(),
            "evidence-capability" => ce.capability = ToolCapability::Read,
            "evidence-precondition" => ce.preconditions_supported = false,
            "evidence-hash" => ce.contract_hash = bad_hash.clone(),
            "skill-hash" => s.skill.semantic_hash = bad_hash.parse().unwrap(),
            "missing-declaration" => s.skill.required_tools.clear(),
            "duplicate-declaration" => s
                .skill
                .required_tools
                .push(s.skill.required_tools[0].clone()),
            "decl-tool" => s.skill.required_tools[0].tool_id = "OTHER.WRITE".into(),
            "decl-version" => s.skill.required_tools[0].version = "999".into(),
            "decl-hash" => s.skill.required_tools[0].contract_hash = bad_hash.parse().unwrap(),
            "decl-capability" => s.skill.required_tools[0].kind = RequiredToolKind::ReadV1_0,
            "decl-risk" => {
                s.skill.required_tools[0].kind = RequiredToolKind::V1_1 {
                    capability: ToolCapability::Write,
                    risk_level: RiskLevel::R4,
                }
            }
            "decl-scope" => s.skill.required_tools[0].required_scope = "other-scope".into(),
            _ => {}
        }
        s.ce = WriteContractEvidence::new(ce).unwrap();
        let port = Policy {
            calls: AtomicUsize::new(0),
            decision: s.p.clone().unwrap(),
        };
        let result = WriteGuard::default()
            .authorize(s.request(), &port, s.now)
            .unwrap();
        assert_ne!(
            result.eligibility(),
            PreWriteEligibility::Allowed,
            "{mutation}"
        );
        let reason = match mutation {
            "tenant" => "WRITE_TENANT_BINDING_MISMATCH",
            "business-none" | "business-other" => "WRITE_BUSINESS_OPERATION_MISMATCH",
            "empty-scope" | "scope" => "WRITE_SCOPE_DENIED",
            "skill-hash" => "WRITE_SKILL_BINDING_MISMATCH",
            m if m.starts_with("decl-") || m.ends_with("declaration") => {
                "WRITE_DECLARED_CONTRACT_MISMATCH"
            }
            _ => "WRITE_CONTRACT_INVALID",
        };
        assert_eq!(result.reason_code(), Some(reason), "{mutation}");
        assert_eq!(port.calls.load(Ordering::SeqCst), 0, "{mutation}");
    }
}

#[test]
fn internal_optional_current_contract_fails_canonically_before_policy() {
    let d = g::baseline();
    let mut s = g::Setup::new(d.clone());
    s.c = g::contract(
        field(&d, "current_contract"),
        Some(
            TypeRef::new(TypeKind::Optional(Box::new(
                TypeRef::new(TypeKind::Primitive("Int".into())).unwrap(),
            )))
            .unwrap(),
        ),
    );
    let port = Policy {
        calls: AtomicUsize::new(0),
        decision: s.p.clone().unwrap(),
    };
    let error = WriteGuard::default()
        .authorize(s.request(), &port, s.now)
        .unwrap_err();
    assert_eq!(error.kind, WriteGuardErrorKind::ContractEncoding);
    assert_eq!(error.path, "$.current_contract");
    assert_eq!(port.calls.load(Ordering::SeqCst), 0);
}
