"""PYH-S15: Python coded identity rejection before execution/publication/storage."""
from __future__ import annotations

import asyncio
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from nsl.audit import InMemoryAuditSink
from nsl.core import ExecutionStatus, STRING, ValueEnvelope
from nsl.integration import (InMemoryProgressSink, IntegrationContractError, ProgressEvent,
    ProgressState, ResolvedSkill, RuntimeResultEnvelope, VerifiedPackageSkillResolver,
    MAX_INTEGRATION_DOCUMENT_BYTES)
from nsl.runtime import RuntimeEngine
from nsl.runtime_models import EmitRecord, RuntimeErrorInfo
from nsl.worker import SkillExecutionWorker, WorkerBoundaryCode, WorkerBoundaryError
from tests import test_nex_ae_integration as m

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT/'rust/crates/nsl-cli/tests/fixtures/worker'
ORIGINAL_LINES = (FIXTURES/'oracle.jsonl').read_bytes().splitlines()
ORACLE = [json.loads(line) for line in ORIGINAL_LINES]


class Buffer(StringIO):
    def reconfigure(self, **kwargs):
        assert kwargs == {'encoding':'utf-8','newline':'\n'}


# Original generator is reused without source edits or observation rewriting.
out=Buffer()
with (patch.object(sys,'argv',[str(FIXTURES/'generate_worker.py'),str(ROOT)]),
      patch.object(sys,'path',list(sys.path)),redirect_stdout(out)):
    runpy.run_path(str(FIXTURES/'generate_worker.py'))
CURRENT_LINES=out.getvalue().encode().splitlines()
CURRENT=[json.loads(line) for line in CURRENT_LINES]


@pytest.mark.parametrize('index',range(69))
def test_original_generator_preserves_53_rows_and_records_16_approved_differences(index):
    old,new=ORACLE[index],CURRENT[index]
    assert len(CURRENT)==69 and new['kind']==old['kind']
    changed=(old['kind']=='worker' and old['mode'] in {
        'wrong-id','wrong-version','result-execution','result-skill','result-version','result-hash','secret-result'}) or old['name'] in {'id-drift','version-drift'}
    if not changed:
        assert CURRENT_LINES[index]==ORIGINAL_LINES[index]
        return
    if old['kind']=='sink':
        assert {k:v for k,v in new.items() if k not in {'accepted','stored'}}=={k:v for k,v in old.items() if k not in {'accepted','stored'}}
        assert new['accepted']==[True,False] and new['stored']==old['stored'][:1]
        return
    excluded={'expected_error','expected_progress','expected_result_hex','mock_calls','runtime_calls','publish_attempts'}
    assert {k:v for k,v in new.items() if k not in excluded}=={k:v for k,v in old.items() if k not in excluded}
    assert new['expected_result_hex'] is None and new['live_write_calls']==0
    if old['mode'].startswith('wrong-'):
        assert new['expected_error']=='SEMANTIC_IDENTITY_MISMATCH'
        assert new['runtime_calls']==new['mock_calls']==0 and new['publish_attempts']==2
        assert new['expected_progress'][0]==old['expected_progress'][0]
        assert [e['state'] for e in new['expected_progress']]==['STARTED','FAILED']
        assert new['expected_progress'][1]['error_code']=='SEMANTIC_IDENTITY_MISMATCH'
    else:
        assert new['expected_error']==('IntegrationContractError' if old['mode']=='secret-result' else 'SEMANTIC_IDENTITY_MISMATCH')
        assert new['expected_progress']==old['expected_progress'][:3]
        assert new['runtime_calls']==old['runtime_calls']==1
        assert new['mock_calls']==old['mock_calls']==1 and new['publish_attempts']==3


class Runtime(RuntimeEngine):
    def __init__(self,catalog,transform=None):
        super().__init__(catalog);self.calls=0;self.transform=transform
    async def execute(self,*args,**kwargs):
        self.calls+=1
        result=await super().execute(*args,**kwargs)
        return self.transform(result) if self.transform is not None else result


def setup(transform=None,resolver=None,progress=None):
    package=m.build_verified_package();catalog=m.build_tool_catalog()
    actual=VerifiedPackageSkillResolver([package]);job=m.build_job(package)
    runtime=Runtime(catalog,transform);tools=m.build_mock_executor(catalog)
    sink=progress if progress is not None else InMemoryProgressSink();audit=InMemoryAuditSink()
    worker=SkillExecutionWorker(runtime=runtime,resolver=resolver or actual,tools=tools,audit_sink=audit,progress_sink=sink)
    return worker,job,actual,runtime,tools,sink,audit


