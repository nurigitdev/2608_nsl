"""PYH-S14: whole process deadline, bounded cleanup and explicit pending ownership."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import UTC, datetime
from io import StringIO
import json
from pathlib import Path
from threading import Event, Thread
import time
from types import SimpleNamespace

import pytest

import nsl.process_isolation as m
import nsl.cli_isolation as cli
from tests import test_performance_reliability_certification as legacy

ROOT = Path(__file__).resolve().parents[1]
ORACLE = [json.loads(line) for line in (ROOT/'rust/crates/nsl-integration/tests/fixtures/process/oracle.jsonl').read_text().splitlines()]


def echo(payload):
    return payload


def delayed_exit(payload):
    Thread(target=time.sleep, args=(3,), daemon=False).start()
    return payload


def mark(payload):
    Path(payload.decode()).write_text('called')
    return b'called'


def slow(payload):
    time.sleep(3)
    return payload


def projection(result):
    return dict(status=result.status.value, payload_hex=None if result.payload is None else result.payload.hex(),
                exit_code=result.exit_code, error_code=result.error_code)


@pytest.mark.parametrize('row', [r for r in ORACLE if r['kind']=='frame'], ids=lambda r:r['name'])
def test_fixed_oracle_all_40_frame_projections_keep_original_bytes(row):
    boundary = m.ProcessIsolatedRuntime(echo, max_payload_bytes=3)
    frame = row['frame_hex']
    result = boundary._without_frame(row['exit_code']) if frame is None else boundary._from_frame(bytes.fromhex(frame), row['exit_code'])
    assert json.dumps(projection(result), sort_keys=True, separators=(',',':')).encode() == json.dumps(row['expected'],sort_keys=True,separators=(',',':')).encode()


@pytest.mark.parametrize('row', [r for r in ORACLE if r['kind']=='config'], ids=lambda r:r['name'])
def test_fixed_oracle_all_ten_configuration_boundaries_preserved(row):
    if row['expected_ok']:
        m.ProcessIsolatedRuntime(echo, **{row['field']:row['value']})
    else:
        with pytest.raises(ValueError): m.ProcessIsolatedRuntime(echo, **{row['field']:row['value']})


@pytest.mark.parametrize('value', [0, True, -1, 2_147_483_648, 1.0, None])
def test_cleanup_budget_invalid_boundaries_reject_before_any_start(value):
    with pytest.raises(ValueError, match='cleanup_timeout_ms'):
        m.ProcessIsolatedRuntime(echo, cleanup_timeout_ms=value)


@pytest.mark.parametrize('value', [1, 2, 2_147_483_646, 2_147_483_647])
def test_cleanup_budget_accepts_integer_boundaries(value):
    assert m.ProcessIsolatedRuntime(echo, cleanup_timeout_ms=value).cleanup_timeout_ms == value


def finish(handle):
    if handle is None: return
    for _ in range(3):
        observation = handle.finish(timeout_ms=2_000)
        if observation.resources_released: return observation
    pytest.fail('test resources were not released')


@pytest.mark.parametrize('name,target', [('completed',echo),('target',legacy.isolated_error),
    ('crashed',legacy.isolated_crash),('timeout',slow),('invalid',legacy.isolated_invalid_result),
    ('oversize',lambda:None)])
def test_fixed_oracle_six_actual_spawn_outcomes_and_confirmed_reaping(name,target):
    # Reuse the importable frozen target for oversize; local lambdas never cross spawn.
    if name=='oversize': target=oversize
    result=m.ProcessIsolatedRuntime(target,timeout_ms=50 if name=='timeout' else 5_000,max_payload_bytes=3).execute(b'abc')
    observed=projection(result)
    if name=='timeout':observed['exit_code']=None
    assert observed==next(r['expected'] for r in ORACLE if r['name']=='spawn-'+name)
    assert result.cleanup.child_started and result.cleanup.child_reaped and result.cleanup.resources_released
    assert result.cleanup_handle is None


def oversize(payload):
    return b'xxxx'


def test_actual_result_ready_before_late_child_exit_is_discarded_and_reaped():
    start=time.monotonic()
    result=m.ProcessIsolatedRuntime(delayed_exit, timeout_ms=1_500).execute(b'completed')
    assert result.status is m.IsolatedProcessStatus.TIMED_OUT
    assert result.payload is None and result.error_code=='ISOLATED_RUNTIME_TIMEOUT'
    assert result.cleanup.termination_attempted and result.cleanup.child_reaped
    assert result.cleanup.resources_released and result.cleanup_handle is None
    assert time.monotonic()-start < 2.9


@pytest.mark.parametrize('size',[0,1,m.MAX_ISOLATED_PAYLOAD_BYTES-1,m.MAX_ISOLATED_PAYLOAD_BYTES])
def test_actual_empty_single_and_eight_mib_input_output_transfer(size):
    payload=b'x'*size
    result=m.ProcessIsolatedRuntime(echo,timeout_ms=10_000).execute(payload)
    assert result.payload==payload and result.status is m.IsolatedProcessStatus.COMPLETED
    assert result.cleanup.is_complete and result.cleanup.child_reaped


class Endpoint:
    def __init__(self, frame=b'\x00abc'):
        self.frame=frame;self.error=None;self.close_error=False;self.closed=False
        self.gate=None;self.entered=Event();self.reads=0
        self.ready=True;self.poll_error=None;self.polls=0
    def poll(self, timeout):
        self.polls+=1
        if self.poll_error is not None:raise self.poll_error
        if not self.ready:time.sleep(min(timeout,0.003))
        return self.ready
    def recv_bytes(self, limit):
        assert limit==4
        self.reads+=1;self.entered.set()
        if self.gate is not None: assert self.gate.wait(5)
        if self.error is not None: raise self.error
        return self.frame
    def close(self):
        if self.close_error:raise OSError('token=SECRET close')
        self.closed=True


class Process:
    def __init__(self):
        self.exitcode=0;self.alive=False;self.errors=set();self.start_gate=None
        self.started=Event();self.closed=False;self.terminates=self.kills=self.starts=0
        self.ignore_term=False;self.ignore_kill=False
    def start(self):
        self.starts+=1;self.started.set()
        if self.start_gate is not None:assert self.start_gate.wait(5)
        if 'start' in self.errors:raise OSError('token=SECRET start')
    def is_alive(self):
        if 'state' in self.errors:raise OSError('SECRET state')
        return self.alive
    def join(self, timeout):
        if 'join' in self.errors:raise OSError('SECRET join')
        if self.alive:time.sleep(min(timeout,0.003))
    def terminate(self):
        self.terminates+=1
        if 'terminate' in self.errors:raise OSError('SECRET terminate')
        if not self.ignore_term:self.alive=False;self.exitcode=1
    def kill(self):
        self.kills+=1
        if 'kill' in self.errors:raise OSError('SECRET kill')
        if not self.ignore_kill:self.alive=False;self.exitcode=2
    def close(self):
        if 'close' in self.errors:raise OSError('SECRET process close')
        self.closed=True


class Context:
    def __init__(self, process, receiver, sender):
        self.process,self.receiver,self.sender=process,receiver,sender
    def Pipe(self, *, duplex):
        assert duplex is False
        return self.receiver,self.sender
    def Process(self, *, target,args):
        assert target is m._isolated_entry and len(args)==5
        assert type(args[4]) is int
        return self.process


def ports(monkeypatch):
    process,receiver,sender=Process(),Endpoint(),Endpoint()
    monkeypatch.setattr(m.multiprocessing,'get_context',lambda mode:Context(process,receiver,sender))
    return process,receiver,sender


@pytest.mark.parametrize('field,value,error', [
    ('recv',EOFError(),'PROTOCOL_ERROR'),('recv',OSError('SECRET'),'PROTOCOL_ERROR'),
    ('recv',ValueError('SECRET'),'PROTOCOL_ERROR'),('frame',b'x'*5,'PROTOCOL_ERROR'),
    ('frame',None,'PROTOCOL_ERROR'),('frame',b'\x01','TARGET_ERROR'),
    ('frame',b'\xff','PROTOCOL_ERROR'),('frame',b'','PROTOCOL_ERROR')])
def test_transport_and_frame_failures_preserve_codes_without_backend_text(monkeypatch,field,value,error):
    process,receiver,sender=ports(monkeypatch)
    if field=='recv':receiver.error=value
    else:receiver.frame=value
    result=m.ProcessIsolatedRuntime(echo,max_payload_bytes=3).execute(b'abc')
    assert result.status.value==error and result.payload is None
    assert result.cleanup.resources_released and receiver.closed and sender.closed and process.closed
    assert 'SECRET' not in repr(result)


@pytest.mark.parametrize('stage',['start','read','exit'])
def test_pending_start_partial_frame_and_exit_have_bounded_caller_and_owned_cleanup(monkeypatch,stage):
    process,receiver,sender=ports(monkeypatch);gate=Event()
    if stage=='start':process.start_gate=gate
    if stage=='read':receiver.gate=gate
    if stage=='exit':
        process.alive=True;process.exitcode=None;process.ignore_term=process.ignore_kill=True
    result=None
    try:
        start=time.monotonic()
        result=m.ProcessIsolatedRuntime(echo,timeout_ms=20,cleanup_timeout_ms=10,max_payload_bytes=3).execute(b'abc')
        assert time.monotonic()-start < 0.75
        assert result.status is m.IsolatedProcessStatus.TIMED_OUT and result.payload is None
        assert not result.cleanup.resources_released and result.cleanup_handle is not None
        assert result.cleanup_handle in m.pending_process_cleanups()
        assert not result.cleanup_handle.finish(timeout_ms=1).resources_released
        assert result.cleanup_handle in m.pending_process_cleanups()
        assert deepcopy(result).cleanup_handle is result.cleanup_handle
        assert repr(result.cleanup_handle)=='<ProcessCleanupHandle>'
        with pytest.raises(ValueError): result.cleanup_handle.finish(timeout_ms=0)
        assert process.starts<=1 and receiver.reads<=1
    finally:
        gate.set();process.alive=False;process.exitcode=0
        if result is not None:finish(result.cleanup_handle)
    assert process.closed and sender.closed and receiver.closed
    assert result.cleanup_handle not in m.pending_process_cleanups()
    assert result.cleanup_handle.observation.resources_released
    # The original immutable process observation remains TIMED_OUT, regardless of late cleanup.
    assert result.status is m.IsolatedProcessStatus.TIMED_OUT and process.starts==1


@pytest.mark.parametrize('operation,code',[('state','STATE'),('terminate','TERMINATE'),('kill','KILL'),
 ('join','REAP'),('close','PROCESS_CLOSE'),('sender','SENDER_CLOSE'),('receiver','RECEIVER_CLOSE')])
def test_cleanup_errors_are_sticky_safe_and_resources_can_be_finished_explicitly(monkeypatch,operation,code):
    process,receiver,sender=ports(monkeypatch)
    if operation in {'state','terminate','kill'}:
        process.alive=True;process.exitcode=None
        if operation=='kill':process.ignore_term=True
    if operation=='sender':sender.close_error=True
    elif operation=='receiver':receiver.close_error=True
    else:process.errors.add(operation)
    result=None
    try:
        result=m.ProcessIsolatedRuntime(echo,timeout_ms=20,cleanup_timeout_ms=20,max_payload_bytes=3).execute(b'abc')
        observed=result.cleanup
        if code not in observed.errors:
            # A bounded partial observation may precede the injected operation.
            # Explicit continuation must still retain its eventual fixed error.
            assert result.cleanup_handle is not None
            observed=result.cleanup_handle.finish(timeout_ms=2_000)
        assert code in observed.errors
        assert 'SECRET' not in repr(observed)
    finally:
        process.errors.clear();process.alive=False;process.exitcode=0
        sender.close_error=receiver.close_error=False
        if result is not None:finish(result.cleanup_handle)
    if result.cleanup_handle is not None:
        assert code in result.cleanup_handle.observation.errors
        assert not result.cleanup_handle.observation.is_complete
    assert process.starts==1


@pytest.mark.parametrize('failure',['context','process','thread'])
def test_predeadline_start_failure_preserves_existing_exception_and_cleanup(monkeypatch,failure):
    process,receiver,sender=ports(monkeypatch)
    if failure=='context':
        def fail(mode):raise OSError('SECRET context')
        monkeypatch.setattr(m.multiprocessing,'get_context',fail)
    elif failure=='process':process.errors.add('start')
    else:
        original=Thread.start
        def fail(thread):
            if thread.name=='nsl-isolated-exchange':raise RuntimeError('SECRET thread')
            original(thread)
        monkeypatch.setattr(Thread,'start',fail)
    with pytest.raises(m.ProcessIsolationError) as caught:
        m.ProcessIsolatedRuntime(echo,max_payload_bytes=3).execute(b'abc')
    assert str(caught.value)=='isolated Runtime process could not start'
    assert caught.value.cleanup.resources_released and caught.value.cleanup_handle is None
    assert caught.value.__suppress_context__


def test_cleanup_thread_failure_keeps_handle_and_safe_error_then_explicit_continuation(monkeypatch):
    process,receiver,sender=ports(monkeypatch)
    original=Thread.start
    def fail(thread):
        if thread.name=='nsl-isolated-cleanup':raise RuntimeError('SECRET')
        original(thread)
    monkeypatch.setattr(Thread,'start',fail)
    result=m.ProcessIsolatedRuntime(echo,max_payload_bytes=3).execute(b'abc')
    assert result.status is m.IsolatedProcessStatus.COMPLETED
    assert 'CLEANUP_START' in result.cleanup.errors and result.cleanup_handle is not None
    monkeypatch.setattr(Thread,'start',original)
    observation=finish(result.cleanup_handle)
    assert observation.resources_released and 'CLEANUP_START' in observation.errors
    assert not observation.is_complete


@pytest.mark.parametrize('delta',[-1,0,1])
@pytest.mark.parametrize('stage',['start','input','output','exit','projection'])
def test_monotonic_deadline_exact_boundaries_and_late_ready(monkeypatch,delta,stage):
    clock=[0];observed=[]
    cleanup=m.ProcessCleanup(True,True,False,False,True,True,False,0)
    class Session:
        start_failed=False
        def __init__(self,target,payload,limit,deadline):self.deadline=deadline
        def start(self):
            if stage in {'start','input'}:clock[0]=self.deadline+delta
        def wait(self,remaining):
            observed.append(remaining)
            clock[0]=self.deadline-1 if stage=='projection' else self.deadline+delta
            return True  # Ready-after-expiry must not win.
        def exchange(self):return b'\x00abc',0,True
        def cleanup(self,budget):
            assert budget==5_000
            # A separate cleanup budget does not reclassify completed execution.
            clock[0]+=5_000_000_000
            return cleanup
    monkeypatch.setattr(m,'monotonic_ns',lambda:clock[0])
    monkeypatch.setattr(m,'_ProcessSession',Session)
    if stage=='projection':
        original=m.ProcessIsolatedRuntime._from_frame
        def projection(self,*args):
            result=original(self,*args);clock[0]=1_000_000+delta;return result
        monkeypatch.setattr(m.ProcessIsolatedRuntime,'_from_frame',projection)
    result=m.ProcessIsolatedRuntime(echo,timeout_ms=1).execute(b'abc')
    assert result.status is (m.IsolatedProcessStatus.COMPLETED if delta<0 else m.IsolatedProcessStatus.TIMED_OUT)
    assert (result.payload==b'abc') is (delta<0)
    assert len(observed)==(0 if stage in {'start','input'} and delta>=0 else 1)


def test_cumulative_stage_time_and_exception_preserve_cleanup(monkeypatch):
    clock=[0];cleanup=m.ProcessCleanup(True,False,False,False,False,True,False,None)
    class Session:
        start_failed=False
        def __init__(self,*args):pass
        def start(self):clock[0]+=600_000
        def wait(self,remaining):
            assert remaining==pytest.approx(0.0004)
            clock[0]+=400_000
            raise KeyboardInterrupt()
        def cleanup(self,timeout):return cleanup
    monkeypatch.setattr(m,'_ProcessSession',Session);monkeypatch.setattr(m,'monotonic_ns',lambda:clock[0])
    with pytest.raises(KeyboardInterrupt) as caught:
        m.ProcessIsolatedRuntime(echo,timeout_ms=1).execute(b'abc')
    assert caught.value.cleanup is cleanup and caught.value.cleanup_handle is None


def test_late_actual_start_never_enters_target_and_keeps_resource_ownership(monkeypatch,tmp_path):
    original=m.multiprocessing.get_context('spawn');entered=Event()
    class SlowStart:
        def __init__(self,p):self.p=p
        def __getattr__(self,name):return getattr(self.p,name)
        def start(self):
            entered.set();time.sleep(0.15);self.p.start()
    class Context:
        def Pipe(self,**kwargs):return original.Pipe(**kwargs)
        def Process(self,**kwargs):return SlowStart(original.Process(**kwargs))
    monkeypatch.setattr(m.multiprocessing,'get_context',lambda mode:Context())
    path=tmp_path/'target-called'
    result=m.ProcessIsolatedRuntime(mark,timeout_ms=30,cleanup_timeout_ms=10).execute(str(path).encode())
    assert entered.is_set() and result.status is m.IsolatedProcessStatus.TIMED_OUT
    assert result.cleanup_handle is not None and not result.cleanup.startup_finished
    finish(result.cleanup_handle)
    assert not path.exists() and result.cleanup_handle.observation.child_reaped


def test_child_entry_deadline_guard_and_original_four_arguments(monkeypatch):
    sender=legacy.FakeSender();calls=[]
    monkeypatch.setattr(m,'monotonic_ns',lambda:10)
    m._isolated_entry(lambda p:calls.append(p) or p,b'abc',sender,3,10)
    assert calls==[] and sender.frames==[] and sender.closed
    sender=legacy.FakeSender()
    m._isolated_entry(echo,b'abc',sender,3,11)
    assert sender.frames==[b'\x00abc'] and sender.closed


@pytest.mark.parametrize('changes',[{'startup_finished':1},{'exit_code':True},{'errors':['STATE']},
 {'errors':('SECRET',)},{'errors':([], )},{'child_started':False},
 {'startup_finished':False},{'child_reaped':False}])
def test_cleanup_model_rejects_inconsistent_or_unsafe_public_metadata(changes):
    values=dict(startup_finished=True,child_started=True,termination_attempted=False,kill_attempted=False,
                child_reaped=True,resources_released=True,timed_out=False,exit_code=0)
    with pytest.raises(ValueError):m.ProcessCleanup(**{**values,**changes})


@pytest.mark.parametrize('changes',[{'cleanup':object()},{'cleanup_handle':object()},
 {'cleanup':None,'cleanup_handle':'make-handle'},
 {'cleanup':m.ProcessCleanup(True,True,False,False,False,False,False,None)}])
def test_result_cleanup_requires_valid_metadata_and_explicit_ownership(changes):
    # The malformed public handle has no real process and is removed after this constructor test.
    changes=dict(changes)
    if changes.get('cleanup_handle')=='make-handle':
        changes['cleanup_handle']=m.ProcessCleanupHandle(SimpleNamespace(observation=lambda:None))
    handle=changes.get('cleanup_handle')
    try:
        with pytest.raises(ValueError):m.IsolatedProcessResult(m.IsolatedProcessStatus.COMPLETED,b'',0,None,**changes)
    finally:
        if isinstance(handle,m.ProcessCleanupHandle):
            with m._PENDING_LOCK:m._PENDING.discard(handle)


def test_cli_preserves_cleanup_evidence_handles_and_existing_codes(monkeypatch):
    process,receiver,sender=ports(monkeypatch);receiver.gate=Event()
    result=m.ProcessIsolatedRuntime(echo,timeout_ms=20,cleanup_timeout_ms=10,max_payload_bytes=3).execute(b'abc')
    class Boundary:
        def __init__(self,*args,**kwargs):assert kwargs['cleanup_timeout_ms']==7
        def execute(self,payload):return result
    monkeypatch.setattr(cli,'ProcessIsolatedRuntime',Boundary)
    try:
        with pytest.raises(cli.CLIIsolationError) as caught:cli.run_isolated_cli(b'job',timeout_ms=1,cleanup_timeout_ms=7)
        assert caught.value.code=='ISOLATED_RUNTIME_TIMEOUT'
        assert caught.value.cleanup is result.cleanup and caught.value.cleanup_handle is result.cleanup_handle
        assert result.cleanup_handle in m.pending_process_cleanups()
    finally:
        receiver.gate.set();finish(result.cleanup_handle)


def test_cli_preserves_existing_start_failure_exception_and_cleanup(monkeypatch):
    observation=m.ProcessCleanup(True,False,False,False,False,True,False,None)
    class Boundary:
        def __init__(self,*args,**kwargs):pass
        def execute(self,payload):raise m.ProcessIsolationError('SECRET',cleanup=observation)
    monkeypatch.setattr(cli,'ProcessIsolatedRuntime',Boundary)
    with pytest.raises(m.ProcessIsolationError) as caught:cli.run_isolated_cli(b'job',timeout_ms=1)
    assert caught.value.cleanup is observation


def test_expired_during_setup_never_starts_a_child_and_preserves_pending_ownership(monkeypatch):
    process,receiver,sender=Process(),Endpoint(),Endpoint();gate=Event();entered=Event()
    def context(mode):
        entered.set();assert gate.wait(5)
        return Context(process,receiver,sender)
    monkeypatch.setattr(m.multiprocessing,'get_context',context)
    result=m.ProcessIsolatedRuntime(echo,timeout_ms=30,cleanup_timeout_ms=10,max_payload_bytes=3).execute(b'abc')
    try:
        assert entered.is_set() and result.cleanup_handle is not None
        assert result.status is m.IsolatedProcessStatus.TIMED_OUT
    finally:
        gate.set();finish(result.cleanup_handle)
    assert process.starts==0 and process.closed and receiver.closed and sender.closed
    assert result.cleanup_handle.observation.resources_released


def test_cli_command_keeps_normal_result_and_exposes_only_safe_cleanup_evidence(monkeypatch):
    from tests.test_cli_local_execution import _invoke
    observation=m.ProcessCleanup(True,True,False,False,True,True,False,0,('RECEIVER_CLOSE',))
    class Boundary:
        fail=False
        def __init__(self,*args,**kwargs):pass
        def execute(self,payload):
            if self.fail:raise m.ProcessIsolationError('SECRET',cleanup=observation)
            return m.IsolatedProcessResult(m.IsolatedProcessStatus.COMPLETED,
                cli.execute_isolated_cli_request(payload),0,None,cleanup=observation)
    monkeypatch.setattr(cli,'ProcessIsolatedRuntime',Boundary)
    args=('run','--profile',str(ROOT/'examples/project_budget_check.profile.json'),'--isolate')
    code,document,error=_invoke(*args)
    assert code==0 and document['result']['status']=='COMPLETED'
    assert document['isolation']['cleanup']=={**asdict(observation),'errors':['RECEIVER_CLOSE']}
    Boundary.fail=True
    code,document,error=_invoke(*args)
    assert code==70 and document is None
    assert error['error']['code']=='CLI_INTERNAL_ERROR'
    assert error['error']['details']['isolation']['cleanup']['errors']==['RECEIVER_CLOSE']
    assert 'SECRET' not in str(error)


def test_waiting_for_readiness_cancels_without_entering_blocking_receive(monkeypatch):
    process,receiver,sender=ports(monkeypatch)
    process.alive=True;process.exitcode=None;receiver.ready=False
    result=m.ProcessIsolatedRuntime(echo,timeout_ms=50,cleanup_timeout_ms=100,max_payload_bytes=3).execute(b'abc')
    assert result.status is m.IsolatedProcessStatus.TIMED_OUT and result.payload is None
    assert result.cleanup.resources_released and result.cleanup.child_reaped
    assert result.cleanup_handle is None and receiver.reads==0 and receiver.polls>0
    assert process.starts==process.terminates==1


@pytest.mark.parametrize('exit_code',[0,23])
def test_no_ready_frame_after_confirmed_exit_preserves_protocol_or_crash(monkeypatch,exit_code):
    process,receiver,sender=ports(monkeypatch)
    process.exitcode=exit_code;receiver.ready=False
    result=m.ProcessIsolatedRuntime(echo,max_payload_bytes=3).execute(b'abc')
    assert result.status is (m.IsolatedProcessStatus.CRASHED if exit_code else m.IsolatedProcessStatus.PROTOCOL_ERROR)
    assert result.cleanup.child_reaped and result.cleanup.resources_released and receiver.reads==0


def test_final_buffered_frame_is_drained_after_exit_readiness_race(monkeypatch):
    process,receiver,sender=ports(monkeypatch)
    calls=[]
    def poll(timeout):
        calls.append(timeout)
        return len(calls)>1
    receiver.poll=poll
    result=m.ProcessIsolatedRuntime(echo,max_payload_bytes=3).execute(b'abc')
    assert result.status is m.IsolatedProcessStatus.COMPLETED and result.payload==b'abc'
    assert calls[-1]==0 and receiver.reads==1


def test_readiness_backend_failure_is_safe_and_still_reaps_child(monkeypatch):
    process,receiver,sender=ports(monkeypatch);receiver.poll_error=OSError('SECRET poll')
    result=m.ProcessIsolatedRuntime(echo,max_payload_bytes=3).execute(b'abc')
    assert result.status is m.IsolatedProcessStatus.PROTOCOL_ERROR
    assert result.cleanup.resources_released and result.cleanup.child_reaped
    assert 'SECRET' not in repr(result)


@pytest.mark.parametrize('boundary',['already-cancelled','ready-then-cancelled','exact-deadline'])
def test_receive_never_consumes_after_cancel_or_exact_deadline(monkeypatch,boundary):
    session=m._ProcessSession(echo,b'abc',3,100)
    receiver=Endpoint();session._receiver=receiver
    monkeypatch.setattr(m,'monotonic_ns',lambda:100 if boundary=='exact-deadline' else 0)
    if boundary=='already-cancelled':session._abort.set()
    if boundary=='ready-then-cancelled':
        def ready(timeout):
            session._abort.set()
            return True
        receiver.poll=ready
    assert session._receive() is None and receiver.reads==0
