"""PYH-S09: recursive closed values and Decimal-only integer division."""
from __future__ import annotations

import asyncio
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal, localcontext, ROUND_HALF_EVEN
from enum import IntEnum
import importlib.util
from io import StringIO
import json
from pathlib import Path
import sys
from types import MappingProxyType
from unittest.mock import patch

import pytest

from tests import test_python_hardening_s03 as recorder_models
from nsl.audit import InMemoryAuditSink
from nsl.core import (
    BOOL, DATE, DATETIME, DECIMAL, INT, STRING, YEAR, Completeness, DataClassification,
    ExecutionStatus, Money, Presence, TypeRef, ValueEnvelope, domain, encode_value, enum_type,
    list_type, money_type, record_type, value_conforms_to_type,
)
from nsl.diagnostics import DiagnosticCode
from nsl.ir import (
    BinaryExpr, ContextSpec, EmitStatement, ForeachStatement, InputSpec, LiteralExpr,
    NsoCodec, OutputField, SymbolRefExpr, SymbolSpec,
)
from nsl.replay import RecordingToolExecutor
from nsl.runtime import ExpressionEvaluationError, RuntimeContractError, RuntimeEngine
from nsl.runtime_models import ExecutionContext, ExecutionRequest
from nsl.security import ExecutionPrincipal, PrincipalVerification
from nsl.tools import MockToolExecutor, ToolContractCatalog, ToolExecutionError
from nsl import tools as tools_module

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'rust/crates/nsl-runtime/tests/fixtures'


def load_reference(script, name):
    spec = importlib.util.spec_from_file_location(name, FIXTURES / script)
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, 'argv', [str(FIXTURES / script), str(ROOT), 'normal']), patch.object(sys, 'path', list(sys.path)):
        spec.loader.exec_module(module)
    return module


E = load_reference('generate_expressions.py', 'pyh09_expression_reference')
G = load_reference('generate_statements.py', 'pyh09_statement_reference')
R = load_reference('generate_runtime_gate.py', 'pyh09_runtime_reference')


def fixture_rows(name):
    return [line.split('\t') for line in (FIXTURES / name).read_text().splitlines()[1:]]


EXPRESSION_ROWS = fixture_rows('expressions-oracle.tsv')
DIVISION_ROWS = fixture_rows('expression-division-exceptions.tsv')
STATEMENT_ROWS = fixture_rows('statements-oracle.tsv')
TYPE_ROWS = fixture_rows('statements-type-exceptions.tsv')

# Independently reviewed value IDs whose original injected envelope contradicts
# its type. This catalog does not call the production conformance predicate.
BAD_VALUES = {
    'Int': {'unicode'},
    'Record': {'record_null', 'record_empty', 'record_other'},
    'ListInt': {'zero', 'one', 'null', 'empty', 'unicode', 'record', 'record_empty',
                'false', 'true', 'dz', 'dp', 'usd', 'list_true'},
    'ListRecord': {'records_bad', 'records_wrong'},
    'ListListInt': {'nested_bool'},
    'ListUSD': {'money_mixed', 'money_wrong'},
    'USD': {'eur', 'null', 'false', 'one', 'unicode', 'dp', 'date0', 'utc', 'ints', 'record'},
}


def first_invalid_node(program, bindings):
    bound = {parts[1]: (parts[2], parts[3]) for parts in
             [s.split(',') for s in ([] if bindings == '-' else bindings.split(';'))]}
    for token in program.split(';'):
        parts = token.split(',')
        if parts[0] == 'S':
            if parts[1] not in bound:
                return None  # Existing missing-binding error wins.
            value_id, declared = bound[parts[1]]
            if declared != parts[-2]:
                return None  # Existing envelope metadata mismatch wins.
            if value_id in BAD_VALUES.get(declared, set()):
                return parts[-1]
    return None


