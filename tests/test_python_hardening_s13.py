"""PYH-S13: first READ Replay protocol failure dominates consumption/comparison."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import sys
from threading import Event
from unittest.mock import patch

import pytest

from nsl.audit import InMemoryAuditSink, InMemorySnapshotStore
from nsl.core import BOOL, INT, STRING, DataClassification, ValueEnvelope
from nsl.replay import (RecordingToolExecutor, ReplayToolExecutor,
                        replay_and_compare, replay_previous_execution)
from nsl.tools import ToolContractCatalog
import nsl.replay as replay_module
import nsl.runtime as runtime_module
from tests import test_python_hardening_s03 as m
from tests.test_protected_snapshot_and_replay import recorded_replay

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'rust/crates/nsl-replay/tests/fixtures'


class Buffer(StringIO):
    def reconfigure(self, **kwargs):
        assert kwargs == {'encoding': 'utf-8', 'newline': '\n'}


def collect(name):
    """Separate maintenance bridge: never alter frozen generator/corpus bytes.

    S03 requires the actual recording catalog; S13 adds an optional replay catalog.
    Skip only S03 recording observations already tested by its dedicated suite.
    """
    path = FIXTURES / name
    source = path.read_text()
    if name == 'generate_r11_gate.py':
        assert source.count('RecordingToolExecutor(provider,store,POLICY)') == 1
        source = source.replace('RecordingToolExecutor(provider,store,POLICY)',
                                'RecordingToolExecutor(provider,store,POLICY,catalog=catalog)')
        assert source.count('def __init__(self,*args):super().__init__(*args);self.requests=[]') == 1
        source = source.replace('def __init__(self,*args):super().__init__(*args);self.requests=[]',
                                'def __init__(self,*args,**kwargs):super().__init__(*args,**kwargs);self.requests=[]')
    else:
        assert name == 'generate_replay.py'
        assert source.count('asyncio.run(recording());') == 1
        source = source.replace('asyncio.run(recording());', '')
        assert source.count('RecordingToolExecutor(Provider(r),store,policy)') == 1
        source = source.replace('RecordingToolExecutor(Provider(r),store,policy)',
                                'RecordingToolExecutor(Provider(r),store,policy,catalog=ToolContractCatalog((c,)))')
        assert source.count('RecordingToolExecutor(delegate,store,policy);engine=') == 1
        source = source.replace('RecordingToolExecutor(delegate,store,policy);engine=',
                                'RecordingToolExecutor(delegate,store,policy,catalog=catalog);engine=')
    out = Buffer()
    with (patch.object(sys, 'argv', [str(path), str(ROOT)]),
          patch.object(sys, 'path', list(sys.path)), redirect_stdout(out),
          patch.object(replay_module, 'ReplayToolExecutor', ReplayToolExecutor),
          patch.object(runtime_module, 'AuditRecorder', runtime_module.AuditRecorder)):
        exec(compile(source, str(path) + ' [PYH-S13 separate maintenance collector]', 'exec'),
             {'__name__': '__main__'})
    return [json.loads(line) for line in out.getvalue().splitlines()]


GATE_ORACLE = [json.loads(s) for s in (FIXTURES/'r11-gate-oracle.jsonl').read_text().splitlines()]
GATE_CURRENT = collect('generate_r11_gate.py')
READ_ORACLE = [r for r in m.ROWS if r['kind'] not in {'record', 'approved-record-rejection'}]
READ_CURRENT = collect('generate_replay.py')


@pytest.mark.parametrize('index', range(49))
def test_fixed_oracle_gate_rejects_protocol_failures_without_false_matches(index):
    original, actual = GATE_ORACLE[index], GATE_CURRENT[index]
    assert len(GATE_CURRENT) == len(GATE_ORACLE) == 49
    assert actual['live_write_provider_calls'] == 0
    if original.get('rust_rejection') is None:
        assert actual == original  # normal, valid business failure, semantic difference, WRITE
    else:
        assert actual['oracle_report'] is None
        assert actual['oracle_error']['class'] == 'RuntimeError'
        assert original['rust_rejection']['path'] in actual['oracle_error']['message']
        allowed = {'oracle_report', 'oracle_error', 'replay_results', 'replay_audit'}
        assert {k:v for k,v in actual.items() if k not in allowed} == {k:v for k,v in original.items() if k not in allowed}
        if original['mode'].startswith('result-'):
            assert actual['replay_results'] == []
        else:
            assert actual['replay_results'] == original['replay_results']
            assert actual['replay_audit'] == original['replay_audit']


@pytest.mark.parametrize('index', range(39))
def test_existing_read_corpus_only_nine_failed_replays_change_completion(index):
    original, actual = READ_ORACLE[index], READ_CURRENT[index]
    assert len(READ_ORACLE) == len(READ_CURRENT) == 39
    changed = {'tool', 'version', 'arguments', 'extra', 'tenant', 'unverified', 'scope', 'expiry', 'malformed'}
    if original['kind'] == 'replay' and original['name'] in changed:
        assert actual == {**original, 'expected': {**original['expected'], 'error':'RuntimeError', 'consumed':False}}
    else:
        assert actual == original


class Store(InMemorySnapshotStore):
    def __init__(self):
        super().__init__(lambda: m.NOW)
        self.reads = 0
        self.callback = None
        self.error = None
        self.value = None

    def get(self, reference, principal):
        self.reads += 1
        if self.callback is not None:
            self.callback()
        if self.error is not None:
            raise self.error
        if self.value is not None:
            return self.value
        return super().get(reference, principal)


def fixture(count=1, *, catalog=True):
    c = m.contract()
    store = Store()
    recorder = RecordingToolExecutor(m.Provider(m.envelope(c)), store, m.POLICY,
                                     catalog=ToolContractCatalog((c,)))
    req = m.request(c)
    for _ in range(count):
        asyncio.run(recorder.execute(req))
    calls = tuple(recorder.calls)
    executor = ReplayToolExecutor(calls, store, catalog=ToolContractCatalog((c,)) if catalog else None)
    return c, req, store, executor


def rejected(executor, request, path):
    with pytest.raises(RuntimeError) as first:
        asyncio.run(executor.execute(request))
    assert str(first.value) == 'replay protocol failure at ' + path
    state = executor.index, executor.snapshots.reads
    for _ in range(2):
        with pytest.raises(RuntimeError) as again:
            asyncio.run(executor.execute(request))
        assert again.value is first.value
        with pytest.raises(RuntimeError) as consumed:
            executor.assert_consumed()
        assert consumed.value is first.value
    assert (executor.index, executor.snapshots.reads) == state
    assert first.value.__cause__ is None and first.value.__suppress_context__
    assert not hasattr(first.value, 'code')
    return first.value


@pytest.mark.parametrize('count', [0, 1, 2, 63, 64, 65])
def test_empty_single_and_large_sequences_and_recoverable_completion_probe(count):
    _, req, store, exe = fixture(count)
    if count:
        with pytest.raises(RuntimeError, match=r'at \$\.calls$'):
            exe.assert_consumed()
    for i in range(count):
        result = asyncio.run(exe.execute(replace(req, invocation_id=f'replay-{i}')))
        assert result.invocation_id == f'replay-{i}'
        assert result.snapshot_ref == exe.calls[i].result_ref.snapshot_id
    exe.assert_consumed()
    assert exe.call_count == store.reads == exe.index == count
    rejected(exe, req, f'$.calls[{count}]')
    assert exe.call_count == count + 3


@pytest.mark.parametrize('mode,path', [
    ('tool', '.tool_id'), ('version', '.tool_version'), ('arguments', '.arguments'),
    ('unhashable', '.arguments'), ('request', '.request'), ('contract', '.contract'),
    ('contract-arguments', '.contract'), ('catalog-error', '.contract'),
    ('catalog-object', '.contract'), ('catalog-tool', '.contract'),
    ('catalog-version', '.contract'), ('catalog-capability', '.contract'),
])
def test_invocation_and_current_contract_fail_before_snapshot_read(mode, path):
    c, req, store, exe = fixture(2)
    if mode == 'tool': req = replace(req, tool_id='OTHER')
    if mode == 'version': req = replace(req, tool_version='2.0.0')
    if mode == 'arguments': req = replace(req, arguments={'x':ValueEnvelope.complete(2, INT)})
    if mode == 'unhashable': req = replace(req, arguments={'x':object()})
    if mode == 'request': req = object()
    if mode == 'contract': req = replace(req, contract_hash='sha256:'+'0'*64)
    if mode == 'contract-arguments': req = replace(req, arguments={'x':ValueEnvelope.complete(1, BOOL)})
    if mode.startswith('catalog-'):
        class Catalog:
            def resolve(self, *args):
                if mode == 'catalog-error': raise ValueError('token=secret')
                if mode == 'catalog-object': return object()
                if mode == 'catalog-tool': return replace(c, tool_id='OTHER')
                if mode == 'catalog-version': return replace(c, version='2.0.0')
                return replace(c, capability='CUSTOM')
        exe._catalog = Catalog()
    rejected(exe, req, '$.calls[0]'+path)
    assert store.reads == 0 and exe.index == 1 and exe.call_count == 3


@pytest.mark.parametrize('error,path', [
    (KeyError('secret'), '.snapshot.reference.snapshot_id'),
    (PermissionError('token=secret'), '.snapshot'), (ValueError('secret'), '.snapshot'),
])
def test_snapshot_backend_failure_retains_safe_first_error_without_retry(error, path):
    _, req, store, exe = fixture(2)
    store.error = error
    failure = rejected(exe, req, '$.calls[0]'+path)
    assert store.reads == 1 and 'secret' not in str(failure)


@pytest.mark.parametrize('mode,path', [
    ('object', '.result'), ('tool_id', '.result.tool_id'), ('tool_version', '.result.tool_version'),
    ('presence', '.result.value'), ('completeness', '.result.value'), ('type_info', '.result.value'),
    ('classification-shape', '.result.value'), ('value', '.result.value'),
    ('classification', '.result.contract'), ('contract-type', '.result.contract'),
    ('result_hash', '.result.result_hash'),
])
def test_malformed_or_inconsistent_result_is_latched_before_runtime_projection(mode, path):
    c, req, store, exe = fixture(2)
    result = m.envelope(c)
    changes = {'tool_id':'OTHER', 'tool_version':'2.0.0', 'presence':'PRESENT',
               'completeness':'COMPLETE', 'type_info':'Int', 'classification-shape':'INTERNAL',
               'value':True, 'classification':DataClassification.PUBLIC,
               'result_hash':'sha256:'+'0'*64}
    if mode == 'object': store.value = {'malformed': True}
    elif mode == 'contract-type': store.value = replace(result, value='seven', type_info=STRING)
    else:
        field = 'classification' if mode == 'classification-shape' else mode
        store.value = replace(result, **{field:changes[mode]})
    rejected(exe, req, '$.calls[0]'+path)
    assert store.reads == 1


def test_standalone_without_catalog_still_checks_values_and_hashes():
    c, req, store, exe = fixture(catalog=False)
    assert asyncio.run(exe.execute(req)).value == 7
    exe.assert_consumed()
    exe = ReplayToolExecutor(exe.calls, store)
    store.value = replace(m.envelope(c), result_hash='wrong')
    rejected(exe, req, '$.calls[0].result.result_hash')


def test_store_callback_can_reenter_without_deadlock_or_overwriting_failure():
    _, req, store, exe = fixture()
    nested = []
    def callback():
        with pytest.raises(RuntimeError) as caught:
            asyncio.run(exe.execute(req))
        nested.append(caught.value)
    # Run the nested async call on another thread; no event loop reentrancy is needed.
    with ThreadPoolExecutor(max_workers=1) as pool:
        store.callback = lambda: pool.submit(callback).result(timeout=5)
        with pytest.raises(RuntimeError) as caught:
            asyncio.run(exe.execute(req))
    assert caught.value is nested[0]
    assert str(caught.value).endswith('$.calls[1]')
    assert store.reads == 1 and exe.index == 1 and exe.call_count == 2


def test_inflight_success_cannot_erase_a_concurrent_first_failure():
    _, req, store, exe = fixture(2)
    entered, release = Event(), Event()
    def callback():
        entered.set()
        assert release.wait(5)
    store.callback = callback
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(asyncio.run, exe.execute(req))
        assert entered.wait(5)
        with pytest.raises(RuntimeError) as first:
            asyncio.run(exe.execute(replace(req, tool_id='OTHER')))
        release.set()
        with pytest.raises(RuntimeError) as late:
            pending.result(timeout=5)
    assert late.value is first.value
    assert str(first.value).endswith('$.calls[1].tool_id')
    assert store.reads == 1 and exe.index == 2
    with pytest.raises(RuntimeError) as consumed:
        exe.assert_consumed()
    assert consumed.value is first.value


@pytest.mark.parametrize('terminal', ['return', 'raise'])
@pytest.mark.parametrize('compare', [False, True])
def test_facade_preserves_swallowed_first_protocol_error(recorded_replay, terminal, compare):
    f = recorded_replay
    observed = []
    class Runtime:
        tool_catalog = f['catalog']
        async def execute(self, skill, request, tools, *args):
            # Empty the recorded call stream only in this custom test runtime.
            tools.calls = ()
            c = m.contract()
            try: await tools.execute(m.request(c))
            except RuntimeError as error: observed.append(error)
            if terminal == 'raise': raise ValueError('unrelated later terminal error')
            return f['original']
    fn = replay_and_compare if compare else replay_previous_execution
    with pytest.raises(RuntimeError) as caught:
        asyncio.run(fn(f['bundle'], f['skill'], replay_execution_id='replay',
                      principal=f['principal'], policy=f['policy'], snapshots=f['snapshots'],
                      runtime=Runtime(), audit_sink=InMemoryAuditSink()))
    assert caught.value is observed[0]
    assert str(caught.value).endswith('$.calls[0]')


def test_unrelated_runtime_failure_and_cancellation_are_not_replaced_by_unconsumed(recorded_replay):
    f = recorded_replay
    for error in (ValueError('terminal'), asyncio.CancelledError()):
        class Runtime:
            async def execute(self, *args): raise error
        with pytest.raises(type(error)) as caught:
            asyncio.run(replay_previous_execution(f['bundle'], f['skill'], replay_execution_id='replay',
                principal=f['principal'], policy=f['policy'], snapshots=f['snapshots'],
                runtime=Runtime(), audit_sink=InMemoryAuditSink()))
        assert caught.value is error
