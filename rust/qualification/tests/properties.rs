use nsl_core::*;
use std::{collections::BTreeMap, str::FromStr};

fn ty(kind: TypeKind) -> TypeRef {
    TypeRef::new(kind).unwrap()
}

#[test]
fn exact_bounded_decimal_money_and_integer_laws() {
    // An independent i128 oracle: these operands/products fit well inside the
    // fixed 28-significant-digit context, so no rounding premise is hidden.
    let mut count = 0;
    for a in -64_i128..=64 {
        for b in [-99991_i128, -100, -1, 0, 1, 100, 99991] {
            let x = NslDecimal::from_str(&a.to_string()).unwrap();
            let y = NslDecimal::from_str(&b.to_string()).unwrap();
            let sum = x.checked_add(&y).unwrap();
            assert_eq!(sum.to_fixed_point(128).unwrap(), (a + b).to_string());
            assert_eq!(sum.checked_sub(&y).unwrap(), x);
            assert_eq!(
                x.checked_mul(&y).unwrap(),
                (a * b).to_string().parse().unwrap()
            );
            assert_eq!(x.partial_cmp(&y), Some(a.cmp(&b)));
            if b != 0 {
                let product = x.checked_mul(&y).unwrap();
                assert_eq!(product.checked_div(&y).unwrap(), x);
            }
            for currency in ["KRW", "USD", "JPY"] {
                let m = Money::new(x.clone(), currency.parse().unwrap());
                let n = Money::new(y.clone(), currency.parse().unwrap());
                assert_eq!(m.checked_add(&n).unwrap().checked_sub(&n).unwrap(), m);
            }
            count += 1;
        }
    }
    assert_eq!(count, 903);
    for code in ["", "US", "USDD", "usd", "UＳD", "12A", " KRW"] {
        assert!(code.parse::<CurrencyCode>().is_err());
    }
    let usd = Money::new("1.00".parse().unwrap(), "USD".parse().unwrap());
    let krw = Money::new("1.00".parse().unwrap(), "KRW".parse().unwrap());
    assert!(usd.checked_add(&krw).is_err());
    assert!(usd.checked_sub(&krw).is_err());
}

#[test]
fn nested_type_roundtrip_and_recursive_optional_rejection() {
    let primitives = ["Bool", "Int", "Decimal", "String", "Date", "DateTime"];
    let mut count = 0;
    for name in primitives {
        let mut base = ty(TypeKind::Primitive(name.into()));
        let mut optional = ty(TypeKind::Optional(Box::new(base.clone())));
        for depth in 0..=12 {
            let data = base.to_data().unwrap();
            assert_eq!(TypeRef::from_data(&data).unwrap(), base);
            assert_eq!(optional.to_data(), Err(TypeError::InternalOptional));
            base = ty(TypeKind::Record {
                name: format!("R{depth}"),
                fields: vec![("values".into(), ty(TypeKind::List(Box::new(base))))],
            });
            optional = ty(TypeKind::Record {
                name: format!("R{depth}"),
                fields: vec![("values".into(), ty(TypeKind::List(Box::new(optional))))],
            });
            count += 1;
        }
    }
    assert_eq!(count, 78);
    let list = ty(TypeKind::List(Box::new(ty(TypeKind::Primitive(
        "Int".into(),
    )))));
    assert!(list.accepts(&Value::List(vec![])));
    assert!(list.accepts(&Value::List(vec![Value::Int(1.into())])));
    assert!(!list.accepts(&Value::List(vec![Value::Bool(true)])));
    let record = ty(TypeKind::Record {
        name: "Row".into(),
        fields: vec![("v".into(), list)],
    });
    assert!(!record.accepts(&Value::Record(BTreeMap::new())));
    assert!(record.field("missing").is_none());
}

#[test]
fn canonical_json_utf8_and_inclusive_budget_laws() {
    for text in ["", "한글😀", "a\n\r\t\0\u{8}\u{c}\"\\", "é\u{301}", "𐐀"] {
        for count in [0, 1, 15, 16, 17, 255, 256, 257] {
            let value = ValueData::Object(BTreeMap::from([
                ("s".into(), ValueData::String(text.repeat(count))),
                ("n".into(), ValueData::Number((count as i64).into())),
                (
                    "v".into(),
                    ValueData::Array(vec![ValueData::Null, ValueData::Bool(true)]),
                ),
            ]));
            let bytes = canonical_json(&value).unwrap();
            let limit = JsonLimits {
                max_bytes: bytes.len(),
                max_depth: 8,
                max_nodes: 16,
            };
            assert_eq!(parse_json_with_limits(&bytes, limit).unwrap(), value);
            assert!(
                parse_json_with_limits(
                    &bytes,
                    JsonLimits {
                        max_bytes: bytes.len() - 1,
                        ..limit
                    }
                )
                .is_err()
            );
        }
    }
}
