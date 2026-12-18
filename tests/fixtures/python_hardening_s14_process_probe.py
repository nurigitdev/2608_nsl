"""Maintenance observation, separate from the frozen process generators/corpus."""
from dataclasses import asdict
import json
from pathlib import Path
import sys
from threading import Thread
import time

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from nsl.process_isolation import ProcessIsolatedRuntime, pending_process_cleanups


def echo(payload):
    return payload


def delayed_exit(payload):
    Thread(target=time.sleep,args=(3,),daemon=False).start()
    return payload


if __name__ == '__main__':
    rows=[]
    for name,target in [('ordinary',echo),('result_ready_before_child_exit',delayed_exit)]:
        start=time.monotonic()
        result=ProcessIsolatedRuntime(target,timeout_ms=1500).execute(b'completed')
        rows.append({'name':name,'timeout_ms':1500,'cleanup_timeout_ms':5000,
            'elapsed_ms':round((time.monotonic()-start)*1000,2),'status':result.status.value,
            'payload_hex':None if result.payload is None else result.payload.hex(),
            'exit_code':result.exit_code,'error_code':result.error_code,
            'cleanup':asdict(result.cleanup),'pending_handle':result.cleanup_handle is not None,
            'live_write_calls':0,'automatic_retries':0})
    assert not pending_process_cleanups()
    print(json.dumps(rows,sort_keys=True))