@pytest.mark.parametrize('field',['skill_id','skill_version','semantic_hash','all'])
def test_each_skill_binding_rejects_before_runtime_and_provider_with_original_failed_prefix(field):
    worker,job,actual,runtime,tools,sink,audit=setup()
    class Resolver:
        def resolve(self,*args):return actual.resolve('AE_SKILL','1.0.0')
    worker.resolver=Resolver()
    values={}
    if field in {'skill_id','all'}:values['skill_id']='FOREIGN'
    if field in {'skill_version','all'}:values['skill_version']='9.0.0'
    if field in {'semantic_hash','all'}:values['expected_semantic_hash']='sha256:'+'0'*64
    job=replace(job,**values)
    with pytest.raises(WorkerBoundaryError) as caught:asyncio.run(worker.execute(job))
    assert caught.value.code is WorkerBoundaryCode.SEMANTIC_IDENTITY_MISMATCH
    assert str(caught.value).endswith('$.resolved.'+('skill_id' if field=='all' else field))
    assert 'FOREIGN' not in str(caught.value)
    assert [e.state for e in sink.events]==[ProgressState.STARTED,ProgressState.FAILED]
    assert sink.events[-1].error_code=='SEMANTIC_IDENTITY_MISMATCH'
    assert runtime.calls==tools.call_count==0 and audit.events==[]


@pytest.mark.parametrize('value',[None,object(),SimpleNamespace(skill=None),ResolvedSkill(None,'hash',None),ResolvedSkill('bad','hash',None)])
def test_malformed_resolver_outputs_fail_safely_without_execution(value):
    class Resolver:
        def resolve(self,*args):return value
    worker,job,actual,runtime,tools,sink,audit=setup(resolver=Resolver())
    with pytest.raises(WorkerBoundaryError) as caught:asyncio.run(worker.execute(job))
    assert caught.value.code is WorkerBoundaryCode.SKILL_RESOLUTION_FAILED
    assert str(caught.value).endswith('$.resolved')
    assert [e.state for e in sink.events]==[ProgressState.STARTED,ProgressState.FAILED]
    assert runtime.calls==tools.call_count==0 and audit.events==[]


@pytest.mark.parametrize('status',list(ExecutionStatus))
@pytest.mark.parametrize('field',['execution_id','skill_id','skill_version','semantic_hash'])
def test_each_result_binding_is_rejected_before_terminal_publish_for_every_status(status,field):
    value='sha256:'+'0'*64 if field=='semantic_hash' else 'FOREIGN'
    worker,job,actual,runtime,tools,sink,audit=setup(lambda r:replace(r,status=status,**{field:value}))
    with pytest.raises(WorkerBoundaryError) as caught:asyncio.run(worker.execute(job))
    assert caught.value.code is WorkerBoundaryCode.SEMANTIC_IDENTITY_MISMATCH
    assert str(caught.value).endswith('$.result.'+field) and 'FOREIGN' not in str(caught.value)
    assert [e.state for e in sink.events]==[ProgressState.STARTED,ProgressState.SKILL_RESOLVED,ProgressState.RUNNING]
    assert runtime.calls==1 and tools.call_count==2
    assert audit.events  # execution/evidence is not rolled back by Worker rejection


@pytest.mark.parametrize('mode',['all','unsafe-id'])
def test_combined_result_mismatch_has_stable_field_order_and_never_echoes_actual_values(mode):
    def change(r):
        return replace(r,execution_id='Bearer SYNTHETIC_TEST_ONLY',skill_id='OTHER',skill_version='9',semantic_hash='sha256:'+'0'*64) if mode=='all' else replace(r,skill_id='Bearer SYNTHETIC_TEST_ONLY')
    worker,job,actual,runtime,tools,sink,audit=setup(change)
    with pytest.raises(WorkerBoundaryError) as caught:asyncio.run(worker.execute(job))
    assert str(caught.value).endswith('$.result.'+('execution_id' if mode=='all' else 'skill_id'))
    assert 'SYNTHETIC' not in str(caught.value) and len(sink.events)==3