@pytest.mark.parametrize('row', EXPRESSION_ROWS)
def test_oracle_expression_bytes_and_reviewed_recursive_rejections(row):
    mode, program, bindings, clock, collection, expected = row
    actual = asyncio.run(E.observe(mode, program, bindings, clock, int(collection)))
    node = first_invalid_node(program, bindings)
    if node is None:
        assert actual == json.loads(bytes.fromhex(expected))
    else:
        assert actual[0] == ['ExpressionEvaluationError', f'expression type mismatch at {node}', node, 'EXPRESSION_TYPE_MISMATCH']
        assert actual[2][:3] == [0, 0, 0]
        assert actual[-1] is None


def test_reviewed_expression_exception_catalog_is_exactly_116_rows():
    assert sum(first_invalid_node(row[1], row[2]) is not None for row in EXPRESSION_ROWS) == 116


@pytest.mark.parametrize('row', DIVISION_ROWS)
def test_all_24_oracle_integer_division_declarations_reject_without_float(row):
    mode, program, bindings, clock, collection, expected = row
    result = asyncio.run(E.observe(mode, program, bindings, clock, int(collection)))
    assert result == [
        ['ExpressionEvaluationError', 'expression type mismatch at divide', 'divide', 'EXPRESSION_TYPE_MISMATCH'],
        'COMPLETE', [0, 0, 0, 0], 6, None,
    ]


def test_full_read_and_prewrite_runtime_gate_remains_byte_identical_to_oracle():
    out = StringIO()
    with patch.object(sys, 'argv', [str(FIXTURES / 'generate_runtime_gate.py'), str(ROOT), 'normal']), redirect_stdout(out):
        asyncio.run(R.main())
    assert out.getvalue() == (FIXTURES / 'runtime-gate-oracle.tsv').read_text()


def observe_statements(fn):
    out = StringIO()
    with redirect_stdout(out):
        asyncio.run(fn())
    return [line.split('\t') for line in out.getvalue().splitlines()]


def test_all_306_statement_observations_preserve_normal_results_and_scalar_priority():
    rows = observe_statements(G.normal)
    assert len(rows) == 306
    changed = 0
    for current, original in zip(rows, STATEMENT_ROWS, strict=True):
        assert current[:-1] == original[:-1]
        actual, prior = json.loads(bytes.fromhex(current[-1])), json.loads(bytes.fromhex(original[-1]))
        if current[0] != 'scalar-type' or prior[0][0] != 'RuntimeContractError':
            assert actual == prior
        else:
            changed += 1
            assert actual[0][:4] == ['ExpressionEvaluationError', 'expression type mismatch at source-ref', 'source-ref', 'EXPRESSION_TYPE_MISMATCH']
            assert actual[1:] == prior[1:]
    assert changed == 3


def test_all_68_statement_type_exceptions_reject_before_body_and_row_append():
    rows = observe_statements(G.types)
    assert len(rows) == 68
    for current, original in zip(rows, TYPE_ROWS, strict=True):
        assert current[:-1] == original[:-1]
        actual = json.loads(bytes.fromhex(current[-1]))
        assert actual[0][0] == 'ExpressionEvaluationError' and actual[0][3] == 'EXPRESSION_TYPE_MISMATCH'
        assert actual[0][2] in {'source-ref', 'foreach'}
        assert actual[1:3] == [[], []]  # No EMIT or CHECK from the body.
        assert actual[4][:3] == [0, 0, 0]
        assert actual[5:7] == [0, 1]  # foreach depth and root frame restored.
        assert actual[-1] == []  # No body provider request.


