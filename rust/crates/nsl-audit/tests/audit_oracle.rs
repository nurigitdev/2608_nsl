use nsl_audit::*;
use nsl_core::{
    DataClassification, Integer, JsonLimits, Money, NslDecimal, Value, ValueData, canonical_json,
    parse_json_with_limits,
};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap,
    sync::atomic::{AtomicUsize, Ordering},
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
fn s(v: &ValueData) -> &str {
    let ValueData::String(s) = v else {
        panic!("string")
    };
    s
}
fn a(v: &ValueData) -> &[ValueData] {
    let ValueData::Array(a) = v else {
        panic!("array")
    };
    a
}
fn obj(v: &ValueData) -> &BTreeMap<String, ValueData> {
    let ValueData::Object(o) = v else {
        panic!("object")
    };
    o
}
fn hex(b: &[u8]) -> String {
    b.iter().map(|b| format!("{b:02x}")).collect()
}
fn unhex(s: &str) -> Vec<u8> {
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).unwrap())
        .collect()
}
fn string(s: impl Into<String>) -> ValueData {
    ValueData::String(s.into())
}
fn array(xs: impl IntoIterator<Item = ValueData>) -> ValueData {
    ValueData::Array(xs.into_iter().collect())
}
fn integer(v: &ValueData) -> Integer {
    let ValueData::Number(n) = v else {
        panic!("integer")
    };
    n.clone()
}
fn optional(v: &ValueData) -> Option<String> {
    if *v == ValueData::Null {
        None
    } else {
        Some(s(v).into())
    }
}
fn fields(v: &ValueData) -> AuditEventFields {
    AuditEventFields {
        correlation: AuditCorrelation {
            execution_id: s(at(v, "execution_id")).into(),
            skill_id: s(at(v, "skill_id")).into(),
            skill_version: s(at(v, "skill_version")).into(),
            semantic_hash: s(at(v, "semantic_hash")).into(),
            runtime_version: s(at(v, "runtime_version")).into(),
            principal: AuditPrincipal {
                tenant_id: optional(at(v, "tenant_id")),
                subject_id: optional(at(v, "subject_id")),
                auth_context_ref: optional(at(v, "auth_context_ref")),
            },
        },
        sequence: integer(at(v, "sequence")),
        event_type: s(at(v, "event_type")).into(),
        retention_days: integer(at(v, "retention_days")),
        classification: s(at(v, "classification")).parse().unwrap(),
        payload: inflate(at(v, "payload")),
        previous_event_hash: optional(at(v, "previous_event_hash")),
    }
}
fn typed(v: &ValueData) -> Option<ValueData> {
    let ValueData::Object(o) = v else { return None };
    let kind = o.get("$nsl")?;
    let value = s(&o["value"]);
    Some(
        match s(kind) {
            "Decimal" => Value::Decimal(value.parse::<NslDecimal>().unwrap()),
            "Money" => Value::Money(Money::new(
                value.parse().unwrap(),
                s(&o["currency"]).parse().unwrap(),
            )),
            "Date" => Value::Date(value.into()),
            "DateTime" => Value::DateTime(value.into()),
            _ => panic!("type"),
        }
        .to_data(limits().max_bytes)
        .unwrap(),
    )
}
fn input(v: &ValueData) -> AuditInput {
    if let Some(v) = typed(v) {
        return AuditInput::from(&v);
    }
    if let ValueData::Object(o) = v {
        if let Some(n) = o.get("$raw_number") {
            return AuditInput::Number(s(n).into());
        }
        if let Some(p) = o.get("$pairs") {
            return AuditInput::Object(
                a(p).iter()
                    .map(|v| (s(&a(v)[0]).into(), input(&a(v)[1])))
                    .collect(),
            );
        }
        return AuditInput::Object(o.iter().map(|(k, v)| (k.clone(), input(v))).collect());
    }
    match v {
        ValueData::Array(a) => AuditInput::Array(a.iter().map(input).collect()),
        _ => AuditInput::from(v),
    }
}
fn inflate(v: &ValueData) -> ValueData {
    if let Some(v) = typed(v) {
        return v;
    }
    match input(v) {
        AuditInput::Null => ValueData::Null,
        AuditInput::Bool(b) => ValueData::Bool(b),
        AuditInput::Number(n) => ValueData::Number(n.parse().unwrap()),
        AuditInput::Text(s) => string(s),
        AuditInput::Array(_) => array(a(v).iter().map(inflate)),
        AuditInput::Object(_) => ValueData::Object(
            obj(v)
                .iter()
                .map(|(k, v)| (k.clone(), inflate(v)))
                .collect(),
        ),
    }
}
fn record(v: &ValueData) -> Result<(Vec<AuditEvent>, Integer, Option<String>)> {
    let sink = InMemoryAuditSink::default();
    let mut c = AuditCorrelation::default();
    if let Some(cfg) = obj(v).get("correlation") {
        for (k, value) in obj(cfg) {
            match k.as_str() {
                "execution_id" => c.execution_id = s(value).into(),
                "skill_id" => c.skill_id = s(value).into(),
                "skill_version" => c.skill_version = s(value).into(),
                "semantic_hash" => c.semantic_hash = s(value).into(),
                "runtime_version" => c.runtime_version = s(value).into(),
                "principal" => {
                    c.principal = AuditPrincipal {
                        tenant_id: Some(s(at(value, "tenant_id")).into()),
                        subject_id: Some(s(at(value, "subject_id")).into()),
                        auth_context_ref: Some(s(at(value, "auth_context_ref")).into()),
                    }
                }
                _ => panic!("correlation"),
            }
        }
    }
    let mut max = DataClassification::Internal;
    let mut days = 90.into();
    if let Some(p) = obj(v).get("policy") {
        if let Some(m) = obj(p).get("max_trace_classification") {
            max = s(m).parse().unwrap();
        }
        if let Some(d) = obj(p).get("audit_retention_days") {
            days = integer(d);
        }
    }
    let mut r = AuditRecorder::new(&sink, AuditPolicy::new(max, days)?, c, limits())?;
    for e in a(at(v, "events")) {
        let e = obj(e);
        let p = e
            .get("payload")
            .map(input)
            .unwrap_or(AuditInput::Object(vec![]));
        let m = e.get("metadata").map(input);
        let snapshot = e.get("snapshot").map(|v| AuditSnapshotEvidence {
            snapshot_id: s(at(v, "snapshot_id")).into(),
            value_hash: s(at(v, "value_hash")).into(),
            classification: s(at(v, "classification")).parse().unwrap(),
        });
        r.emit(
            e.get("event_type").map(s).unwrap_or("TEST"),
            &p,
            e.get("classification")
                .map(s)
                .unwrap_or("INTERNAL")
                .parse()
                .unwrap(),
            snapshot.as_ref(),
            m.as_ref(),
        )?;
    }
    Ok((
        sink.events().unwrap(),
        r.sequence().clone(),
        r.previous_event_hash().map(str::to_owned),
    ))
}

