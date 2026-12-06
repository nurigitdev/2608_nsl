#![allow(dead_code)]
use nsl_core::*;
use nsl_integration::*;
use nsl_runtime::*;
use std::collections::BTreeMap;
pub fn limits() -> IntegrationLimits {
    IntegrationLimits {
        json: JsonLimits {
            max_bytes: 8 * 1024 * 1024,
            max_depth: 128,
            max_nodes: 100_000,
        },
        max_decimal_bytes: 8 * 1024 * 1024,
    }
}
pub fn at<'a>(v: &'a ValueData, k: &str) -> &'a ValueData {
    let ValueData::Object(o) = v else {
        panic!("object")
    };
    &o[k]
}
pub fn txt(v: &ValueData) -> &str {
    let ValueData::String(s) = v else {
        panic!("text")
    };
    s
}
pub fn get(v: &ValueData, k: &str) -> String {
    txt(at(v, k)).into()
}
pub fn arr(v: &ValueData) -> &[ValueData] {
    let ValueData::Array(a) = v else {
        panic!("array")
    };
    a
}
pub fn num(v: &ValueData) -> Integer {
    let ValueData::Number(n) = v else {
        panic!("number")
    };
    n.clone()
}
pub fn usize_n(v: &ValueData) -> usize {
    num(v).as_str().parse().unwrap()
}
pub fn yes(v: &ValueData) -> bool {
    let ValueData::Bool(b) = v else {
        panic!("bool")
    };
    *b
}
pub fn opt(v: &ValueData, k: &str) -> Option<String> {
    if *at(v, k) == ValueData::Null {
        None
    } else {
        Some(get(v, k))
    }
}
pub fn json(b: &[u8]) -> ValueData {
    parse_json_with_limits(b, limits().json).unwrap()
}
pub fn object<const N: usize>(pairs: [(&str, ValueData); N]) -> ValueData {
    ValueData::Object(pairs.into_iter().map(|(k, v)| (k.into(), v)).collect())
}
pub fn hex(s: &str) -> Vec<u8> {
    s.as_bytes()
        .chunks(2)
        .map(|b| u8::from_str_radix(std::str::from_utf8(b).unwrap(), 16).unwrap())
        .collect()
}
pub fn value(v: &ValueData) -> Value {
    match v {
        ValueData::Null => Value::Null,
        ValueData::Bool(b) => Value::Bool(*b),
        ValueData::Number(n) => Value::Int(n.clone()),
        ValueData::String(s) => Value::String(s.clone()),
        ValueData::Array(a) => Value::List(a.iter().map(value).collect()),
        ValueData::Object(o) => match o.get("$type") {
            Some(ValueData::String(s)) if s == "Decimal" => {
                Value::Decimal(get(v, "value").parse().unwrap())
            }
            Some(ValueData::String(s)) if s == "Money" => Value::Money(Money::new(
                get(v, "amount").parse().unwrap(),
                get(v, "currency").parse().unwrap(),
            )),
            Some(ValueData::String(s)) if s == "Date" => Value::Date(get(v, "value")),
            Some(ValueData::String(s)) if s == "DateTime" => Value::DateTime(get(v, "value")),
            _ => Value::Record(o.iter().map(|(k, v)| (k.clone(), value(v))).collect()),
        },
    }
}
pub fn strings(v: &ValueData) -> Vec<String> {
    arr(v).iter().map(|v| txt(v).into()).collect()
}
pub fn result(v: &ValueData) -> ExecutionResult {
    let checks = arr(at(v, "checks"))
        .iter()
        .map(|c| CheckResult {
            check_id: get(c, "check_id"),
            status: get(c, "status").parse().unwrap(),
            severity: get(c, "severity"),
            message: get(c, "message"),
            condition_node_id: get(c, "condition_node_id"),
            presence: get(c, "presence").parse().unwrap(),
            completeness: get(c, "completeness").parse().unwrap(),
            provenance_refs: strings(at(c, "provenance_refs")),
            reason_code: opt(c, "reason_code"),
        })
        .collect();
    let outputs = arr(at(v, "outputs"))
        .iter()
        .map(|r| {
            EmitRecord::new(
                arr(at(r, "fields"))
                    .iter()
                    .map(|f| {
                        (
                            get(f, "name"),
                            ValueEnvelope::new(
                                value(at(f, "value")),
                                TypeRef::from_data(at(f, "type")).unwrap(),
                                get(f, "presence").parse().unwrap(),
                                get(f, "completeness").parse().unwrap(),
                                get(f, "classification").parse().unwrap(),
                                strings(at(f, "provenance_refs")),
                            ),
                        )
                    })
                    .collect(),
            )
            .unwrap()
        })
        .collect();
    let r = at(v, "resources");
    let error = if *at(v, "error") == ValueData::Null {
        None
    } else {
        let e = at(v, "error");
        Some(RuntimeErrorInfo {
            code: get(e, "code"),
            category: get(e, "category"),
            message: get(e, "message"),
            node_id: opt(e, "node_id"),
            detail_code: opt(e, "detail_code"),
        })
    };
    let mut result = ExecutionResult {
        execution_id: get(v, "execution_id"),
        skill_id: get(v, "skill_id"),
        skill_version: get(v, "skill_version"),
        semantic_hash: get(v, "semantic_hash"),
        status: get(v, "status").parse().unwrap(),
        completeness: get(v, "completeness").parse().unwrap(),
        checks,
        outputs,
        resources: ResourceUsage {
            tool_calls: num(at(r, "tool_calls")),
            loop_iterations: num(at(r, "loop_iterations")),
            emitted_rows: num(at(r, "emitted_rows")),
            max_collection_size_seen: num(at(r, "max_collection_size_seen")),
        },
        error,
        validation: None,
        pre_write_eligibility: None,
        approval: None,
        write: None,
        verification: None,
        suspension: None,
    };
    if get(v, "schema_version") == "1.1" {
        if *at(v, "validation") != ValueData::Null {
            let s = at(v, "validation");
            result.validation = Some(
                ValidationSummary::new(ValidationSummarySpec {
                    status: match get(s, "status").as_str() {
                        "NO_CHECK" => ValidationSummaryStatus::NoCheck,
                        "ALL_PASS" => ValidationSummaryStatus::AllPass,
                        _ => panic!(),
                    },
                    total_count: num(at(s, "total_count")),
                    pass_count: num(at(s, "pass_count")),
                    fail_count: num(at(s, "fail_count")),
                    unknown_count: num(at(s, "unknown_count")),
                    failed_check_ids: strings(at(s, "failed_check_ids")),
                    unknown_check_ids: strings(at(s, "unknown_check_ids")),
                })
                .unwrap(),
            );
        }
        result.pre_write_eligibility = opt(v, "pre_write_eligibility").map(|s| s.parse().unwrap());
        if *at(v, "approval") != ValueData::Null {
            let a = at(v, "approval");
            result.approval = Some(
                ApprovalSummary::new(
                    get(a, "status").parse().unwrap(),
                    get(a, "approval_id"),
                    opt(a, "approval_request_id"),
                )
                .unwrap(),
            );
        }
        if *at(v, "write") != ValueData::Null {
            let w = at(v, "write");
            result.write = Some(
                WriteSummary::new(WriteSummarySpec {
                    commit_state: get(w, "commit_state").parse().unwrap(),
                    tool_id: get(w, "tool_id"),
                    node_id: get(w, "node_id"),
                    idempotency_key: get(w, "idempotency_key"),
                    payload_hash: get(w, "payload_hash"),
                    provider_transaction_id: opt(w, "provider_transaction_id"),
                    business_reference: opt(w, "business_reference"),
                })
                .unwrap(),
            );
        }
        if *at(v, "verification") != ValueData::Null {
            let s = at(v, "verification");
            result.verification = Some(
                VerificationSummary::new(
                    get(s, "status").parse().unwrap(),
                    opt(s, "reason_code"),
                    opt(s, "evidence_ref"),
                )
                .unwrap(),
            );
        }
        if *at(v, "suspension") != ValueData::Null {
            let s = at(v, "suspension");
            result.suspension = Some(
                SuspensionInfo::new(
                    get(s, "reason"),
                    num(at(s, "checkpoint_version")),
                    get(s, "approval_id"),
                    get(s, "approval_request_id"),
                )
                .unwrap(),
            );
        }
    }
    result
}
pub fn rows() -> Vec<ValueData> {
    include_str!("../fixtures/wire-oracle.jsonl")
        .lines()
        .map(|s| json(s.as_bytes()))
        .collect()
}
pub fn base_job() -> ValueData {
    rows()
        .into_iter()
        .find(|v| get(v, "kind") == "job" && get(v, "name") == "normal")
        .map(|v| at(&v, "input").clone())
        .unwrap()
}
pub fn base_result() -> ExecutionResult {
    rows()
        .into_iter()
        .find(|v| get(v, "kind") == "result" && get(v, "name") == "status-COMPLETED")
        .map(|v| result(at(&v, "result")))
        .unwrap()
}
pub fn recipe(v: &ValueData) -> ValueData {
    let t = get(v, "type");
    let n = if t == "document" {
        usize_n(at(v, "target"))
    } else {
        usize_n(at(v, "n"))
    };
    match t.as_str() {
        "depth" => {
            if n == 0 {
                return object([]);
            }
            let mut v = ValueData::Number(1.into());
            for _ in 0..n - 1 {
                v = ValueData::Array(vec![v]);
            }
            object([("value", v)])
        }
        "nodes" => {
            if n == 0 {
                object([])
            } else if n == 1 {
                object([("v", ValueData::Null)])
            } else {
                object([("v", ValueData::Array(vec![ValueData::Null; n - 2]))])
            }
        }
        "string" | "utf8" => object([(
            "value",
            ValueData::String(if t == "string" {
                "x".repeat(n)
            } else {
                "😀".repeat(n / 4) + &"x".repeat(n % 4)
            }),
        )]),
        "document" => {
            let mut j = base_job();
            let mut inputs = BTreeMap::new();
            for i in 0..7 {
                inputs.insert(format!("v{i}"), ValueData::String("x".repeat(1_048_576)));
            }
            inputs.insert(
                "tail".into(),
                ValueData::String("x".repeat(n - usize_n(at(v, "header")) - 7 * 1_048_576)),
            );
            let prov =
                ValueData::Object(inputs.keys().map(|k| (k.clone(), "USER".into())).collect());
            let ValueData::Object(ref mut o) = j else {
                unreachable!()
            };
            o.insert("inputs".into(), ValueData::Object(inputs));
            o.insert("input_provenance".into(), prov);
            j
        }
        _ => panic!("recipe"),
    }
}