VALID_VALUES = [
    (True, BOOL), (False, BOOL), (0, INT), (-1, INT), (10**100, INT), (0, YEAR),
    ('', STRING), ('가😀', STRING), ('ID-1', domain('Id')), ('A', enum_type('E', 'A', 'B')),
    (date(2026, 12, 16), DATE), (datetime(2026, 12, 16), DATETIME),
    (Decimal('0'), DECIMAL), (Decimal('-0.000'), DECIMAL), (Decimal('1.2300'), DECIMAL),
    (Money(Decimal('-0.000'), 'USD'), money_type('USD')), ([], list_type(INT)),
    ([0, 1, -1], list_type(INT)), ({}, record_type('Empty')),
    ({'a': 1}, record_type('R', a=INT)),
    ({'b': 'A', 'a': [1, 2]}, record_type('R', a=list_type(INT), b=STRING)),
    (MappingProxyType({'a': 1}), record_type('R', a=INT)),
]
INVALID_VALUES = [
    (None, INT), (True, INT), (False, YEAR), (1, BOOL), (1.0, INT), (1.0, DECIMAL),
    ('1', DECIMAL), ('2026-12-16', DATE), (datetime(2026, 12, 16), DATE),
    (date(2026, 12, 16), DATETIME), (7, STRING), (7, domain('Id')),
    ('C', enum_type('E', 'A', 'B')), (7, enum_type('E', 'A')),
    ((), list_type(INT)), ('abc', list_type(INT)), (7, list_type(INT)),
    ([True], list_type(INT)), ([0, 'x'], list_type(INT)),
    ({}, record_type('R', a=INT)), ({'a': 1, 'extra': 2}, record_type('R', a=INT)),
    ({'a': True}, record_type('R', a=INT)), ([1], record_type('R', a=INT)),
    ({'a': [1, False]}, record_type('R', a=list_type(INT))),
    ([[1], [True]], list_type(list_type(INT))),
    (Money(Decimal('1'), 'EUR'), money_type('USD')), (Decimal('1'), money_type('USD')),
    ([], TypeRef(kind='list')), ([], TypeRef(kind='list', item=object())),
    ({'a': 1}, TypeRef(kind='record', fields=(('a', INT), ('a', INT)))),
    ({'a': 1}, TypeRef(kind='record', fields=(('a', object()),))),
    (1, TypeRef(kind='primitive', name='Float')), (1, TypeRef(kind='unsupported')),
    (1, object()),
] + [(Decimal(text), DECIMAL) for text in ['NaN', 'sNaN', 'Infinity', '-Infinity']]


@pytest.mark.parametrize(('value', 'ty'), VALID_VALUES)
def test_shared_core_and_existing_tool_alias_accept_closed_values(value, ty):
    assert tools_module.value_conforms_to_type is value_conforms_to_type
    assert value_conforms_to_type(value, ty) is True


@pytest.mark.parametrize(('value', 'ty'), INVALID_VALUES)
def test_shared_core_rejects_wrong_shapes_and_values(value, ty):
    assert value_conforms_to_type(value, ty) is False


@pytest.mark.parametrize('size', [0, 1, 3, 4, 5, 1000])
def test_iterative_validator_handles_whole_collection_and_last_bad_element(size):
    ty = list_type(record_type('R', n=INT))
    data = [{'n': i} for i in range(size)]
    assert value_conforms_to_type(data, ty)
    if size:
        data[-1]['n'] = False
        assert not value_conforms_to_type(data, ty)


@pytest.mark.parametrize('depth', [0, 1, 15, 16, 17, 999, 1000, 1001])
def test_value_validation_has_no_new_depth_limit_or_python_recursion_dependency(depth):
    ty, value = INT, 7
    for _ in range(depth):
        ty, value = list_type(ty), [value]
    assert value_conforms_to_type(value, ty)


def test_cyclic_host_values_fail_but_shared_acyclic_subtrees_are_allowed():
    ty = TypeRef(kind='list')
    object.__setattr__(ty, 'item', ty)
    cyclic = []
    cyclic.append(cyclic)
    assert not value_conforms_to_type(cyclic, ty)
    row = {'a': [1, 2]}
    assert value_conforms_to_type([row, row], list_type(record_type('R', a=list_type(INT))))


