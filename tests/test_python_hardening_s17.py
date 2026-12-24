"""PYH-S17: numeric conversion errors retain source identity and public codes."""
from __future__ import annotations

from contextlib import redirect_stdout
from decimal import Decimal, InvalidOperation, ROUND_DOWN, localcontext
from io import StringIO
from pathlib import Path
import json
import runpy
import sys
from unittest.mock import patch

import pytest

from nsl import CompileError, NumericConversionError, NslCompiler
from nsl.cli import main
from nsl.diagnostics import DiagnosticCode, DiagnosticPhase, SourceLocation
from nsl.includes import MemoryIncludeResolver, SourceBundleBuilder
from nsl.source import SourceFile, SourcePosition, SourceSpan
from nsl.syntax import Lexer, Parser, ParseMode, TokenKind
import nsl.syntax as syntax

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'rust/crates/nsl-source/tests/fixtures'
VERSIONS = ['0.1', '0.2']
LIMITS = 'limits { tool_calls 1; loop_iterations 1; emitted_rows 1; collection_size 1; }'


def generated(name):
    script = FIXTURES / f'generate_{name}.py'
    output = StringIO()
    with patch.object(sys, 'argv', [str(script), str(ROOT)]), patch.object(sys, 'path', list(sys.path)), redirect_stdout(output):
        module = runpy.run_path(str(script))
        module['fixture'](ROOT) if name == 'lexer' else module['main']()
    return output.getvalue()


def cases(text):
    return [chunk.split('\n', 1) for chunk in text.rstrip('\n').split('\ncase\t')[1:]]


ORIGINAL = {n: cases((FIXTURES / f'{n}-oracle.tsv').read_text(encoding='utf-8')) for n in ['lexer', 'parser']}
CURRENT = {n: cases(generated(n)) for n in ORIGINAL}


@pytest.mark.parametrize('index', range(58))
def test_fixed_lexer_oracle_keeps_46_cases_and_twelve_explicit_code_changes(index):
    metadata, old = ORIGINAL['lexer'][index]
    actual_metadata, actual = CURRENT['lexer'][index]
    assert len(CURRENT['lexer']) == 58 and metadata == actual_metadata
    if not old.startswith('duration_error\t'):
        assert actual == old
        return
    label, mode, version, prefix, unit, count, tail, source_id = metadata.split('\t')
    decode = lambda s: '' if s == '-' else bytes.fromhex(s).decode()
    text = decode(prefix) + decode(unit) * int(count) + decode(tail)
    source = SourceFile.from_text('lexer/fixture.ns', text)
    assert source.source_id == source_id
    with pytest.raises(NumericConversionError) as caught:
        Lexer().tokenize_root(source) if mode == 'root' else Lexer().scan(source, version)
    error = caught.value
    pos = error.span.start
    assert actual == f'root_error\tNSL-E1010\t{pos.offset},{pos.line},{pos.column}'
    assert error.literal_kind is TokenKind.DURATION and error.span.source_id == source_id
    assert isinstance(error.__cause__, ValueError)
    assert label in {'bad_duration_digit', 'fatal_after_diagnostic', 'duration_4301',
                     'leading_zeros_4301', 'mixed_invalid_precedence', 'root_bad_duration'}


@pytest.mark.parametrize('index', range(122))
def test_fixed_parser_oracle_keeps_108_cases_and_fourteen_explicit_code_changes(index):
    metadata, old = ORIGINAL['parser'][index]
    actual_metadata, actual = CURRENT['parser'][index]
    assert len(CURRENT['parser']) == 122 and metadata == actual_metadata
    if not old.startswith('numeric\t'):
        assert actual == old
        return
    _, failure, source_id, start, end = old.split('\t')
    assert actual == f'diagnostic\tNSL-E1112\t{start}'
    label, mode, version, prefix, unit, count, tail, cap, recorded_id = metadata.split('\t')
    decode = lambda s: '' if s == '-' else bytes.fromhex(s).decode()
    source = SourceFile.from_text('parser/fixture.ns', decode(prefix) + decode(unit) * int(count) + decode(tail))
    tokens = Lexer().tokenize_root(source)
    with pytest.raises(NumericConversionError) as caught:
        Parser(tokens, source).parse(ParseMode(mode))
    error = caught.value
    assert recorded_id == source_id == error.span.source_id
    assert error.span == SourceSpan(source.source_id, SourcePosition(*map(int, start.split(','))), SourcePosition(*map(int, end.split(','))))
    assert isinstance(error.__cause__, InvalidOperation if failure == 'InvalidDecimal' else ValueError)
    assert label in {'superscript_int', 'superscript_decimal', 'superscript_foreach', 'superscript_limit',
                     'integer_4301', 'integer_4302', 'integer_nondecimal_precedence'}


