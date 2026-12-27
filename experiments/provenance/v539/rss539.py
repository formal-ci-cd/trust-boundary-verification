"""Invoked only by the timed replay. Measure the solver child, not the Python wrapper."""

import json
import os
import signal
import sys
import time

exe = os.environ["REAL_SOLVER"]
start = time.perf_counter_ns()
pid = os.posix_spawn(exe, [exe, *sys.argv[1:]], os.environ)


def relay(sig, frame):
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        pass


signal.signal(signal.SIGTERM, relay)
_, status, usage = os.wait4(pid, 0)
code = os.waitstatus_to_exitcode(status)
with open(os.environ["RSS_FILE"], "a") as f:
    print(
        json.dumps(
            {
                "ms": round((time.perf_counter_ns() - start) / 1e6, 3),
                "bytes": usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024),
                "exit": code,
            }
        ),
        file=f,
    )
sys.exit(code if code >= 0 else 128 - code)