def test_exact_integer_and_finite_decimal_rules_cannot_be_spoofed_by_subclasses():
    class HostInt(int):
        pass
    class HostEnum(IntEnum):
        ONE = 1
    class FakeFinite(Decimal):
        def is_finite(self):
            return True
    assert not value_conforms_to_type(HostInt(1), INT)
    assert not value_conforms_to_type(HostEnum.ONE, YEAR)
    assert value_conforms_to_type(FakeFinite('1.00'), DECIMAL)
    assert not value_conforms_to_type(FakeFinite('NaN'), DECIMAL)
    fake_money = Money(FakeFinite('NaN'), 'USD')
    assert not value_conforms_to_type(fake_money, money_type('USD'))
    object.__setattr__(fake_money, 'amount', 1)
    assert not value_conforms_to_type(fake_money, money_type('USD'))


PRINCIPAL = ExecutionPrincipal('tenant-a', 'subject-a', 'USER', frozenset(),
                               frozenset({'nsl:skill:execute'}), 'auth:reference', PrincipalVerification.VERIFIED)
EMPTY_CATALOG = ToolContractCatalog(())


def make_skill(version, ty, namespace='input', body='unused', limit=4):
    base = NsoCodec.decode((ROOT / f'compatibility/v0_2_1/nso/ir-{version}-canonical/expected.nso').read_bytes())
    ref = SymbolRefExpr('source-ref', 'source', ty)
    emit = EmitStatement('emit', (('value', LiteralExpr('constant', 7, INT)),))
    statements = (ForeachStatement('foreach', 'iterator', ref, limit, (emit,)),) if body == 'foreach' else (emit,)
    spec = InputSpec('source', 'items', ty, True, DataClassification.INTERNAL)
    context = ContextSpec('source', 'items', ty, ('nested', 'items'), DataClassification.INTERNAL)
    symbols = (SymbolSpec('source', 'items', namespace.upper(), ty, DataClassification.INTERNAL),)
    if body == 'foreach':
        symbols += (SymbolSpec('iterator', 'item', 'ITERATOR', INT, DataClassification.INTERNAL),)
    skill = replace(base, required_tools=(), inputs=(spec,) if namespace == 'input' else (),
                    contexts=(context,) if namespace == 'context' else (), symbols=symbols,
                    outputs=(OutputField('value', INT, DataClassification.INTERNAL),), body=statements,
                    limits=replace(base.limits, tool_calls=1, loop_iterations=limit, emitted_rows=limit,
                                   collection_size=limit, duration_ms=60000),
                    analysis=replace(base.analysis, max_tool_calls=0, max_loop_iterations=limit if body == 'foreach' else 0,
                                     max_emit_records=limit if body == 'foreach' else 1)).with_computed_hash()
    return NsoCodec.decode(NsoCodec.encode(skill))


def request_for(value, namespace):
    return ExecutionRequest('exec-type-validation', {'items': value} if namespace == 'input' else {},
                            {'nested': {'items': value}} if namespace == 'context' else {}, PRINCIPAL)


UNUSED_INVALID = [
    ('not-a-list', list_type(INT)), ([True], list_type(INT)),
    ([{'n': False}], list_type(record_type('R', n=INT))),
    ({'n': 7, 'extra': 0}, record_type('R', n=INT)), ({}, record_type('R', n=INT)),
    ({'n': None}, record_type('R', n=INT)), ([[1], [False]], list_type(list_type(INT))),
    (Decimal('NaN'), DECIMAL), (Decimal('Infinity'), DECIMAL), (True, INT),
    (Money(Decimal('1'), 'EUR'), money_type('USD')),
]


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize('namespace', ['input', 'context'])
@pytest.mark.parametrize(('value', 'ty'), UNUSED_INVALID)
def test_unused_declared_input_and_context_fail_before_body_and_snapshot(version, namespace, value, ty):
    skill, req = make_skill(version, ty, namespace), request_for(value, namespace)
    engine = RuntimeEngine(EMPTY_CATALOG)
    with pytest.raises(RuntimeContractError, match='runtime type mismatch for items'):
        engine.validate_execution_request(skill, req)
    provider, audit, store = MockToolExecutor(EMPTY_CATALOG, {}), InMemoryAuditSink(), recorder_models.Store()
    result = asyncio.run(engine.execute(skill, req, provider, audit, snapshot_store=store))
    assert result.status is ExecutionStatus.FAILED
    assert result.error.code == DiagnosticCode.RUNTIME_EVALUATION
    assert result.error.message == 'runtime type mismatch for items'
    assert result.outputs == ()
    assert result.resources.loop_iterations == result.resources.emitted_rows == provider.call_count == 0
    assert store.puts == []
    assert not any(event.event_type == 'EXECUTION_STARTED' for event in audit.events)


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize('namespace', ['input', 'context'])
@pytest.mark.parametrize('size', [0, 1, 3, 4, 5])
def test_existing_root_collection_limit_is_preserved_at_boundaries(version, namespace, size):
    skill = make_skill(version, list_type(INT), namespace)
    result = asyncio.run(RuntimeEngine(EMPTY_CATALOG).execute(skill, request_for(list(range(size)), namespace),
                         MockToolExecutor(EMPTY_CATALOG, {}), InMemoryAuditSink()))
    if size <= 4:
        assert result.status is ExecutionStatus.COMPLETED and len(result.outputs) == 1
    else:
        assert result.status is ExecutionStatus.LIMIT_EXCEEDED and result.outputs == ()
    assert result.resources.max_collection_size_seen == size


