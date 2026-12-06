#![allow(dead_code)]
use nsl_audit::*;
use nsl_contract::*;
use nsl_core::*;
use nsl_replay::*;
use nsl_runtime::*;
use std::{
    collections::BTreeMap,
    sync::{
        Arc,
        atomic::{AtomicUsize, Ordering},
    },
};
pub fn limits() -> ReplayLimits {
    ReplayLimits {
        json: JsonLimits {
            max_bytes: 100_000,
            max_depth: 64,
            max_nodes: 10_000,
        },
        max_decimal_bytes: 100_000,
    }
}
pub fn options() -> RuntimeOptions {
    RuntimeOptions {
        nso_limits: nsl_ir::NsoLimits {
            max_bytes: 100_000,
            max_depth: 64,
            max_nodes: 10_000,
        },
        max_decimal_bytes: 100_000,
        environment: RuntimeEnvironment::Production,
    }
}
pub fn json(s: &[u8]) -> ValueData {
    parse_json_with_limits(s, limits().json).unwrap()
}
pub fn at<'a>(v: &'a ValueData, k: &str) -> &'a ValueData {
    let ValueData::Object(o) = v else {
        panic!("object")
    };
    &o[k]
}
pub fn text(v: &ValueData) -> &str {
    let ValueData::String(s) = v else {
        panic!("string {v:?}")
    };
    s
}
pub fn boolean(v: &ValueData) -> bool {
    let ValueData::Bool(b) = v else {
        panic!("bool")
    };
    *b
}
pub fn txt(s: &str) -> ValueData {
    s.into()
}
pub fn num(n: usize) -> ValueData {
    ValueData::Number(n.to_string().parse().unwrap())
}
pub fn obj(fields: impl IntoIterator<Item = (&'static str, ValueData)>) -> ValueData {
    ValueData::Object(fields.into_iter().map(|(k, v)| (k.into(), v)).collect())
}
pub fn arr(v: impl IntoIterator<Item = ValueData>) -> ValueData {
    ValueData::Array(v.into_iter().collect())
}
pub fn unhex(s: &str) -> Vec<u8> {
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap())
        .collect()
}
pub fn ty(s: &str) -> TypeRef {
    TypeRef::new(TypeKind::Primitive(s.into())).unwrap()
}
pub fn value(v: &ValueData) -> Value {
    if let ValueData::Object(o) = v
        && let Some(ValueData::String(tag)) = o.get("$type")
    {
        return match tag.as_str() {
            "Decimal" => Value::Decimal(text(&o["value"]).parse().unwrap()),
            "Money" => Value::Money(Money::new(
                text(&o["amount"]).parse().unwrap(),
                text(&o["currency"]).parse().unwrap(),
            )),
            "Date" => Value::Date(text(&o["value"]).into()),
            "DateTime" => Value::DateTime(text(&o["value"]).into()),
            _ => panic!("tag"),
        };
    }
    match v {
        ValueData::Null => Value::Null,
        ValueData::Bool(v) => Value::Bool(*v),
        ValueData::Number(v) => Value::Int(v.clone()),
        ValueData::String(v) => Value::String(v.clone()),
        ValueData::Array(v) => Value::List(v.iter().map(value).collect()),
        ValueData::Object(v) => {
            Value::Record(v.iter().map(|(k, v)| (k.clone(), value(v))).collect())
        }
    }
}
pub fn principal() -> ExecutionPrincipal {
    ExecutionPrincipal {
        tenant_id: "tenant-a".into(),
        subject_id: "subject-a".into(),
        actor_type: "USER".into(),
        roles: ["reader".into()].into(),
        scopes: [
            "read".into(),
            "nsl:skill:execute".into(),
            "nsl:replay:read".into(),
        ]
        .into(),
        auth_context_ref: "auth:reference".into(),
        verification: PrincipalVerification::Verified,
        on_behalf_of: None,
    }
}
pub fn contract(ty: TypeRef, class: DataClassification) -> ToolContract {
    ToolContract::new(ToolContractSpec {
        tool_id: "TEST.READ".into(),
        version: "1.0.0".into(),
        capability: "READ".into(),
        input_types: vec![("x".into(), self::ty("Int"))],
        output_type: ty,
        required_scope: "read".into(),
        output_classification: class,
        options: ToolContractOptions::default(),
    })
    .unwrap()
}
pub fn catalog(c: ToolContract) -> ToolContractCatalog {
    ToolContractCatalog::new([c]).unwrap()
}
pub fn request(c: &ToolContract) -> ToolCallRequest {
    ToolCallRequest {
        execution_id: "exec-a".into(),
        invocation_id: "inv-a".into(),
        node_id: "read0001".into(),
        tool_id: c.tool_id().into(),
        tool_version: c.version().into(),
        contract_hash: c.contract_hash().unwrap().to_string(),
        arguments: BTreeMap::from([(
            "x".into(),
            ValueEnvelope::complete(Value::Int(1.into()), ty("Int"), DataClassification::Public),
        )]),
        principal: principal(),
        authorization_decision_ref: "authz:a".into(),
    }
}
pub fn result(c: &ToolContract, value: Value) -> ToolResultEnvelope {
    ToolResultEnvelope {
        invocation_id: "inv-a".into(),
        tool_id: c.tool_id().into(),
        tool_version: c.version().into(),
        presence: value.presence(),
        result_hash: tool_result_hash(&value, 100_000).unwrap().to_string(),
        value,
        type_info: c.output_type().clone(),
        completeness: Completeness::Complete,
        classification: c.output_classification(),
        snapshot_ref: None,
    }
}
pub fn summary(r: &ToolResultEnvelope) -> ValueData {
    obj([
        ("value", r.value.to_data(100_000).unwrap()),
        ("type", r.type_info.to_data().unwrap()),
        ("presence", txt(r.presence.as_str())),
        ("completeness", txt(r.completeness.as_str())),
        ("classification", txt(r.classification.as_str())),
        ("result_hash", txt(&r.result_hash)),
        (
            "snapshot_ref",
            r.snapshot_ref.as_deref().map_or(ValueData::Null, txt),
        ),
        ("invocation_id", txt(&r.invocation_id)),
        ("tool_id", txt(&r.tool_id)),
        ("tool_version", txt(&r.tool_version)),
    ])
}
pub fn store() -> DevelopmentInMemorySnapshotStore {
    DevelopmentInMemorySnapshotStore::new(
        Arc::new("2026-01-01T00:00:00+00:00".parse::<SnapshotTime>().unwrap()),
        limits().json,
    )
}
pub struct Provider {
    pub result: ToolResultEnvelope,
    calls: AtomicUsize,
}
impl Provider {
    pub fn new(result: ToolResultEnvelope) -> Self {
        Self {
            result,
            calls: AtomicUsize::new(0),
        }
    }
    pub fn count(&self) -> usize {
        self.calls.load(Ordering::SeqCst)
    }
}
impl ToolExecutionPort for Provider {
    fn execute<'a>(
        &'a self,
        _: &'a ToolCallRequest,
        _: CancellationSignal,
    ) -> ToolExecutionFuture<'a> {
        self.calls.fetch_add(1, Ordering::SeqCst);
        Box::pin(async { Ok(self.result.clone()) })
    }
}
pub struct DynamicProvider(pub Provider);
impl ToolExecutionPort for DynamicProvider {
    fn execute<'a>(
        &'a self,
        r: &'a ToolCallRequest,
        c: CancellationSignal,
    ) -> ToolExecutionFuture<'a> {
        Box::pin(async move {
            let mut v = self.0.execute(r, c).await?;
            v.invocation_id = r.invocation_id.clone();
            Ok(v)
        })
    }
}
pub struct CountingStore {
    pub inner: DevelopmentInMemorySnapshotStore,
    puts: AtomicUsize,
    pub fail: bool,
}
impl CountingStore {
    pub fn new() -> Self {
        Self {
            inner: store(),
            puts: AtomicUsize::new(0),
            fail: false,
        }
    }
    pub fn put_count(&self) -> usize {
        self.puts.load(Ordering::SeqCst)
    }
}
impl SnapshotStore for CountingStore {
    fn put(
        &self,
        t: &str,
        v: &SnapshotValue,
        c: DataClassification,
        d: &Integer,
        h: Option<&SnapshotValue>,
    ) -> SnapshotResult<SnapshotRef> {
        self.puts.fetch_add(1, Ordering::SeqCst);
        if self.fail {
            return Err(SnapshotError::new(SnapshotErrorKind::State, "$.store"));
        }
        self.inner.put(t, v, c, d, h)
    }
    fn get(&self, r: &SnapshotRef, p: &dyn SnapshotPrincipal) -> SnapshotResult<SnapshotValue> {
        self.inner.get(r, p)
    }
    fn delete(&self, r: &SnapshotRef, p: &dyn SnapshotPrincipal) -> SnapshotResult<()> {
        self.inner.delete(r, p)
    }
    fn purge_expired(&self) -> SnapshotResult<usize> {
        self.inner.purge_expired()
    }
}
pub struct ExpiredStore<'a>(pub &'a dyn SnapshotStore);
impl SnapshotStore for ExpiredStore<'_> {
    fn put(
        &self,
        t: &str,
        v: &SnapshotValue,
        c: DataClassification,
        d: &Integer,
        h: Option<&SnapshotValue>,
    ) -> SnapshotResult<SnapshotRef> {
        self.0.put(t, v, c, d, h)
    }
    fn get(&self, _: &SnapshotRef, _: &dyn SnapshotPrincipal) -> SnapshotResult<SnapshotValue> {
        Err(SnapshotError::new(
            SnapshotErrorKind::Expired,
            "$.reference",
        ))
    }
    fn delete(&self, r: &SnapshotRef, p: &dyn SnapshotPrincipal) -> SnapshotResult<()> {
        self.0.delete(r, p)
    }
    fn purge_expired(&self) -> SnapshotResult<usize> {
        self.0.purge_expired()
    }
}
pub fn execution_request() -> ExecutionRequest {
    ExecutionRequest::new(
        "exec-a".into(),
        BTreeMap::from([
            ("n".into(), Value::Int(1.into())),
            ("extra".into(), Value::Int(99.into())),
        ]),
        BTreeMap::from([
            (
                "user".into(),
                Value::Record(BTreeMap::from([
                    ("label".into(), Value::String("검증😀".into())),
                    ("extra".into(), Value::Bool(false)),
                ])),
            ),
            ("extra".into(), Value::Int(99.into())),
        ]),
        ExecutionSecurityContext {
            principal: principal(),
            data_policy: DataHandlingPolicy::default(),
        },
        None,
    )
    .unwrap()
}
pub fn replay_request() -> ReplayRequest<'static> {
    ReplayRequest {
        execution_id: "exec-b",
        principal: principal(),
        policy: DataHandlingPolicy::default(),
    }
}
