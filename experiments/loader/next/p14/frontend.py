import json
import os
import subprocess as sp
from pathlib import Path

d = Path(__file__).resolve().parent
w = Path(os.environ["NEXT"]) / "work/fourteen"
cc = Path(os.environ["GOROOT"]) / "src/cmd/compile"
base = (cc / "host.go").read_text()
assert base.count('case "p6":') == 1
(w / "host.go").write_text(base.replace('case "p6":', 'case "p14":probe14()\ncase "p6":'))
p = w / "overlay.json"
p.write_text(
    json.dumps(
        {
            "Replace": {
                str(cc / "host.go"): str(w / "host.go"),
                str(cc / "p14.go"): str(d / "frontend.go.txt"),
            }
        }
    )
)
sp.run(
    ["go", "build", "-pgo=off", "-overlay", p, "-o", w / "frontend", "cmd/compile"],
    check=True,
    timeout=180,
)
res = sp.run(
    [w / "frontend", "p14", "original.wasm", "trap.wasm"],
    cwd=w,
    text=True,
    stdout=sp.PIPE,
    check=True,
    timeout=20,
)
assert "PASS rejected=2 old=42 new=43" in res.stdout
(d.parent / "artifacts/p14/frontend.log").write_text(res.stdout)