def test_original_case_counts_and_exact_approved_difference_totals():
    assert {n: sum(a != b for a, b in zip(ORIGINAL[n], CURRENT[n], strict=True)) for n in ORIGINAL} == {'lexer': 12, 'parser': 14}


def position(text, offset):
    return SourcePosition(offset, text[:offset].count('\n') + 1, offset - text.rfind('\n', 0, offset))


def assert_error(error, source, start, literal, kind, phase):
    assert isinstance(error, (CompileError, ValueError))
    assert error.span == SourceSpan(source.source_id, position(source.text, start), position(source.text, start + len(literal)))
    assert source.text[error.span.start.offset:error.span.end.offset] == literal
    assert error.literal_kind is kind and error.diagnostic.phase is phase
    assert error.code == ('NSL-E1010' if phase is DiagnosticPhase.LEXER else 'NSL-E1112')
    assert error.location == SourceLocation(error.span.start.line, error.span.start.column)
    assert error.public_message == f'cannot convert {kind.value.lower()} literal'
    assert 'invalid literal for int()' not in str(error) and 'Exceeds the limit' not in str(error)


@pytest.mark.parametrize('version', VERSIONS)
@pytest.mark.parametrize('unit', ['ms', 's', 'm'])
@pytest.mark.parametrize('digits', ['²', '①', '³', '፩', '9' * 4301, '0' * 4301, '９' * 4301])
@pytest.mark.parametrize('method', ['scan', 'tokenize'])
def test_duration_conversion_preserves_entire_multiline_unicode_literal_span(version, unit, digits, method):
    prefix = '// 한😀e\u0301\r\n  '
    literal = digits + unit
    source = SourceFile.from_text('numeric/duration.ns', prefix + literal + ' write')
    with pytest.raises(NumericConversionError) as caught:
        getattr(Lexer(), method)(source, version)
    assert_error(caught.value, source, len(prefix), literal, TokenKind.DURATION, DiagnosticPhase.LEXER)


@pytest.mark.parametrize('version', VERSIONS)
@pytest.mark.parametrize('digit', ['9', '９', '٩'])
@pytest.mark.parametrize('count', [1, 4299, 4300])
@pytest.mark.parametrize('unit,multiplier', [('ms', 1), ('s', 1000), ('m', 60000)])
def test_duration_exact_values_at_integer_boundary_allow_expanded_milliseconds(version, digit, count, unit, multiplier):
    literal = digit * count + unit
    token, end = Lexer().tokenize(literal, version)
    assert token.kind is TokenKind.DURATION and token.lexeme == literal
    assert token.value == (10 ** count - 1) * multiplier
    assert token.span.end.offset == len(literal) and end.kind is TokenKind.EOF


def skill(version, body):
    return f'// 소스😀\r\nlanguage NSL "{version}";\r\nskill NUM.TEST {{ version "1"; risk READ_ONLY; {LIMITS}\n' + body + '\n}'


def parse(text, version='0.1', mode=ParseMode.ROOT_SKILL):
    source = SourceFile.from_text('numeric/parser.ns', text)
    tokens = Lexer().tokenize_root(source) if mode is ParseMode.ROOT_SKILL else Lexer().tokenize(source, version)
    return Parser(tokens, source).parse(mode)


