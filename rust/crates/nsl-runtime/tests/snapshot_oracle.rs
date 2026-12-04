use nsl_audit::*;
use nsl_core::{
    DataClassification, Integer, JsonLimits, Money, Value, ValueData, parse_json_with_limits,
};
use nsl_runtime::{ExecutionPrincipal, PrincipalVerification};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::{
        Arc, Mutex,
        atomic::{AtomicUsize, Ordering},
    },
};
fn limits() -> JsonLimits {
    JsonLimits {
        max_bytes: 1_000_000,
        max_depth: 64,
        max_nodes: 20_000,
    }
}
fn json(b: &[u8]) -> ValueData {
    parse_json_with_limits(b, limits()).unwrap()
}
fn at<'a>(v: &'a ValueData, k: &str) -> &'a ValueData {
    let ValueData::Object(o) = v else {
        panic!("object")
    };
    &o[k]
}
fn obj(v: &ValueData) -> &BTreeMap<String, ValueData> {
    let ValueData::Object(o) = v else {
        panic!("object")
    };
    o
}
fn text(v: &ValueData) -> &str {
    let ValueData::String(s) = v else {
        panic!("string")
    };
    s
}
fn array(v: &ValueData) -> &[ValueData] {
    let ValueData::Array(a) = v else {
        panic!("array")
    };
    a
}
fn unhex(s: &str) -> Vec<u8> {
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap())
        .collect()
}
fn txt(s: impl Into<String>) -> ValueData {
    ValueData::String(s.into())
}
fn arr(xs: impl IntoIterator<Item = ValueData>) -> ValueData {
    ValueData::Array(xs.into_iter().collect())
}
fn int(v: &ValueData) -> Integer {
    let ValueData::Number(n) = v else {
        panic!("integer")
    };
    n.clone()
}
fn value(v: &ValueData) -> Value {
    if let ValueData::Object(o) = v
        && let Some(t) = o.get("$nsl")
    {
        let raw = text(&o["value"]);
        return match text(t) {
            "Int" => Value::Int(raw.parse().unwrap()),
            "Decimal" => Value::Decimal(raw.parse().unwrap()),
            "Money" => Value::Money(Money::new(
                raw.parse().unwrap(),
                text(&o["currency"]).parse().unwrap(),
            )),
            _ => panic!("tag"),
        };
    }
    match v {
        ValueData::Null => Value::Null,
        ValueData::Bool(b) => Value::Bool(*b),
        ValueData::Number(n) => Value::Int(n.clone()),
        ValueData::String(s) => Value::String(s.clone()),
        ValueData::Array(a) => Value::List(a.iter().map(value).collect()),
        ValueData::Object(o) => {
            Value::Record(o.iter().map(|(k, v)| (k.clone(), value(v))).collect())
        }
    }
}
fn principal() -> ExecutionPrincipal {
    ExecutionPrincipal {
        tenant_id: "tenant-a".into(),
        subject_id: "subject-a".into(),
        actor_type: "USER".into(),
        roles: BTreeSet::from(["member".into()]),
        scopes: BTreeSet::from(["nsl:replay:read".into(), "nsl:snapshot:delete".into()]),
        auth_context_ref: "auth-a".into(),
        verification: PrincipalVerification::Verified,
        on_behalf_of: None,
    }
}
fn principal_from(v: Option<&ValueData>) -> ExecutionPrincipal {
    let mut p = principal();
    if let Some(v) = v {
        for (k, v) in obj(v) {
            match k.as_str() {
                "tenant_id" => p.tenant_id = text(v).into(),
                "subject_id" => p.subject_id = text(v).into(),
                "actor_type" => p.actor_type = text(v).into(),
                "auth_context_ref" => p.auth_context_ref = text(v).into(),
                "roles" => p.roles = array(v).iter().map(|v| text(v).into()).collect(),
                "scopes" => p.scopes = array(v).iter().map(|v| text(v).into()).collect(),
                "verification" => {
                    p.verification = if text(v) == "VERIFIED" {
                        PrincipalVerification::Verified
                    } else {
                        PrincipalVerification::Unverified
                    }
                }
                "on_behalf_of" => {
                    p.on_behalf_of = if *v == ValueData::Null {
                        None
                    } else {
                        Some(text(v).into())
                    }
                }
                _ => panic!("principal field"),
            }
        }
    }
    p
}
struct Clock {
    value: Mutex<SnapshotResult<SnapshotTime>>,
    calls: AtomicUsize,
}
impl Clock {
    fn new(iso: &str) -> Self {
        Self {
            value: Mutex::new(iso.parse()),
            calls: AtomicUsize::new(0),
        }
    }
    fn set(&self, iso: &str) {
        *self.value.lock().unwrap() = iso.parse();
    }
}
impl SnapshotClock for Clock {
    fn now(&self) -> SnapshotResult<SnapshotTime> {
        self.calls.fetch_add(1, Ordering::SeqCst);
        self.value.lock().unwrap().clone()
    }
}
fn error(e: SnapshotError) -> ValueData {
    assert_eq!(e.code(), None);
    let class = match e.kind {
        SnapshotErrorKind::Principal => "AuthorizationError",
        SnapshotErrorKind::Scope | SnapshotErrorKind::CrossTenant => "PermissionError",
        SnapshotErrorKind::NotFound | SnapshotErrorKind::Expired => "KeyError",
        SnapshotErrorKind::ExpiryOverflow => "OverflowError",
        _ => "ValueError",
    };
    arr([txt("error"), txt(format!("{:?}", e.kind)), txt(class)])
}
fn replay(cfg: &ValueData) -> Vec<ValueData> {
    let initial = obj(cfg)
        .get("clock")
        .map(|v| text(at(v, "iso")))
        .unwrap_or("2026-12-02T03:04:05.000006+00:00");
    let clock = Arc::new(Clock::new(initial));
    let store = DevelopmentInMemorySnapshotStore::new(clock.clone(), limits());
    let mut refs = BTreeMap::<String, SnapshotRef>::new();
    let mut out = vec![];
    for op in array(at(cfg, "ops")) {
        let o = obj(op);
        let kind = text(&o["op"]);
        if kind == "clock" {
            clock.set(text(&o["iso"]));
            continue;
        }
        let result: SnapshotResult<ValueData> = match kind {
            "put" => {
                let v = SnapshotValue::Nsl(value(&o["value"]));
                let h = o.get("hash_material").map(|v| SnapshotValue::Nsl(value(v)));
                store
                    .put(
                        text(&o["tenant"]),
                        &v,
                        text(&o["classification"]).parse().unwrap(),
                        &int(&o["days"]),
                        h.as_ref(),
                    )
                    .map(|r| {
                        let data = r.to_data();
                        refs.insert(text(&o["slot"]).into(), r);
                        arr([txt("ok"), data])
                    })
            }
            "purge" => store
                .purge_expired()
                .map(|n| arr([txt("ok"), ValueData::Number((n as i64).into())])),
            _ => {
                let mut r = refs[text(&o["slot"])].clone();
                if let Some(change) = o.get("reference") {
                    for (k, v) in obj(change) {
                        match k.as_str() {
                            "snapshot_id" => r.snapshot_id = text(v).into(),
                            "tenant_id" => r.tenant_id = text(v).into(),
                            "classification" => r.classification = text(v).parse().unwrap(),
                            "value_hash" => r.value_hash = text(v).into(),
                            "expires_at" => {
                                r.expires_at = if *v == ValueData::Null {
                                    None
                                } else {
                                    Some(text(v).into())
                                }
                            }
                            _ => panic!("reference"),
                        }
                    }
                }
                let p = principal_from(o.get("principal"));
                if kind == "get" {
                    store
                        .get(&r, &p)
                        .map(|v| arr([txt("ok"), v.to_data(limits()).unwrap()]))
                } else {
                    store.delete(&r, &p).map(|_| arr([txt("ok")]))
                }
            }
        };
        out.push(result.unwrap_or_else(error));
    }
    out
}
#[test]
fn snapshot_lifecycle_offsets_hashes_scope_tenant_and_approved_failures_match_oracle() {
    let (mut ordinary, mut different) = (0, 0);
    for line in include_str!("../../nsl-audit/tests/fixtures/snapshot-oracle.tsv")
        .lines()
        .skip(1)
    {
        let (name, data) = line.split_once('\t').unwrap();
        let row = json(&unhex(data));
        let observed = replay(at(&row, "input"));
        let expected = array(at(&row, "oracle"));
        if *at(&row, "approved_difference") == ValueData::Null {
            assert_eq!(observed, expected, "{name}");
            ordinary += 1;
            continue;
        }
        let label = text(at(&row, "approved_difference"));
        assert!(matches!(
            label,
            "snapshot-clock-awareness" | "snapshot-put-atomicity"
        ));
        let allowed = [
            "approved-naive",
            "approved-offsetless-tzinfo",
            "approved-expiry-overflow",
            "approved-days-overflow",
            "approved-hash-integer-4301",
            "approved-hash-material-integer-4301",
            "approved-existing-days-overflow",
            "approved-existing-hash-integer-4301",
            "approved-existing-hash-material-integer-4301",
        ];
        assert!(allowed.contains(&name), "unreviewed difference: {name}");
        let failed = usize::from(name.starts_with("approved-existing-"));
        let mut adjusted = expected.to_vec();
        if label == "snapshot-clock-awareness" {
            assert_eq!(text(&array(&expected[failed])[0]), "ok");
            adjusted[failed] = error(SnapshotError::new(SnapshotErrorKind::Clock, "$.clock.now"));
        } else {
            assert_eq!(text(&array(&expected[failed])[0]), "error");
        }
        for result in adjusted.iter_mut().skip(failed + 1) {
            if let ValueData::Array(a) = result
                && a.first() == Some(&txt("ok"))
                && let Some(ValueData::Object(o)) = a.get_mut(1)
                && let Some(ValueData::String(id)) = o.get_mut("snapshot_id")
            {
                let number = id
                    .strip_prefix("snapshot-")
                    .unwrap()
                    .parse::<usize>()
                    .unwrap();
                *id = format!("snapshot-{:06}", number - 1);
            }
        }
        assert_eq!(observed, adjusted, "{name}");
        assert_ne!(
            observed, expected,
            "approved difference disappeared: {name}"
        );
        different += 1;
    }
    assert_eq!((ordinary, different), (147, 9));
    println!(
        "R11-S02: {ordinary} ordinary Oracle matches + {different} approved clock/atomicity differences"
    );
}