@pytest.mark.parametrize('value',[None,b'bad',object(),SimpleNamespace(execution_id='fake')])
def test_malformed_runtime_response_is_integration_error_before_terminal(value):
    worker,job,actual,runtime,tools,sink,audit=setup(lambda r:value)
    with pytest.raises(IntegrationContractError) as caught:asyncio.run(worker.execute(job))
    assert str(caught.value).endswith('$.result') and len(sink.events)==3
    assert caught.value.__suppress_context__ and runtime.calls==1


@pytest.mark.parametrize('mode',['status','completeness','resources','outputs','error','output-value','output-name'])
def test_complete_result_wire_admission_precedes_terminal_for_malformed_and_credential_fields(mode):
    def change(r):
        if mode in {'status','completeness','resources','outputs'}:return replace(r,**{mode:'malformed'})
        if mode=='error':return replace(r,error=RuntimeErrorInfo('NSL-E8001','RUNTIME','Bearer SYNTHETIC_TEST_ONLY'))
        record=r.outputs[0]
        key=next(iter(record.fields))
        values=dict(record.fields)
        if mode=='output-value':values[key]=ValueEnvelope.complete('Bearer SYNTHETIC_TEST_ONLY',STRING)
        else:values={'token=SYNTHETIC_TEST_ONLY':next(iter(values.values()))}
        return replace(r,outputs=(replace(record,fields=values),))
    worker,job,actual,runtime,tools,sink,audit=setup(change)
    with pytest.raises(IntegrationContractError) as caught:asyncio.run(worker.execute(job))
    assert str(caught.value)=='Worker received an invalid Result at $.result'
    assert 'SYNTHETIC' not in str(caught.value) and len(sink.events)==3
    assert caught.value.__suppress_context__ and runtime.calls==1


@pytest.mark.parametrize('offset',[-1,0,1])
def test_existing_eight_mib_wire_cap_is_checked_before_terminal_at_exact_boundary(offset):
    worker,job,actual,runtime,tools,sink,audit=setup()
    base=asyncio.run(runtime.execute(actual.resolve(job.skill_id,job.skill_version).skill,job.to_runtime_request(),tools,audit))
    blank=replace(base,outputs=(replace(base.outputs[0],fields={'padding':ValueEnvelope.complete('',STRING)}),))
    padding=MAX_INTEGRATION_DOCUMENT_BYTES-len(RuntimeResultEnvelope(blank).to_bytes())+offset
    candidate=replace(blank,outputs=(replace(blank.outputs[0],fields={'padding':ValueEnvelope.complete('x'*padding,STRING)}),))
    class Fixed(RuntimeEngine):
        def __init__(self):super().__init__(m.build_tool_catalog());self.calls=0
        async def execute(self,*args):self.calls+=1;return candidate
    fixed=Fixed();worker.runtime=fixed
    if offset>0:
        with pytest.raises(IntegrationContractError,match=r'\$\.result'):asyncio.run(worker.execute(job))
        assert len(sink.events)==3
    else:
        result=asyncio.run(worker.execute(job))
        assert len(result.to_bytes())==MAX_INTEGRATION_DOCUMENT_BYTES+offset
        assert sink.events[-1].state is ProgressState.COMPLETED
    assert fixed.calls==1


def event(seq=1,state=ProgressState.STARTED,execution_id='exec',**kwargs):
    return ProgressEvent(execution_id,seq,state,kwargs.pop('skill_id','SKILL'),kwargs.pop('skill_version','1.0.0'),**kwargs)


def snapshot(sink):
    return tuple(sink.events),dict(sink._tails),b'\n'.join(e.to_bytes() for e in sink.events)


@pytest.mark.parametrize('field',['skill_id','skill_version'])
@pytest.mark.parametrize('first_state',[ProgressState.STARTED,ProgressState.RUNNING,ProgressState.SKILL_RESOLVED])
def test_sink_rejects_drift_before_mutation_and_allows_original_identity_continuation(field,first_state):
    sink=InMemoryProgressSink();asyncio.run(sink.publish(event(state=first_state)))
    before=snapshot(sink)
    with pytest.raises(IntegrationContractError) as caught:
        asyncio.run(sink.publish(event(2,ProgressState.RUNNING,**{field:'OTHER'})))
    assert str(caught.value).endswith('$.progress.'+field) and 'OTHER' not in str(caught.value)
    assert snapshot(sink)==before
    asyncio.run(sink.publish(event(2,ProgressState.RUNNING)))
    assert len(sink.events)==2 and sink._tails['exec'].sequence==2