def test_over_limit_root_list_does_not_scan_items_or_invoke_a_provider(monkeypatch):
    import nsl.runtime as runtime_module
    def unexpected_scan(*args):
        raise AssertionError('over-limit values must not be scanned')
    req = request_for(list(range(5)), 'input')
    monkeypatch.setattr(runtime_module, 'value_conforms_to_type', unexpected_scan)
    result = asyncio.run(RuntimeEngine(EMPTY_CATALOG).execute(make_skill('1-0', list_type(INT)), req,
                         MockToolExecutor(EMPTY_CATALOG, {}), InMemoryAuditSink()))
    assert result.status is ExecutionStatus.LIMIT_EXCEEDED and result.outputs == ()


@pytest.mark.parametrize('text', ['NaN', 'sNaN', 'Infinity', '-Infinity'])
def test_nonfinite_read_result_is_rejected_before_snapshot_and_call_record(text):
    c = recorder_models.contract(DECIMAL)
    provider = recorder_models.Provider(recorder_models.envelope(c, Decimal(text)))
    store = recorder_models.Store()
    recorder = RecordingToolExecutor(provider, store, recorder_models.POLICY, catalog=ToolContractCatalog((c,)))
    with pytest.raises(ToolExecutionError) as caught:
        asyncio.run(recorder.execute(recorder_models.request(c)))
    assert caught.value.code == 'OUTPUT_CONTRACT_VIOLATION'
    assert provider.count == 1 and store.puts == [] and recorder.calls == []


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize('declared', [INT, STRING, BOOL, money_type('USD'), list_type(INT)])
@pytest.mark.parametrize('denominator', [0, 1, 2, -1])
def test_nso_admitted_wrong_integer_division_declaration_has_existing_typed_error(version, declared, denominator):
    base = make_skill(version, INT)
    expression = BinaryExpr('divide', 'DIV', LiteralExpr('left', 1, INT), LiteralExpr('right', denominator, INT), declared)
    from nsl.ir import LetStatement
    skill = replace(base, inputs=(), symbols=(SymbolSpec('answer', 'answer', 'VARIABLE', declared, DataClassification.PUBLIC),),
                    body=(LetStatement('let-answer', 'answer', expression),)).with_computed_hash()
    admitted = NsoCodec.decode(NsoCodec.encode(skill))
    result = asyncio.run(RuntimeEngine(EMPTY_CATALOG).execute(admitted, ExecutionRequest('division', {}, {}, PRINCIPAL),
                         MockToolExecutor(EMPTY_CATALOG, {}), InMemoryAuditSink()))
    assert result.status is ExecutionStatus.FAILED and result.outputs == ()
    assert result.error.code == DiagnosticCode.RUNTIME_EVALUATION
    assert result.error.node_id == 'divide' and result.error.detail_code == 'EXPRESSION_TYPE_MISMATCH'


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize('denominator', [1, 2, 3, -1])
def test_valid_integer_division_keeps_decimal_precision_and_encoding(version, denominator):
    base = make_skill(version, INT)
    ctx = ExecutionContext(base, ExecutionRequest('decimal-division', {}, {}, PRINCIPAL))
    expression = BinaryExpr('divide', 'DIV', LiteralExpr('left', 1, INT), LiteralExpr('right', denominator, INT), DECIMAL)
    with localcontext() as context:
        context.prec, context.rounding = 28, ROUND_HALF_EVEN
        result = asyncio.run(RuntimeEngine(EMPTY_CATALOG)._evaluate(ctx, expression, None))
        expected = Decimal(1) / Decimal(denominator)
        assert type(result.value) is Decimal and result.value == expected
        assert encode_value(result.value) == {'$type': 'Decimal', 'value': format(expected, 'f')}