#[test]
fn current_runtime_principal_is_validated_on_each_access_before_lookup_or_clock() {
    let clock = Arc::new(Clock::new("2026-12-02T00:00:00Z"));
    let store = DevelopmentInMemorySnapshotStore::new(clock.clone(), limits());
    let value = SnapshotValue::Encoded(json(br#"{"value":7}"#));
    let r = store
        .put(
            "tenant-a",
            &value,
            DataClassification::Restricted,
            &1.into(),
            None,
        )
        .unwrap();
    let mut bad = principal();
    bad.verification = PrincipalVerification::Unverified;
    let mut missing = r.clone();
    missing.snapshot_id = "missing".into();
    for reference in [&r, &missing] {
        for op in [SnapshotOperation::Read, SnapshotOperation::Delete] {
            let e = if op == SnapshotOperation::Read {
                store.get(reference, &bad).map(|_| ())
            } else {
                store.delete(reference, &bad)
            }
            .unwrap_err();
            assert_eq!(e.kind, SnapshotErrorKind::Principal);
        }
    }
    assert_eq!(clock.calls.load(Ordering::SeqCst), 1);
    let mut current = principal();
    assert_eq!(store.get(&r, &current).unwrap(), value);
    current.scopes.clear();
    assert_eq!(
        store.get(&r, &current).unwrap_err().kind,
        SnapshotErrorKind::Scope
    );
    assert_eq!(clock.calls.load(Ordering::SeqCst), 2);
    assert_eq!(store.get(&r, &principal()).unwrap(), value);
    let mut other = principal();
    other.tenant_id = "tenant-b".into();
    let mut forged = r.clone();
    forged.tenant_id = "tenant-b".into();
    assert_eq!(
        store.get(&forged, &other).unwrap_err().kind,
        SnapshotErrorKind::CrossTenant
    );
}
