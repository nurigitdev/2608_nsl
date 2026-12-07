"""Frozen process classification; no production provider or pytest invocation."""
import json
from pathlib import Path
import sys
import time
sys.stdout.reconfigure(encoding='utf-8', newline='\n')
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from nsl.process_isolation import ProcessIsolatedRuntime

def echo(payload):return payload
def target_error(payload):raise RuntimeError('Bearer SYNTHETIC_TEST_ONLY')
def crash(payload):
    import os
    os._exit(23)
def sleep(payload):time.sleep(1);return payload
def invalid(payload):return 'not bytes'
def over(payload):return b'x'*4
def projection(r):
    return dict(status=r.status.value,payload_hex=None if r.payload is None else r.payload.hex(),exit_code=r.exit_code,error_code=r.error_code)
def emit(r):print(json.dumps(r,sort_keys=True,separators=(',',':')))

if __name__=='__main__':
    boundary=ProcessIsolatedRuntime(echo,max_payload_bytes=3)
    for i,frame in enumerate((None,b'',b'\x00',b'\x00abc',b'\x00\xff',b'\x01',b'\x01x',b'\x02',b'\x03',b'\xff')):
        for exit_code in (None,0,7,-9):
            r=boundary._without_frame(exit_code) if frame is None else boundary._from_frame(frame,exit_code)
            emit(dict(name=f'frame-{i}-exit-{exit_code}',kind='frame',frame_hex=None if frame is None else frame.hex(),exit_code=exit_code,max_payload_bytes=3,expected=projection(r)))
    for name,target in [('completed',echo),('target',target_error),('crashed',crash),('timeout',sleep),('invalid',invalid),('oversize',over)]:
        r=ProcessIsolatedRuntime(target,timeout_ms=50 if name=='timeout' else 5000,max_payload_bytes=3).execute(b'abc')
        # Native termination codes are platform observations, not stable codes.
        p=projection(r)
        if name=='timeout':p['exit_code']=None
        emit(dict(name='spawn-'+name,kind='spawn',expected=p,automatic_retries=0,live_write_calls=0))
    for field,values in [('timeout_ms',(0,1,2147483646,2147483647,2147483648)),('max_payload_bytes',(0,1,8388607,8388608,8388609))]:
        for value in values:
            try:ProcessIsolatedRuntime(echo,**{field:value});ok=True
            except ValueError:ok=False
            emit(dict(name=f'config-{field}-{value}',kind='config',field=field,value=value,expected_ok=ok))