@pytest.mark.parametrize('version', ['1-0', '1-1'])
@pytest.mark.parametrize(('value', 'ty'), [(7, INT), ('abc', STRING)])
def test_foreach_requires_list_metadata_even_when_scalar_value_conforms(version, value, ty):
    skill = make_skill(version, ty, body='foreach')
    provider = MockToolExecutor(EMPTY_CATALOG, {})
    result = asyncio.run(RuntimeEngine(EMPTY_CATALOG).execute(skill, request_for(value, 'input'), provider, InMemoryAuditSink()))
    assert result.status is ExecutionStatus.FAILED and result.outputs == ()
    assert result.error.node_id == 'foreach' and result.error.detail_code == 'EXPRESSION_TYPE_MISMATCH'
    assert result.resources.loop_iterations == provider.call_count == 0


@pytest.mark.parametrize('statement_kind', ['foreach', 'emit'])
def test_statement_boundaries_do_not_trust_a_replaced_expression_evaluator(statement_kind, monkeypatch):
    from nsl.runtime import _ExecutionServices
    ty = list_type(INT)
    base = make_skill('1-0', ty)
    if statement_kind == 'emit':
        base = replace(base, outputs=(OutputField('value', ty, DataClassification.INTERNAL),))
    ctx = ExecutionContext(base, request_for([], 'input'))
    engine = RuntimeEngine(EMPTY_CATALOG)
    async def invalid_value(*args, **kwargs):
        return ValueEnvelope.complete(['not-an-int'], ty)
    monkeypatch.setattr(engine, '_evaluate', invalid_value)
    ref = SymbolRefExpr('source-ref', 'source', ty)
    if statement_kind == 'foreach':
        statement = ForeachStatement('foreach', 'iterator', ref, 4, ())
        with pytest.raises(ExpressionEvaluationError) as caught:
            asyncio.run(engine._execute_foreach(ctx, statement, None, _ExecutionServices()))
        assert caught.value.node_id == 'foreach' and caught.value.detail_code == 'EXPRESSION_TYPE_MISMATCH'
    else:
        statement = EmitStatement('emit', (('value', ref),))
        with pytest.raises(RuntimeContractError, match='runtime type mismatch for output value'):
            asyncio.run(engine._execute_emit(ctx, statement, None, _ExecutionServices()))
    assert ctx.outputs == [] and ctx.resources.emitted_rows == ctx.resources.loop_iterations == 0
    assert ctx.foreach_depth == 0 and len(ctx.frames) == 1


def test_well_typed_mixed_currency_operation_keeps_existing_money_error():
    from nsl.core import CurrencyMismatchError
    ctx = ExecutionContext(make_skill('1-0', INT), ExecutionRequest('currency', {}, {}, PRINCIPAL))
    expr = BinaryExpr('currency', 'ADD', LiteralExpr('left', Money(Decimal('1'), 'USD'), money_type('USD')),
                      LiteralExpr('right', Money(Decimal('1'), 'EUR'), money_type('EUR')), money_type('USD'))
    with pytest.raises(CurrencyMismatchError):
        asyncio.run(RuntimeEngine(EMPTY_CATALOG)._evaluate(ctx, expr, None))
