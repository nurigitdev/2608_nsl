use super::*;
#[path = "../read_support/mod.rs"]
mod h;

#[test]
fn expression_machine_read_handoff_uses_the_same_clock_as_pure_expressions() {
    let fields = [
        "1-0",
        "L,seven,Int,z;L,one,Int,a;R,t0,z+a,5,Int,read0",
        "Int",
        "seven",
        "COMPLETE",
        "valid",
        "read",
        "0",
        "100",
        "10",
        "0",
        "valid",
    ];
    let catalog = h::catalog(&fields);
    let provider = h::Provider::new(&fields);
    let authorizer = h::Auth::default();
    let mut context = ExecutionContext::with_clock(
        h::skill(&fields),
        h::request("read"),
        super::support::Clock::default(),
    );
    let runtime = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .unwrap();
    let value = runtime
        .block_on(
            ReadEvaluator::new(&catalog, &provider, &authorizer, 100)
                .evaluate(&mut context, &parse(fields[1])),
        )
        .unwrap();
    assert_eq!(value.value(), &Value::Int(7.into()));
    assert_eq!(provider.requests.lock().unwrap().len(), 1);
}

#[test]
fn every_literal_kind_and_write_refusal_share_the_pure_expression_machine() {
    let currency: CurrencyCode = "USD".parse().unwrap();
    let money = Money::new("1.2500".parse().unwrap(), currency.clone());
    for (literal, kind, expected) in [
        (
            LiteralValue::Bool(true),
            TypeKind::Primitive("Bool".into()),
            Value::Bool(true),
        ),
        (
            LiteralValue::Int(7.into()),
            TypeKind::Primitive("Int".into()),
            Value::Int(7.into()),
        ),
        (
            LiteralValue::String("text".into()),
            TypeKind::Primitive("String".into()),
            Value::String("text".into()),
        ),
        (
            LiteralValue::Decimal("1.25".parse().unwrap()),
            TypeKind::Primitive("Decimal".into()),
            Value::Decimal("1.25".parse().unwrap()),
        ),
        (
            LiteralValue::Money(money.clone()),
            TypeKind::Money(currency),
            Value::Money(money),
        ),
    ] {
        let mut context = super::context();
        let expression = Expression {
            node_id: "literal".into(),
            type_info: TypeRef::new(kind).unwrap(),
            kind: ExpressionKind::Literal(literal),
        };
        assert_eq!(
            ExpressionEvaluator
                .evaluate(&mut context, &expression)
                .unwrap()
                .value(),
            &expected
        );
    }
    let mut context = super::context();
    let expression = Expression {
        node_id: "write-denied".into(),
        type_info: ty("Int"),
        kind: ExpressionKind::Write(WriteExpression {
            tool_ref: "write".into(),
            arguments: vec![],
            approval_ref: "approval".into(),
        }),
    };
    assert!(
        matches!(ExpressionEvaluator.evaluate(&mut context, &expression),
        Err(ExpressionRuntimeError::Unsupported { node_id }) if node_id == "write-denied")
    );
}