@pytest.mark.parametrize('version', VERSIONS)
@pytest.mark.parametrize('literal', ['²', '①', '9' * 4301, '0' * 4301, '９' * 4301, '9' * 4301 + '²', '1.²', '².٣'])
@pytest.mark.parametrize('context', ['expression', 'limit', 'foreach', 'fragment'])
def test_parser_numeric_sites_preserve_original_span_and_kind(version, literal, context):
    decimal = '.' in literal
    if decimal and context != 'expression':
        # These are token-kind errors, preceding conversion as in the Oracle.
        expected = DiagnosticCode.PAR_EXPECTED_TOKEN_KIND
    else:
        expected = DiagnosticCode.PAR_INVALID_NUMERIC_LITERAL
    before, after = {
        'expression': ('let value = ', ';'),
        'limit': ('limits { tool_calls ', '; }'),
        'foreach': ('foreach row in rows max ', ' {}'),
        'fragment': ('// 조각😀\r\nlimits { tool_calls ', '; }'),
    }[context]
    text = before + literal + after
    if context != 'fragment':
        text = skill(version, text)
    source = SourceFile.from_text('numeric/parser.ns', text)
    with pytest.raises(CompileError) as caught:
        parse(text, version, ParseMode.INCLUDE_FRAGMENT if context == 'fragment' else ParseMode.ROOT_SKILL)
    error = caught.value
    assert error.code == expected
    if expected is DiagnosticCode.PAR_INVALID_NUMERIC_LITERAL:
        assert_error(error, source, text.index(literal), literal, TokenKind.DECIMAL if decimal else TokenKind.INTEGER, DiagnosticPhase.PARSER)


@pytest.mark.parametrize('trap', [True, False])
@pytest.mark.parametrize('literal', ['1.²', '².٣', '⑦.⑧'])
@pytest.mark.parametrize('source_mode', ['provided', 'none', 'unavailable_line'])
def test_decimal_failure_is_context_independent_and_parser_without_source_retains_span(trap, literal, source_mode):
    source = SourceFile.from_text('numeric/context.ns', '\n  ' + literal)
    tokens = Lexer().tokenize(source)
    context_source = {'provided': source, 'none': None,
                      'unavailable_line': SourceFile.from_text('numeric/empty.ns', '', source.source_id)}[source_mode]
    with localcontext() as context:
        context.traps[InvalidOperation] = trap
        context.prec = 2
        context.rounding = ROUND_DOWN
        with pytest.raises(NumericConversionError) as caught:
            Parser(tokens, context_source)._expression()
        assert context.traps[InvalidOperation] is trap and context.prec == 2 and context.rounding == ROUND_DOWN
    error = caught.value
    assert_error(error, source, 3, literal, TokenKind.DECIMAL, DiagnosticPhase.PARSER)
    assert isinstance(error.__cause__, InvalidOperation)
    if source_mode == 'provided':
        assert error.snippet == '  ' + literal and error.logical_path == source.logical_path
    else:
        assert error.snippet is None
        assert error.logical_path == (None if source_mode == 'none' else 'numeric/empty.ns')


@pytest.mark.parametrize('literal,expected', [('0', '0'), ('0001', '1'), ('١٢', '12'), ('０２', '2'), ('𑽑𑽒', '12'), ('١٢.٠١٠', '12.010'), ('1.000', '1.000'), ('9' * 4300, '9' * 4300), ('1.' + '9' * 4301, '1.' + '9' * 4301)])
def test_normal_integer_decimal_values_and_scale_do_not_depend_on_rounding_context(literal, expected):
    with localcontext() as context:
        context.prec = 1
        context.rounding = ROUND_DOWN
        value = Parser(Lexer().tokenize(literal))._expression().value
    assert format(value if isinstance(value, Decimal) else Decimal(value), 'f') == expected


