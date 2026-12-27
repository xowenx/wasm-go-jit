"""Build probes through overlays. Keep the P0–P7 replay intact."""

import json
import os
import subprocess as sp
import sys
from pathlib import Path

base = Path(os.environ["GOROOT"]) / "src/cmd"
src = Path(__file__).resolve().parent
out = Path(os.environ["NEXT"]) / "work/nine"
out.mkdir(parents=True, exist_ok=True)
mode = sys.argv[1]
overlay = {}


def one(s, k, v):
    assert s.count(k) == 1, k
    return s.replace(k, v)


def put(k, data):
    p = out / (mode + "-" + k.replace("/", "-"))
    p.write_text(data)
    sp.run(["gofmt", "-w", p], check=True)
    overlay[str(base / k)] = str(p)


host = (base / "compile/host.go").read_text()
if mode == "probe":
    put("compile/host.go", one(host, 'case "p6":', 'case "p9":rawProbe()\ncase "p6":'))
    put("compile/p9.go", (src / "probe.go.txt").read_text())
elif mode in ("repair", "faults"):
    from repair import prepare

    prepare(base, src, host, one, put, mode == "faults")
else:
    raise ValueError(mode)
path = out / (mode + ".json")
path.write_text(json.dumps({"Replace": overlay}))
sp.run(
    ["go", "build", "-pgo=off", "-overlay", path, "-o", out / mode, "cmd/compile"],
    check=True,
    timeout=240,
)
