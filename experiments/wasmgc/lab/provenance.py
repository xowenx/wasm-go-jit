"""Small, non-identifying run manifest for the shared lab."""

import os
import platform
import subprocess as sp
import sys
from datetime import datetime, timezone
from pathlib import Path

from control import ROOT, dump, sha

BASE = "f5fe28dd422008bf2a535fdd05d874750181c35a51c9414bbe202f2c4a8a5e29"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def metadata(out, suites):
    def line(*args):
        return sp.check_output(args, cwd=ROOT, text=True).splitlines()[0]

    files = sorted(
        x
        for x in ROOT.rglob("*")
        if x.is_file()
        and x.relative_to(ROOT).parts[0] != "records"
        and "__pycache__" not in x.parts
        and not x.name.endswith(".pyc")
    )
    manifest = {str(f.relative_to(ROOT)): sha(f.read_bytes()) for f in files}
    cpu = Path("/sys/fs/cgroup/cpu.max")
    mem = Path("/sys/fs/cgroup/memory.max")
    setup = dict(
        timestamp_utc=now(),
        suites=suites,
        base=BASE,
        head=line("git", "rev-parse", "HEAD"),
        go=line("go", "version"),
        python=sys.version.split()[0],
        node=line("node", "--version"),
        v8=line("node", "-p", "process.versions.v8"),
        strace=line("strace", "--version"),
        platform=platform.system(),
        machine=platform.machine(),
        kernel=platform.release(),
        cpu_max=cpu.read_text().strip() if cpu.exists() else None,
        memory_max=mem.read_text().strip() if mem.exists() else None,
        affinity=len(os.sched_getaffinity(0)),
        guest=dict(GOMAXPROCS="4 unless P=1 specified", PATH="/nonexistent", GOGC=100),
        CGO_ENABLED=0,
        GOAMD64="v1",
        sources=manifest,
    )
    dump(out / "environment.json", setup)
