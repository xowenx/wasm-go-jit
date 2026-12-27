"""Host identity and dependency evidence without local path names."""

import json
import os
import platform
import subprocess as sp
import sys
from pathlib import Path

work = Path(sys.argv[1])
home = Path(__file__).resolve().parent
logs = work / "build"
out = work / "records/build"
out.mkdir(exist_ok=True, parents=True)
for f in logs.glob("*.build.log"):
    text = f.read_text().replace(str(Path(sys.executable)), "$PYTHON")
    modcache = sp.check_output(["go", "env", "GOMODCACHE"], text=True).strip()
    (out / f.name).write_text(text.replace(modcache, "$GOMODCACHE"))


def read(cmd):
    return sp.check_output(cmd.split(), text=True).strip()


def field(path):
    f = Path(path)
    return f.read_text().strip() if f.is_file() else None


print(
    json.dumps(
        dict(
            go=read("go version"),
            moon=[s.split(" /")[0] for s in read("moon version --all").splitlines()],
            node=read("node --version"),
            python=platform.python_version(),
            os=platform.system(),
            arch=platform.machine(),
            kernel=platform.release(),
            cpu=next(
                (
                    s.split(":", 1)[1].strip()
                    for s in (field("/proc/cpuinfo") or "").splitlines()
                    if s.startswith("model name")
                ),
                None,
            ),
            cpu_max=field("/sys/fs/cgroup/cpu.max"),
            memory_max=field("/sys/fs/cgroup/memory.max"),
            go_env={
                k: os.environ.get(k)
                for k in (
                    "CGO_ENABLED",
                    "GOMAXPROCS",
                    "GOAMD64",
                    "GOFLAGS",
                    "GOEXPERIMENT",
                    "GOTOOLCHAIN",
                    "GOENV",
                    "GOWORK",
                )
            },
        ),
        indent=2,
    )
)
