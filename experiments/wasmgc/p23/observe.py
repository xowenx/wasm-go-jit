"""Extra non-timing probe: print an existing baseline compilation error, preserve dispatch."""

import json
import subprocess as sp
import sys
from pathlib import Path

from measure import CASES, digest

build = Path(sys.argv[1]).resolve()
d = build / "dispatch"
overlay = json.loads((d / "overlay.json").read_text())
src = d / "jit_on.go"
key = next(k for k, v in overlay["Replace"].items() if Path(v) == src)
data = src.read_text()
needle = "countRefused(reason)"
if data.count(needle) != 1:
    raise RuntimeError("unexpected jit_on.go revision")
probe = d / "p23err.go"
probe.write_text(
    data.replace(
        needle,
        'fmt.Fprintf(os.Stderr, "refusal fn=%d reason=%s error=%v\\n",idx,reason,err)\n\t\t' + needle,
    )
)
overlay["Replace"][key] = str(probe)
new = d / "error-overlay.json"
new.write_text(json.dumps(overlay))
exe = build / "bin/errdiag"
sp.run(
    [
        "go",
        "build",
        "-trimpath",
        "-mod=readonly",
        "-tags=quickjs_jit,p15trace",
        "-overlay=" + str(new),
        "-modfile=" + str(d / "diag.mod"),
        "-o",
        exe,
        ".",
    ],
    cwd=build / "src/jd",
    check=True,
)
guest = build / "rules/wasm-gc/rules.wasm"
for _ in range(3):
    p = sp.run(
        [exe, "J-C", "p23", guest, "call", "rules", "0", CASES],
        capture_output=True,
        check=True,
        text=True,
        timeout=60,
    )
    print(
        json.dumps(
            dict(
                sha256=digest(guest), exe_sha256=digest(exe), stderr=p.stderr, row=json.loads(p.stdout)
            ),
            separators=(",", ":"),
        )
    )