#[test]
fn event_bytes_hashes_classification_redaction_and_correlations_match_frozen_oracle() {
    let (mut ordinary, mut differences) = (0, 0);
    for line in include_str!("fixtures/audit-oracle.tsv").lines().skip(1) {
        let (name, data) = line.split_once('\t').unwrap();
        let row = json(&unhex(data));
        let v = at(&row, "input");
        let kind = s(at(&row, "kind"));
        let observed: Result<ValueData> = match kind {
            "hash" => {
                let mut data = inflate(v);
                let hash = if matches!(v,ValueData::Object(o) if o.get("$nsl")==Some(&string("Money")))
                {
                    let money = Money::new(
                        s(at(v, "value")).parse().unwrap(),
                        s(at(v, "currency")).parse().unwrap(),
                    );
                    data = ValueData::Object(BTreeMap::from([
                        (
                            "amount".into(),
                            Value::Decimal(money.amount().clone())
                                .to_data(limits().max_bytes)
                                .unwrap(),
                        ),
                        ("currency".into(), string(money.currency().as_str())),
                    ]));
                    nsl_value_hash(&Value::Money(money), limits())
                } else {
                    value_hash(&data, limits())
                };
                hash.map(|hash| {
                    array([
                        string("ok"),
                        string(hash),
                        string(hex(&canonical_json(&data).unwrap())),
                    ])
                })
            }
            "redact" => redact_data(&input(v), limits())
                .map(|v| array([string("ok"), string(hex(&canonical_json(&v).unwrap()))])),
            "create" => AuditEvent::create(fields(v), limits()).map(|e| {
                e.verify(limits()).unwrap();
                array([string("ok"), string(hex(&e.encode(limits()).unwrap()))])
            }),
            "decode" => AuditEvent::from_data(v, limits()).map(|e| {
                assert_eq!(
                    e,
                    AuditEvent::decode(&e.encode(limits()).unwrap(), limits()).unwrap()
                );
                array([string("ok"), string(hex(&e.encode(limits()).unwrap()))])
            }),
            "record" => record(v).map(|(events, seq, hash)| {
                array([
                    string("ok"),
                    array(events.iter().map(|e| {
                        e.verify(limits()).unwrap();
                        string(hex(&e.encode(limits()).unwrap()))
                    })),
                    ValueData::Number(seq),
                    hash.map_or(ValueData::Null, string),
                ])
            }),
            _ => panic!("kind"),
        };
        let expected = at(&row, "oracle");
        if *at(&row, "approved_difference") != ValueData::Null {
            assert_eq!(s(&a(expected)[0]), "ok", "{name}");
            let e = observed.unwrap_err();
            let expected_kind = match s(at(&row, "approved_difference")) {
                "audit-metadata-credential" => AuditErrorKind::Credential,
                "audit-number-policy" => AuditErrorKind::IntegerRequired,
                _ => panic!("unapproved difference"),
            };
            assert_eq!(e.kind, expected_kind, "{name}");
            assert_eq!(e.path, s(at(&row, "rust_error_path")), "{name}");
            assert_eq!(e.code(), None);
            differences += 1;
        } else {
            if s(&a(expected)[0]) == "error" {
                assert!(observed.is_err(), "{name}: {observed:?}");
            } else {
                assert_eq!(observed.unwrap(), *expected, "{name}");
            }
            ordinary += 1;
        }
    }
    assert_eq!((ordinary, differences), (195, 21));
    println!(
        "R11-S01: {ordinary} ordinary Oracle matches + {differences} approved strict rejections"
    );
}
fn baseline() -> AuditEvent {
    let line = include_str!("fixtures/audit-oracle.tsv")
        .lines()
        .find(|l| l.starts_with("create-base\t"))
        .unwrap();
    AuditEvent::create(
        fields(at(&json(&unhex(line.split_once('\t').unwrap().1)), "input")),
        limits(),
    )
    .unwrap()
}
fn dimensions(v: &ValueData) -> (usize, usize) {
    let mut pending = vec![(v, 0usize)];
    let (mut nodes, mut depth) = (0, 0);
    while let Some((v, d)) = pending.pop() {
        nodes += 1;
        depth = depth.max(d);
        match v {
            ValueData::Object(o) => pending.extend(o.values().map(|v| (v, d + 1))),
            ValueData::Array(a) => pending.extend(a.iter().map(|v| (v, d + 1))),
            _ => {}
        }
    }
    (nodes, depth)
}
#[test]
fn inclusive_bytes_depth_nodes_and_integer_boundaries_fail_before_sink_or_state() {
    let event = baseline();
    let data = event.to_data();
    let wire = event.encode(limits()).unwrap();
    let (nodes, depth) = dimensions(&data);
    for axis in 0..3 {
        let exact = [wire.len(), depth, nodes][axis];
        for n in [0, 1, exact - 1, exact, exact + 1] {
            let mut l = limits();
            match axis {
                0 => l.max_bytes = n,
                1 => l.max_depth = n,
                _ => l.max_nodes = n,
            };
            let encoded = event.encode(l);
            let decoded = AuditEvent::decode(&wire, l);
            assert_eq!(encoded.is_ok(), n >= exact);
            assert_eq!(decoded.is_ok(), n >= exact);
        }
    }
    for n in [0, 1, 4299, 4300, 4301] {
        let token = if n == 0 { "0".into() } else { "9".repeat(n) };
        let input = AuditInput::Object(vec![("n".into(), AuditInput::Number(token))]);
        let sink = InMemoryAuditSink::default();
        let mut recorder = AuditRecorder::new(
            &sink,
            AuditPolicy::default(),
            AuditCorrelation::default(),
            limits(),
        )
        .unwrap();
        let r = recorder.emit("TEST", &input, DataClassification::Public, None, None);
        assert_eq!(r.is_ok(), n <= 4300);
        assert_eq!(sink.events().unwrap().len(), usize::from(n <= 4300));
    }
    for token in ["1.0", "1e0", "-0.0", "NaN", "Infinity", "-Infinity"] {
        let p = AuditInput::Object(vec![("password".into(), AuditInput::Number(token.into()))]);
        let sink = InMemoryAuditSink::default();
        let mut r = AuditRecorder::new(
            &sink,
            AuditPolicy::default(),
            AuditCorrelation::default(),
            limits(),
        )
        .unwrap();
        let e = r
            .emit("TEST", &p, DataClassification::Restricted, None, None)
            .unwrap_err();
        assert_eq!(e.kind, AuditErrorKind::IntegerRequired);
        assert_eq!(e.path, "$.payload.password");
        assert_eq!(r.sequence().as_str(), "0");
        assert_eq!(r.previous_event_hash(), None);
        assert!(sink.events().unwrap().is_empty());
    }
}
struct FailOnce {
    calls: AtomicUsize,
    sink: InMemoryAuditSink,
}
impl AuditSink for FailOnce {
    fn append(&self, e: &AuditEvent) -> std::result::Result<(), AuditSinkError> {
        if self.calls.fetch_add(1, Ordering::SeqCst) == 0 {
            Err(AuditSinkError)
        } else {
            self.sink.append(e)
        }
    }
}
#[test]
fn sink_failure_and_rejected_retries_preserve_sequence_hash_and_caller_payload() {
    let sink = FailOnce {
        calls: AtomicUsize::new(0),
        sink: InMemoryAuditSink::default(),
    };
    let p = AuditInput::Object(vec![(
        "password".into(),
        AuditInput::Text("SYNTHETIC_SECRET".into()),
    )]);
    let copy = p.clone();
    let mut r = AuditRecorder::new(
        &sink,
        AuditPolicy::default(),
        AuditCorrelation::default(),
        limits(),
    )
    .unwrap();
    assert_eq!(
        r.emit("TEST", &p, DataClassification::Public, None, None)
            .unwrap_err()
            .kind,
        AuditErrorKind::Sink
    );
    assert_eq!(r.sequence().as_str(), "0");
    assert_eq!(r.previous_event_hash(), None);
    r.emit("TEST", &p, DataClassification::Public, None, None)
        .unwrap();
    let hash = r.previous_event_hash().unwrap().to_string();
    for bad in [
        "token=SYNTHETIC_SECRET",
        "Bearer SYNTHETIC_SECRET",
        "token=prefix[REDACTED]suffix",
        "token=NSL_MASKED_REFERENCE",
    ] {
        let e = r
            .emit(bad, &p, DataClassification::Public, None, None)
            .unwrap_err();
        assert_eq!(e.kind, AuditErrorKind::Credential);
        assert!(!format!("{e:?} {e}").contains("SYNTHETIC_SECRET"));
        assert_eq!(r.sequence().as_str(), "1");
        assert_eq!(r.previous_event_hash(), Some(hash.as_str()));
    }
    r.emit("NEXT", &p, DataClassification::Public, None, None)
        .unwrap();
    let events = sink.sink.events().unwrap();
    assert_eq!(
        events[1].fields().previous_event_hash.as_deref(),
        Some(hash.as_str())
    );
    assert_eq!(p, copy);
    assert_eq!(sink.calls.load(Ordering::SeqCst), 3);
    assert!(!format!("{:?}", events).contains("SYNTHETIC_SECRET"));
}
#[test]
fn malformed_input_snapshot_metadata_and_decoder_errors_are_safe_and_typed() {
    let sink = InMemoryAuditSink::default();
    let p = AuditInput::Object(vec![]);
    let mut r = AuditRecorder::new(
        &sink,
        AuditPolicy::default(),
        AuditCorrelation::default(),
        limits(),
    )
    .unwrap();
    for bad in [
        AuditInput::Null,
        AuditInput::Object(vec![
            ("x".into(), AuditInput::Null),
            ("x".into(), AuditInput::Null),
        ]),
    ] {
        assert!(
            r.emit("TEST", &bad, DataClassification::Public, None, None)
                .is_err()
        );
    }
    assert!(
        r.emit(
            "TEST",
            &p,
            DataClassification::Restricted,
            None,
            Some(&AuditInput::Null)
        )
        .is_err()
    );
    for field in 0..2 {
        let s = AuditSnapshotEvidence {
            snapshot_id: if field == 0 {
                "token=SYNTHETIC_SECRET".into()
            } else {
                "s".into()
            },
            value_hash: if field == 1 {
                "Bearer SYNTHETIC_SECRET".into()
            } else {
                "hash".into()
            },
            classification: DataClassification::Internal,
        };
        assert_eq!(
            r.emit("TEST", &p, DataClassification::Public, Some(&s), None)
                .unwrap_err()
                .kind,
            AuditErrorKind::Credential
        );
    }
    assert_eq!(r.sequence().as_str(), "0");
    assert!(sink.events().unwrap().is_empty());
    for bad in [
        b"\xff".as_slice(),
        b"{",
        b"{\"a\":1,\"a\":2}",
        b"{\"payload\":{\"x\":1.5}}",
    ] {
        let e = AuditEvent::decode(bad, limits()).unwrap_err();
        assert_eq!(e.code(), None);
    }
    let mut v = baseline().to_data();
    let ValueData::Object(ref mut o) = v else {
        unreachable!()
    };
    o.insert("event_hash".into(), string("token=SYNTHETIC_SECRET"));
    assert_eq!(
        AuditEvent::from_data(&v, limits()).unwrap_err().kind,
        AuditErrorKind::Credential
    );
    assert_eq!(
        AuditPolicy::new(DataClassification::Internal, 0.into())
            .unwrap_err()
            .kind,
        AuditErrorKind::Retention
    );
    let _ = format!("{}", AuditSinkError);
}
#[test]
fn corpus_inventory_binds_generator_original_observations_and_oracle_lock() {
    let m = json(include_bytes!("fixtures/audit-manifest.json"));
    assert_eq!(
        s(at(&m, "oracle_commit")),
        "28a949ec96581cbdc52c8133527b23bb5b72ee0a"
    );
    assert_eq!(
        s(at(&m, "oracle_lock_sha256")),
        hex(&Sha256::digest(include_bytes!(
            "../../../../rust-transition/baseline/python-oracle-lock.json"
        )))
    );
    assert_eq!(at(&m, "identical_bytes_and_sha256"), &ValueData::Bool(true));
    assert_eq!(integer(at(&m, "cases")).as_str(), "216");
    for (n, b) in [
        (
            "generate_audit.py",
            include_bytes!("fixtures/generate_audit.py").as_slice(),
        ),
        (
            "audit-oracle.tsv",
            include_bytes!("fixtures/audit-oracle.tsv").as_slice(),
        ),
    ] {
        assert_eq!(s(at(at(&m, "files"), n)), hex(&Sha256::digest(b)));
    }
}

