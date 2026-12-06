use nsl_audit::*;
use nsl_core::{Integer, JsonLimits, Value, ValueData};
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, sync::Arc};
#[test]
fn calendar_days_fixed_offsets_and_microsecond_boundaries_preserve_exact_instants() {
    for (from, days, to) in [
        (
            "0001-01-01T00:00:00+23:59:59.999999",
            1,
            "0001-01-02T00:00:00+23:59:59.999999",
        ),
        (
            "1900-02-28T23:59:59.999999Z",
            1,
            "1900-03-01T23:59:59.999999+00:00",
        ),
        ("2000-02-28T00:00:00-05:00", 2, "2000-03-01T00:00:00-05:00"),
        ("2024-02-28T00:00:00+09:00", 2, "2024-03-01T00:00:00+09:00"),
        (
            "9999-12-30T23:59:59.999999-23:59:59.999999",
            1,
            "9999-12-31T23:59:59.999999-23:59:59.999999",
        ),
    ] {
        let now = from.parse::<SnapshotTime>().unwrap();
        let expiry = now.checked_add_days(&days.into()).unwrap();
        assert_eq!(expiry.to_string(), to);
        assert_eq!(
            expiry.absolute_microseconds() - now.absolute_microseconds(),
            days * 86_400_000_000
        );
        assert_eq!(expiry, expiry.to_string().parse().unwrap());
    }
    let a = "2026-12-02T03:04:05.000006Z"
        .parse::<SnapshotTime>()
        .unwrap();
    let b = "2026-12-02T12:04:05.000006+09:00"
        .parse::<SnapshotTime>()
        .unwrap();
    assert_eq!(a, b);
    for days in [0, -1] {
        assert_eq!(
            a.checked_add_days(&days.into()).unwrap_err().kind,
            SnapshotErrorKind::Retention
        );
    }
    for days in ["1", "99999999999999999999999"] {
        let last = "9999-12-31T23:59:59.999999Z"
            .parse::<SnapshotTime>()
            .unwrap();
        let e = last
            .checked_add_days(&days.parse::<Integer>().unwrap())
            .unwrap_err();
        assert_eq!(e.kind, SnapshotErrorKind::ExpiryOverflow);
        assert_eq!(e.path, "$.retention_days");
    }
    for bad in [
        "",
        "not-time",
        "2026-12-02T00:00:00",
        "2026-02-30T00:00:00Z",
        "2026-12-02T00:00:00+24:00",
        "2026-12-02T00:00:00+00:60",
    ] {
        let e = bad.parse::<SnapshotTime>().unwrap_err();
        assert_eq!(e.kind, SnapshotErrorKind::Clock);
        assert_eq!(e.path, "$.clock.now");
        assert_eq!(e.code(), None);
    }
    assert_eq!(format!("{a:?}"), a.to_string());
}
#[test]
fn typed_and_encoded_value_hash_limits_and_reference_projections_are_explicit() {
    let limits = JsonLimits {
        max_bytes: 20_000,
        max_depth: 32,
        max_nodes: 1000,
    };
    let time = "2026-12-02T00:00:00Z".parse::<SnapshotTime>().unwrap();
    let store = DevelopmentInMemorySnapshotStore::new(Arc::new(time), limits);
    for v in [
        SnapshotValue::Encoded(ValueData::Null),
        SnapshotValue::Nsl(Value::Record(BTreeMap::new())),
    ] {
        let r = store
            .put(
                "tenant-a",
                &v,
                nsl_core::DataClassification::Internal,
                &1.into(),
                None,
            )
            .unwrap();
        assert_eq!(r.value_hash, v.hash(limits).unwrap());
        assert!(matches!(r.to_data(), ValueData::Object(_)));
    }
    for axis in 0..3 {
        let mut l = limits;
        match axis {
            0 => l.max_bytes = 0,
            1 => l.max_depth = 0,
            _ => l.max_nodes = 0,
        };
        let v = SnapshotValue::Encoded(ValueData::Object(BTreeMap::from([(
            "x".into(),
            ValueData::Null,
        )])));
        assert_eq!(v.to_data(l).unwrap_err().kind, SnapshotErrorKind::Hash);
    }
    let v = SnapshotValue::Encoded(ValueData::Bool(false));
    let r = store
        .put(
            "tenant-a",
            &v,
            nsl_core::DataClassification::Internal,
            &1.into(),
            Some(&SnapshotValue::Encoded(ValueData::Null)),
        )
        .unwrap();
    assert_eq!(r.value_hash, v.hash(limits).unwrap());
    let error = SnapshotError::new(SnapshotErrorKind::Clock, "$.token=SYNTHETIC_SENTINEL");
    assert!(!format!("{error} {error:?}").contains("SYNTHETIC_SENTINEL"));
}

#[test]
fn snapshot_inventory_keeps_original_oracle_and_dependency_review_chain() {
    let l = JsonLimits {
        max_bytes: 1_000_000,
        max_depth: 64,
        max_nodes: 20_000,
    };
    let json = |b: &[u8]| nsl_core::parse_json_with_limits(b, l).unwrap();
    let field = |v: ValueData, k: &str| {
        let ValueData::Object(o) = v else {
            panic!("object")
        };
        o[k].clone()
    };
    let sha = |b: &[u8]| {
        ValueData::String(
            Sha256::digest(b)
                .iter()
                .map(|v| format!("{v:02x}"))
                .collect(),
        )
    };
    let manifest = json(include_bytes!("fixtures/snapshot-manifest.json"));
    assert_eq!(
        field(manifest.clone(), "oracle_commit"),
        ValueData::from("28a949ec96581cbdc52c8133527b23bb5b72ee0a")
    );
    assert_eq!(
        field(manifest.clone(), "oracle_lock_sha256"),
        sha(include_bytes!(
            "../../../../rust-transition/baseline/python-oracle-lock.json"
        ))
    );
    assert_eq!(
        field(manifest.clone(), "identical_bytes_and_sha256"),
        ValueData::Bool(true)
    );
    for (name, bytes) in [
        (
            "generate_snapshot.py",
            include_bytes!("fixtures/generate_snapshot.py").as_slice(),
        ),
        (
            "snapshot-oracle.tsv",
            include_bytes!("fixtures/snapshot-oracle.tsv").as_slice(),
        ),
    ] {
        assert_eq!(field(field(manifest.clone(), "files"), name), sha(bytes));
    }
    let review = json(include_bytes!("../snapshot-dependency-review.json"));
    assert_eq!(
        field(review.clone(), "cargo_lock_sha256"),
        field(
            json(include_bytes!("../../nsl-replay/dependency-review.json")),
            "previous_cargo_lock_sha256"
        )
    );
    assert_eq!(
        field(review, "previous_cargo_lock_sha256"),
        field(
            json(include_bytes!("../dependency-review.json")),
            "cargo_lock_sha256"
        )
    );
    for (old, new, key) in [
        (
            include_bytes!("../../nsl-package/tests/fixtures/crypto-cross-language-r11-s01.json")
                .as_slice(),
            include_bytes!("../../nsl-package/tests/fixtures/crypto-cross-language.json")
                .as_slice(),
            "cases",
        ),
        (
            include_bytes!("../../nsl-package/tests/fixtures/security-gate-r11-s01.json")
                .as_slice(),
            include_bytes!("../../nsl-package/tests/fixtures/security-gate.json").as_slice(),
            "fuzz",
        ),
    ] {
        assert_eq!(field(json(old), key), field(json(new), key));
    }
}
