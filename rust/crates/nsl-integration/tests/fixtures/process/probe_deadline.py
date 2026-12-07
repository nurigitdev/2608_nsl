"""Read-only process isolation observation against an independently exported Oracle.

No provider, network, mutable baseline or pytest regression invocation.
Run in a subprocess with an external bounded guard.
"""
import json
from pathlib import Path
import sys
import threading
import time

sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
from nsl.process_isolation import ProcessIsolatedRuntime

def echo(payload):
    return payload

def delayed_exit(payload):
    threading.Thread(target=time.sleep, args=(3,), daemon=False).start()
    return payload

if __name__ == '__main__':
    rows = []
    for name, target in [('ordinary', echo), ('result_ready_before_child_exit', delayed_exit)]:
        start = time.monotonic()
        result = ProcessIsolatedRuntime(target, timeout_ms=1500).execute(b'completed')
        elapsed = time.monotonic() - start
        rows.append(dict(name=name, timeout_ms=1500, elapsed_ms=round(elapsed*1000, 2),
                         status=result.status.value, exit_code=result.exit_code,
                         error_code=result.error_code, payload_hex=result.payload.hex() if result.payload is not None else None,
                         exceeded_configured_timeout=elapsed>1.5, live_write_calls=0))
    print(json.dumps(rows, sort_keys=True))