#[test]
fn typed_value_hashing_preserves_root_money_distinction_and_cumulative_budgets() {
    let value = Value::Record(BTreeMap::from([(
        "é\n\u{1}".into(),
        Value::List(vec![
            Value::Null,
            Value::Bool(false),
            Value::String("\"\\\u{8}\u{c}\n\r\t😀".into()),
            Value::Int((-1).into()),
            Value::Decimal("1.25".parse().unwrap()),
            Value::Money(Money::new("1.50".parse().unwrap(), "USD".parse().unwrap())),
        ]),
    )]));
    let data = value.to_data(limits().max_bytes).unwrap();
    let bytes = canonical_json(&data).unwrap().len();
    let (nodes, depth) = dimensions(&data);
    assert_eq!(
        nsl_value_hash(&value, limits()).unwrap(),
        value_hash(&data, limits()).unwrap()
    );
    for axis in 0..3 {
        let max = [bytes, depth, nodes][axis];
        for n in [0, 1, max - 1, max, max + 1] {
            let mut l = limits();
            match axis {
                0 => l.max_bytes = n,
                1 => l.max_depth = n,
                _ => l.max_nodes = n,
            };
            assert_eq!(nsl_value_hash(&value, l).is_ok(), n >= max);
        }
    }
    for value in [
        Value::List(vec![]),
        Value::Record(BTreeMap::new()),
        Value::Date("2026-12-02".into()),
        Value::DateTime("2026-12-02T00:00:00+00:00".into()),
    ] {
        let data = value.to_data(limits().max_bytes).unwrap();
        assert_eq!(
            nsl_value_hash(&value, limits()).unwrap(),
            value_hash(&data, limits()).unwrap()
        );
    }
    let money = Value::Money(Money::new("1.25".parse().unwrap(), "USD".parse().unwrap()));
    assert_ne!(
        nsl_value_hash(&money, limits()).unwrap(),
        value_hash(&money.to_data(limits().max_bytes).unwrap(), limits()).unwrap()
    );
    let large = Value::Decimal("1E+10000".parse().unwrap());
    let mut l = limits();
    l.max_bytes = 100;
    assert_eq!(
        nsl_value_hash(&large, l).unwrap_err().kind,
        AuditErrorKind::Bytes
    );
}

