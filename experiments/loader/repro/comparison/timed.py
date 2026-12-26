import os
import resource
import shlex
import subprocess
import sys
import time

start = time.perf_counter_ns()
p = subprocess.run(sys.argv[2:], stdin=subprocess.DEVNULL, timeout=360)
t = time.perf_counter_ns() - start
print(
    "BUILD",
    sys.argv[1],
    "elapsed_ns",
    t,
    "exit",
    p.returncode,
    "maxrss_kib",
    resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
    "cache",
    os.environ.get("GOCACHE"),
    shlex.join(sys.argv[2:]),
    flush=True,
)
p.check_returncode()
