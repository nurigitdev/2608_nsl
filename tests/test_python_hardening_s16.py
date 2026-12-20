"""PYH-S16: prepare Snapshot data/time before committing local ID and record."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
from threading import Barrier, Event, Lock, Thread
from unittest.mock import patch

import pytest

import nsl.audit as audit
import nsl.protected_snapshots as protected
from nsl.audit import InMemorySnapshotStore, value_hash
from nsl.core import DataClassification as C
from nsl.protected_snapshots import ProtectedSnapshotBlob, ProtectedSnapshotStore, SnapshotProtectionError
from nsl.security import AuthorizationError
from nsl.vertical_slice import build_principal
from tests.test_protected_snapshot_and_replay import VaultProtector

ROOT=Path(__file__).resolve().parents[1]
FIXTURES=ROOT/'rust/crates/nsl-audit/tests/fixtures'
ORIGINAL=(FIXTURES/'snapshot-oracle.tsv').read_bytes().splitlines()
ORACLE=[]
for line in ORIGINAL[1:]:
    name,data=line.decode().split('\t');ORACLE.append((name,json.loads(bytes.fromhex(data))))
out=StringIO()
with (patch.object(sys,'argv',[str(FIXTURES/'generate_snapshot.py'),str(ROOT)]),
      patch.object(sys,'path',list(sys.path)),redirect_stdout(out),redirect_stderr(StringIO())):
    runpy.run_path(str(FIXTURES/'generate_snapshot.py'))
CURRENT=out.getvalue().encode().splitlines()
NOW=datetime(2026,12,2,3,4,5,6,tzinfo=UTC)
PRINCIPAL=build_principal(tenant_id='tenant-a')


@pytest.mark.parametrize('index',range(156))
def test_fixed_oracle_keeps_147_rows_and_only_nine_clock_or_counter_differences(index):
    name,old=ORACLE[index]
    actual_name,data=CURRENT[index+1].decode().split('\t');new=json.loads(bytes.fromhex(data))
    assert len(CURRENT)==157 and actual_name==name
    if old['approved_difference'] is None:
        assert CURRENT[index+1]==ORIGINAL[index+1]
        return
    assert {k:v for k,v in new.items() if k!='oracle'}=={k:v for k,v in old.items() if k!='oracle'}
    if old['approved_difference']=='snapshot-clock-awareness':
        assert new['oracle'][0]==['error','Clock','ValueError']
    else:
        assert new['oracle'][0 if not name.startswith('approved-existing-') else 1]==old['oracle'][0 if not name.startswith('approved-existing-') else 1]
    # Every retry uses the next successful ID, with the rest of the ref unchanged.
    retry=next(op for op in new['oracle'] if op[0]=='ok' and len(op)==2 and isinstance(op[1],dict) and 'snapshot_id' in op[1] and op[1]['snapshot_id'].endswith('000002' if name.startswith('approved-existing-') else '000001'))
    expected_id='snapshot-000002' if name.startswith('approved-existing-') else 'snapshot-000001'
    assert retry[1]['snapshot_id']==expected_id
    prior_retry=old['oracle'][-2] if name.startswith('approved-existing-') else old['oracle'][-1]
    assert {k:v for k,v in retry[1].items() if k!='snapshot_id'}=={k:v for k,v in prior_retry[1].items() if k!='snapshot_id'}
    if name.startswith('approved-existing-'):
        assert new['oracle'][0]==old['oracle'][0] and new['oracle'][-1]==old['oracle'][-1]


class Clock:
    def __init__(self,value=NOW):self.value=value;self.error=None;self.calls=0
    def __call__(self):
        self.calls+=1
        if self.error is not None:raise self.error
        return self.value


class NoOffset(tzinfo):
    def utcoffset(self,dt):return None
    def dst(self,dt):return None


class BrokenOffset(tzinfo):
    def utcoffset(self,dt):raise RuntimeError('clock offset dependency failed')


class BrokenISO(datetime):
    def isoformat(self,*args,**kwargs):raise RuntimeError('expiry text dependency failed')


KINDS=['memory','plain-adapter','sealed-adapter']


def setup(kind,clock=None):
    clock=clock or Clock();vault=VaultProtector()
    store=InMemorySnapshotStore(clock) if kind=='memory' else ProtectedSnapshotStore(vault,clock)
    return store,clock,vault,C.CONFIDENTIAL if kind=='sealed-adapter' else C.INTERNAL


def state(store):
    return store._counter,tuple((key,id(record),repr(record)) for key,record in store._items.items())


FAULTS=['reference-hash','integrity-hash','clock-error','naive','offsetless','expiry-overflow',
        'days-overflow','copy','expiry-format','record-allocation','reference-allocation','map-insert']
FAULT_CASES=[(kind,fault,existing) for kind in KINDS for fault in FAULTS
             if not (kind=='sealed-adapter' and fault=='copy') for existing in [False,True]]


@pytest.mark.parametrize('kind,fault,existing',FAULT_CASES)
def test_failed_preparation_and_commit_insertion_preserve_counter_records_and_next_retry_id(monkeypatch,kind,fault,existing):
    store,clock,vault,classification=setup(kind);old_ref=None
    if existing:old_ref=store.put('tenant-a',{'old':[1]},classification,1)
    before=state(store);seal_count=len(vault.seal_calls)
    module=audit if kind=='memory' else protected
    value={'new':[2]};days=1;expected=RuntimeError
    with monkeypatch.context() as patcher:
        if fault in {'reference-hash','integrity-hash'}:
            original=module.value_hash;calls=[]
            def fail_hash(value):
                calls.append(value)
                if len(calls)==(1 if fault=='reference-hash' else 2):raise RuntimeError('hash failed')
                return original(value)
            patcher.setattr(module,'value_hash',fail_hash)
        elif fault=='clock-error':clock.error=RuntimeError('clock failed')
        elif fault in {'naive','offsetless'}:
            clock.value=NOW.replace(tzinfo=None if fault=='naive' else NoOffset());expected=ValueError
        elif fault=='expiry-overflow':clock.value=datetime.max.replace(tzinfo=UTC);expected=OverflowError
        elif fault=='days-overflow':days=2**64;expected=OverflowError
        elif fault=='copy':
            def fail_copy(value):raise RuntimeError('copy failed')
            patcher.setattr(module,'deepcopy',fail_copy)
        elif fault=='expiry-format':clock.value=BrokenISO(2026,12,2,tzinfo=UTC)
        elif fault=='record-allocation':
            def fail_record(*args,**kwargs):raise RuntimeError('record allocation failed')
            patcher.setattr(module,'_StoredSnapshot' if kind=='memory' else '_ProtectedStoredSnapshot',fail_record)
        elif fault=='reference-allocation':
            def fail_ref(*args,**kwargs):raise RuntimeError('reference allocation failed')
            patcher.setattr(module,'SnapshotRef',fail_ref)
        else:
            class RefuseInsert(dict):
                def __setitem__(self,key,value):raise MemoryError('insert allocation failed')
            store._items=RefuseInsert(store._items);expected=MemoryError
        with pytest.raises(expected):store.put('tenant-a',value,classification,days,hash_material={'reference':3})
        assert state(store)==before
    clock.error=None;clock.value=NOW
    if fault=='map-insert':store._items=dict(store._items)
    post_seal=fault in {'record-allocation','reference-allocation','map-insert'}
    assert len(vault.seal_calls)-seal_count==(1 if kind=='sealed-adapter' and post_seal else 0)
    if old_ref is not None:assert store.get(old_ref,PRINCIPAL)=={'old':[1]}
    retry=store.put('tenant-a',{'retry':4},classification,1)
    prefix='snapshot' if kind=='memory' else 'protected-snapshot'
    assert retry.snapshot_id==f'{prefix}-{before[0]+1:06d}'
    assert store.get(retry,PRINCIPAL)=={'retry':4}


@pytest.mark.parametrize('existing',[False,True])
@pytest.mark.parametrize('mode',['before-seal','after-seal','invalid-blob'])
def test_protection_failure_preserves_local_state_but_never_claims_external_seal_rollback(existing,mode):
    store,clock,vault,classification=setup('sealed-adapter')
    if existing:store.put('tenant-a',{'old':1},classification,1)
    before=state(store);external_before=len(vault.values);original=vault.seal;calls=[]
    def fail(value,**kwargs):
        calls.append(1)
        if mode=='before-seal':raise RuntimeError('seal failed')
        blob=original(value,**kwargs)
        if mode=='after-seal':raise RuntimeError('ack lost after accepted seal')
        return object()
    vault.seal=fail
    with pytest.raises(SnapshotProtectionError):store.put('tenant-a',{'new':2},classification,1)
    assert state(store)==before and len(calls)==1
    assert len(vault.values)==external_before+(0 if mode=='before-seal' else 1)
    vault.seal=original
    retry=store.put('tenant-a',{'retry':3},classification,1)
    assert retry.snapshot_id==f'protected-snapshot-{before[0]+1:06d}'
    assert store.get(retry,PRINCIPAL)=={'retry':3}


@pytest.mark.parametrize('kind',KINDS)
@pytest.mark.parametrize('operation',['put','get','purge'])
@pytest.mark.parametrize('invalid',[None,0,'now',datetime(2026,1,1),NOW.replace(tzinfo=NoOffset())])
def test_clock_requires_datetime_and_real_offset_before_mutation_for_all_clock_operations(kind,operation,invalid):
    store,clock,vault,classification=setup(kind)
    ref=store.put('tenant-a',{'old':1},classification,1);before=state(store);seals=len(vault.seal_calls)
    clock.value=invalid
    with pytest.raises(ValueError,match='snapshot clock must return a timezone-aware datetime'):
        if operation=='put':store.put('tenant-a',{'new':2},classification,1)
        elif operation=='get':store.get(ref,PRINCIPAL)
        else:store.purge_expired()
    assert state(store)==before and len(vault.seal_calls)==seals
    clock.value=NOW
    assert store.get(ref,PRINCIPAL)=={'old':1}


@pytest.mark.parametrize('kind',KINDS)
@pytest.mark.parametrize('operation',['put','get','purge'])
def test_offset_dependency_failure_preserves_existing_python_exception_and_records(kind,operation):
    store,clock,vault,classification=setup(kind);ref=store.put('tenant-a',{'old':1},classification,1);before=state(store)
    clock.value=NOW.replace(tzinfo=BrokenOffset())
    with pytest.raises(RuntimeError,match='clock offset dependency failed'):
        if operation=='put':store.put('tenant-a',{},classification,1)
        elif operation=='get':store.get(ref,PRINCIPAL)
        else:store.purge_expired()
    assert state(store)==before


OFFSETS=[timedelta(0),timedelta(hours=9),timedelta(hours=-5),timedelta(seconds=30,microseconds=123456),timedelta(microseconds=-500000)]


@pytest.mark.parametrize('kind',KINDS)
@pytest.mark.parametrize('offset',OFFSETS)
@pytest.mark.parametrize('delta',[-1,0,1])
def test_fixed_and_fractional_offset_ttl_boundary_and_equivalent_utc_clock(kind,offset,delta):
    initial=NOW.astimezone(timezone(offset));clock=Clock(initial)
    store,clock,vault,classification=setup(kind,clock)
    ref=store.put('tenant-a',{'value':[7]},classification,1)
    expiry=initial+timedelta(days=1)
    assert ref.expires_at==expiry.isoformat() and ref.value_hash==value_hash({'value':[7]})
    clock.value=(expiry+timedelta(microseconds=delta)).astimezone(UTC)
    if delta<0:
        value=store.get(ref,PRINCIPAL);value['value'].append(8)
        assert store.get(ref,PRINCIPAL)=={'value':[7]}
        assert store.purge_expired()==0
    else:
        with pytest.raises(KeyError,match='expired'):store.get(ref,PRINCIPAL)
        assert ref.snapshot_id not in store._items
        with pytest.raises(KeyError,match='not found'):store.get(ref,PRINCIPAL)


@pytest.mark.parametrize('kind',KINDS)
@pytest.mark.parametrize('delta',[-1,0,1])
def test_purge_exact_ttl_boundary_only_removes_due_records(kind,delta):
    store,clock,vault,classification=setup(kind)
    a=store.put('tenant-a',{'a':1},classification,1);b=store.put('tenant-a',{'b':2},classification,2)
    clock.value=NOW+timedelta(days=1,microseconds=delta)
    assert store.purge_expired()==(0 if delta<0 else 1)
    assert b.snapshot_id in store._items and (a.snapshot_id in store._items)==(delta<0)


@pytest.mark.parametrize('kind',KINDS)
@pytest.mark.parametrize('days',[-1,0,True,1])
def test_retention_zero_one_and_invalid_values_do_not_allocate_ids(kind,days):
    store,clock,vault,classification=setup(kind)
    if type(days) is not int or days<=0:
        with pytest.raises(ValueError,match='retention_days'):store.put('tenant-a',1,classification,days)
        assert store._counter==0 and not store._items and not vault.seal_calls
    else:
        ref=store.put('tenant-a',1,classification,days)
        assert ref.snapshot_id.endswith('000001') and ref.expires_at==(NOW+timedelta(days=1)).isoformat()


@pytest.mark.parametrize('kind',KINDS)
@pytest.mark.parametrize('offset',[-1,0,1])
def test_largest_representable_retention_days_boundary_has_no_new_policy_cap(kind,offset):
    store,clock,vault,classification=setup(kind)
    maximum=(datetime.max.date()-NOW.date()).days
    if offset<=0:
        ref=store.put('tenant-a',7,classification,maximum+offset)
        assert ref.expires_at==(NOW+timedelta(days=maximum+offset)).isoformat()
    else:
        with pytest.raises(OverflowError):store.put('tenant-a',7,classification,maximum+offset)
        assert store._counter==0 and store._items=={}


@pytest.mark.parametrize('kind',KINDS)
@pytest.mark.parametrize('material',[None,False,{}, {'other':2}])
def test_normal_hash_material_integrity_and_metadata_binding_are_unchanged(kind,material):
    store,clock,vault,classification=setup(kind);value={'v':[1]}
    ref=store.put('tenant-a',value,classification,30,material)
    assert ref.value_hash==value_hash(value if material is None else material)
    item=store._items[ref.snapshot_id];assert item.integrity_hash==value_hash(value)
    assert item.retention_days==30 and store.get(ref,PRINCIPAL)==value
    value['v'].append(2)
    assert store.get(ref,PRINCIPAL)=={'v':[1]}
    expected=ValueError if kind=='memory' else SnapshotProtectionError
    equivalent=(NOW+timedelta(days=30)).astimezone(timezone(timedelta(hours=9))).isoformat()
    with pytest.raises(expected,match='metadata mismatch'):
        store.get(replace(ref,expires_at=equivalent),PRINCIPAL)
    item.integrity_hash=value_hash({'tampered':True})
    with pytest.raises(expected,match='integrity mismatch'):store.get(ref,PRINCIPAL)


@pytest.mark.parametrize('kind',KINDS)
def test_authentication_scope_tenant_and_delete_before_clock_behavior_remain(kind):
    store,clock,vault,classification=setup(kind);ref=store.put('tenant-a',1,classification,1)
    clock.error=AssertionError('clock must not be reached')
    with pytest.raises(AuthorizationError):store.get(ref,build_principal(tenant_id='tenant-a',verified=False))
    with pytest.raises(PermissionError,match='scope'):store.get(ref,replace(PRINCIPAL,scopes=frozenset()))
    with pytest.raises(PermissionError,match='cross-tenant'):store.get(ref,build_principal(tenant_id='other'))
    store.delete(ref,replace(PRINCIPAL,scopes=PRINCIPAL.scopes|{'nsl:snapshot:delete'}))
    assert ref.snapshot_id not in store._items


def test_protected_port_keeps_its_existing_non_deepcopyable_hashable_input_contract():
    class Uncopyable(dict):
        def __deepcopy__(self,memo):raise RuntimeError('not a Python copy object')
    class Protector:
        def seal(self,value,**kwargs):
            self.value=dict(value)
            return ProtectedSnapshotBlob(b'test-ciphertext','TEST-AEAD','test-key')
        def unseal(self,blob,**kwargs):return dict(self.value)
    store=ProtectedSnapshotStore(Protector(),Clock())
    ref=store.put('tenant-a',Uncopyable(v=1),C.CONFIDENTIAL,1)
    assert store.get(ref,PRINCIPAL)=={'v':1}


@pytest.mark.parametrize('kind',KINDS)
def test_reentrant_preparation_callbacks_execute_outside_commit_lock(kind):
    store,clock,vault,classification=setup(kind);entered=[];done=Event();observed=[]
    def reentrant_clock():
        if not entered:
            entered.append(True)
            observed.append(store.put('tenant-a',{'inner':1},classification,1))
        return NOW
    store._now_provider=reentrant_clock
    def run():
        try:observed.append(store.put('tenant-a',{'outer':1},classification,1))
        finally:done.set()
    thread=Thread(target=run,daemon=True);thread.start()
    assert done.wait(5),'preparation callback deadlocked under commit lock'
    assert [r.snapshot_id.rsplit('-',1)[1] for r in observed]==['000001','000002']
    assert store._counter==2 and len(store._items)==2


@pytest.mark.parametrize('kind',KINDS)
def test_concurrent_preparations_receive_unique_ids_and_counter_grows_past_six_digits(kind):
    store,clock,vault,classification=setup(kind);barrier=Barrier(4);vault_lock=Lock()
    original=vault.seal
    def seal(*args,**kwargs):
        with vault_lock:return original(*args,**kwargs)
    vault.seal=seal
    def parallel_clock():barrier.wait(timeout=5);return NOW
    store._now_provider=parallel_clock;store._counter=999_998
    with ThreadPoolExecutor(max_workers=4) as pool:
        refs=list(pool.map(lambda n:store.put('tenant-a',{'n':n},classification,1),range(4)))
    assert len({r.snapshot_id for r in refs})==4
    assert {int(r.snapshot_id.rsplit('-',1)[1]) for r in refs}==set(range(999_999,1_000_003))
    assert store._counter==1_000_002 and len(store._items)==4
    store._now_provider=lambda:NOW
    assert [store.get(ref,PRINCIPAL) for ref in refs]==[{'n':n} for n in range(4)]