#[test]
fn raw_input_limits_and_mask_expansion_are_inclusive_and_panic_free() {
    let input = AuditInput::Object(vec![(
        "a".into(),
        AuditInput::Array(vec![
            AuditInput::Null,
            AuditInput::Bool(false),
            AuditInput::Text("é😀".into()),
        ]),
    )]);
    let data = redact_data(&input, limits()).unwrap();
    let bytes = canonical_json(&data).unwrap().len();
    let (nodes, depth) = dimensions(&data);
    for axis in 0..3 {
        let max = [bytes, depth, nodes][axis];
        for n in [0, 1, max - 1, max, max + 1] {
            let mut l = limits();
            match axis {
                0 => l.max_bytes = n,
                1 => l.max_depth = n,
                _ => l.max_nodes = n,
            };
            assert_eq!(redact_data(&input, l).is_ok(), n >= max);
        }
    }
    let masked = AuditInput::Object(vec![("password".into(), AuditInput::Null)]);
    let mut l = limits();
    l.max_bytes = 18;
    assert_eq!(
        redact_data(&masked, l).unwrap_err().kind,
        AuditErrorKind::Bytes
    );
    // Deterministic bounded malformed-byte decoder target; unchanged values and
    // hashes on success, typed safe failure otherwise. No ambient I/O.
    let base = baseline().encode(limits()).unwrap();
    let mut seed = 0x28a949e01101u64;
    for i in 0..512 {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        let mut raw = base.clone();
        let at = (seed % raw.len() as u64) as usize;
        raw[at] ^= 1 << ((seed >> 32) % 8);
        if i % 3 == 0 {
            raw.truncate(at);
        }
        let result = AuditEvent::decode(&raw, limits());
        if let Ok(event) = result {
            event.verify(limits()).unwrap();
            assert_eq!(
                AuditEvent::decode(&event.encode(limits()).unwrap(), limits()).unwrap(),
                event
            );
        }
    }
}