@pytest.mark.parametrize('version', VERSIONS)
@pytest.mark.parametrize('body,code', [('', 'NSL-E1004'), ('@ ²s', 'NSL-E1010'), ('@ let x = ²;', 'NSL-E1003'), ('let = ²;', 'NSL-E1102'), ('limits { tool_calls 1; tool_calls ²; }', 'NSL-E1106'), ('foreach row in rows max 0 {}', 'NSL-E1108')])
def test_header_recovery_grammar_and_conversion_error_precedence_stays_stable(version, body, code):
    with pytest.raises(CompileError) as caught:
        parse(skill(version, body) if body else '', version)
    assert caught.value.code == code
    with pytest.raises(CompileError) as caught:
        parse('language NSL "0.3"; ²s', version)
    assert caught.value.code == 'NSL-E1006'


@pytest.mark.parametrize('body', ['let value = ²s;', 'let value = ²;', 'let value = 1.²;'])
@pytest.mark.parametrize('version', VERSIONS)
def test_cli_numeric_failures_are_safe_validation_errors_and_write_no_success_output(tmp_path, body, version):
    path = tmp_path / 'numeric.ns'
    path.write_text(skill(version, body), encoding='utf-8')
    stdout, stderr = StringIO(), StringIO()
    assert main(['parse', str(path)], stdout=stdout, stderr=stderr) == 4
    result = json.loads(stderr.getvalue())
    assert result['error']['code'] == ('NSL-E1010' if '²s' in body else 'NSL-E1112')
    assert not stdout.getvalue()
    assert 'invalid literal for int()' not in stderr.getvalue() and 'ConversionSyntax' not in stderr.getvalue()


@pytest.mark.parametrize('version', VERSIONS)
def test_compiler_and_include_propagate_numeric_errors_without_catalog_access(version):
    class NoCatalog:
        def __getattr__(self, name):
            pytest.fail('numeric error must precede Tool Contract access')
    with pytest.raises(NumericConversionError):
        NslCompiler(NoCatalog()).compile(SourceFile.from_text('numeric/main.ns', skill(version, 'let value = ²;')))
    root = SourceFile.from_text('numeric/main.ns', skill(version, 'include "part.ns";'))
    fragment = SourceFile.from_text('numeric/part.ns', '// 조각😀\nlimits { tool_calls ²; }')
    with pytest.raises(NumericConversionError) as caught:
        SourceBundleBuilder(MemoryIncludeResolver((fragment,))).build(root)
    assert caught.value.span.source_id == fragment.source_id
    assert caught.value.logical_path == fragment.logical_path


def test_numeric_error_redacts_message_context_and_path_without_rewriting_source_span():
    marker = 'synthetic-pyh17-value'
    source = SourceFile.from_text(f'numeric/token={marker}/case.ns', f'// token={marker}\nlet password = ²; // token={marker}')
    tokens = Lexer().tokenize(source)
    with pytest.raises(NumericConversionError) as caught:
        Parser(tokens, source)._statement()
    error = caught.value
    assert marker not in str(error) + repr(error) + error.logical_path + error.snippet
    assert '[REDACTED]' in error.snippet and '[REDACTED]' in error.logical_path
    assert error.span.source_id == source.source_id
    assert source.text[error.span.start.offset:error.span.end.offset] == '²'
    assert marker in source.text and marker in source.logical_path


@pytest.mark.parametrize('failure', [RuntimeError, MemoryError, TypeError])
def test_unrelated_decimal_dependency_failures_are_not_reclassified(failure):
    with patch.object(syntax, 'Decimal', side_effect=failure('synthetic dependency error')):
        with pytest.raises(failure, match='synthetic dependency error'):
            Parser(Lexer().tokenize('1.25'))._expression()


def test_empty_zero_and_unit_boundaries_keep_existing_semantics():
    assert len(Lexer().tokenize('')) == 1
    with pytest.raises(CompileError) as caught:
        Parser(Lexer().tokenize(''))._expression()
    assert caught.value.code == 'NSL-E1110'
    for unit in ['ms', 's', 'm']:
        assert Lexer().tokenize('0' + unit)[0].value == 0
    for text in ['1msX', '2s_', '3m2']:
        assert Lexer().tokenize(text)[0].kind is TokenKind.INTEGER