@pytest.mark.parametrize('state',[ProgressState.COMPLETED,ProgressState.FAILED])
def test_terminal_rejection_still_precedes_identity_and_preserves_history(state):
    sink=InMemoryProgressSink();asyncio.run(sink.publish(event(state=state)));before=snapshot(sink)
    with pytest.raises(IntegrationContractError,match='terminal'):
        asyncio.run(sink.publish(event(2,ProgressState.RUNNING,skill_id='OTHER')))
    assert snapshot(sink)==before


def test_sequence_rejection_precedes_identity_and_other_execution_is_independent():
    sink=InMemoryProgressSink();asyncio.run(sink.publish(event()));before=snapshot(sink)
    with pytest.raises(IntegrationContractError,match='exactly one'):
        asyncio.run(sink.publish(event(3,ProgressState.RUNNING,skill_id='OTHER')))
    assert snapshot(sink)==before
    asyncio.run(sink.publish(event(execution_id='other',skill_id='OTHER',skill_version='9.0.0')))
    assert len(sink._tails)==2
    # Preserve absence of an additional state-transition FSM.
    asyncio.run(sink.publish(event(2,ProgressState.STARTED,execution_id='other',skill_id='OTHER',skill_version='9.0.0')))
    assert sink.events[-1].state is ProgressState.STARTED


@pytest.mark.parametrize('seq',[0,1,999_999,1_000_000,1_000_001])
def test_progress_sequence_boundaries_preserve_validation_and_identity(seq):
    sink=InMemoryProgressSink()
    if seq in {0,1_000_001}:
        with pytest.raises(IntegrationContractError,match='sequence'):event(seq)
        assert sink.events==[] and sink._tails=={}
    elif seq==1:
        asyncio.run(sink.publish(event()))
        assert len(sink.events)==1
    else:
        # Represent the retained tail of a long stream without allocating a million records.
        previous=event(seq-1,ProgressState.RUNNING)
        sink.events.append(previous);sink._tails['exec']=previous
        before=snapshot(sink)
        with pytest.raises(IntegrationContractError,match=r'\$\.progress.skill_version'):
            asyncio.run(sink.publish(event(seq,ProgressState.RUNNING,skill_version='OTHER')))
        assert snapshot(sink)==before
        asyncio.run(sink.publish(event(seq,ProgressState.RUNNING)))
        assert sink._tails['exec'].sequence==seq


@pytest.mark.parametrize('point',[1,2,3,4])
def test_delivery_failure_is_not_retried_and_preserves_runtime_effects_and_original_code(point):
    stored=InMemoryProgressSink();attempts=[]
    class Sink:
        async def publish(self,e):
            attempts.append(e)
            if len(attempts)==point:raise RuntimeError('Bearer SYNTHETIC_TEST_ONLY')
            await stored.publish(e)
    worker,job,actual,runtime,tools,sink,audit=setup(progress=Sink())
    with pytest.raises(WorkerBoundaryError) as caught:asyncio.run(worker.execute(job))
    assert caught.value.code is WorkerBoundaryCode.PROGRESS_DELIVERY_FAILED
    assert str(caught.value)=='Worker progress delivery failed' and 'SYNTHETIC' not in str(caught.value)
    assert len(attempts)==point and len(stored.events)==point-1
    assert runtime.calls==(1 if point==4 else 0)
    assert tools.call_count==(2 if point==4 else 0)
    if point==4:
        before=snapshot(stored)
        with pytest.raises(WorkerBoundaryError) as again:asyncio.run(worker.execute(job))
        assert again.value.code is WorkerBoundaryCode.PROGRESS_DELIVERY_FAILED
        assert runtime.calls==1 and tools.call_count==2 and snapshot(stored)==before
        assert isinstance(again.value.__cause__,IntegrationContractError)


def test_failed_skill_rejection_publication_keeps_original_delivery_failure_precedence():
    attempts=[]
    class Sink:
        async def publish(self,e):
            attempts.append(e)
            if len(attempts)==2:raise RuntimeError('backend')
    worker,job,actual,runtime,tools,sink,audit=setup(progress=Sink())
    with pytest.raises(WorkerBoundaryError) as caught:
        asyncio.run(worker.execute(replace(job,expected_semantic_hash='sha256:'+'0'*64)))
    assert caught.value.code is WorkerBoundaryCode.PROGRESS_DELIVERY_FAILED
    assert [e.state for e in attempts]==[ProgressState.STARTED,ProgressState.FAILED]
    assert runtime.calls==tools.call_count==0