#[test]
fn dependency_chain_and_previous_security_crypto_outcomes_remain_unchanged() {
    let review = json(include_bytes!("../dependency-review.json"));
    assert_eq!(
        s(at(&review, "cargo_lock_sha256")),
        s(at(
            &json(include_bytes!("../snapshot-dependency-review.json")),
            "previous_cargo_lock_sha256"
        ))
    );
    assert_eq!(
        s(at(&review, "previous_cargo_lock_sha256")),
        s(at(
            &json(include_bytes!(
                "../../nsl-trust/preflight-dependency-review.json"
            )),
            "cargo_lock_sha256"
        ))
    );
    for (old, new, key) in [
        (
            include_bytes!("../../nsl-package/tests/fixtures/crypto-cross-language-r10-s06.json")
                .as_slice(),
            include_bytes!("../../nsl-package/tests/fixtures/crypto-cross-language.json")
                .as_slice(),
            "cases",
        ),
        (
            include_bytes!("../../nsl-package/tests/fixtures/security-gate-r10-s06.json")
                .as_slice(),
            include_bytes!("../../nsl-package/tests/fixtures/security-gate.json").as_slice(),
            "fuzz",
        ),
    ] {
        assert_eq!(at(&json(old), key), at(&json(new), key));
    }
}

#[test]
fn public_hash_material_and_default_redacted_metadata_preserve_safe_wire_identity() {
    let event = baseline();
    let material = event.hash_material(limits()).unwrap();
    assert_eq!(
        value_hash(&json(&material), limits()).unwrap(),
        event.event_hash()
    );
    for raw in [b"null".as_slice(), b"[]", b"true", b"1"] {
        assert_eq!(
            AuditEvent::decode(raw, limits()).unwrap_err().kind,
            AuditErrorKind::Schema
        );
    }
    let data = ValueData::Array(vec![
        ValueData::Bool(true),
        ValueData::Array(vec![ValueData::Null]),
    ]);
    let converted = AuditInput::from(&data);
    assert_eq!(redact_data(&converted, limits()).unwrap(), data);
    assert!(!format!("{converted:?}").contains("true"));
    let sink = InMemoryAuditSink::default();
    let mut r = AuditRecorder::new(
        &sink,
        AuditPolicy::default(),
        AuditCorrelation::default(),
        limits(),
    )
    .unwrap();
    let p = AuditInput::Object(vec![(
        "customer".into(),
        AuditInput::Text("SYNTHETIC_CUSTOMER".into()),
    )]);
    r.emit("TEST", &p, DataClassification::Confidential, None, None)
        .unwrap();
    let events = sink.events().unwrap();
    let safe = &events[0].fields().payload;
    assert_eq!(at(safe, "redacted"), &ValueData::Bool(true));
    assert_eq!(obj(safe).len(), 2);
    assert!(
        !String::from_utf8(events[0].encode(limits()).unwrap())
            .unwrap()
            .contains("SYNTHETIC_CUSTOMER")
    );
}
