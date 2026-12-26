"""Control for the same MoonBit application compiled for linear memory."""

import os
import shutil
import subprocess as sp
from hashlib import sha256
from pathlib import Path

src = Path(__file__).resolve().parent
w = Path(os.environ["NEXT"]) / "work/fourteen"
blob = (w / "linear.wasm").read_bytes()
assert blob == (src / "../../../syscall/wasm/limit.wasm").read_bytes()
digest = sha256(blob).hexdigest()
assert digest == "d237829c15962b74120af91574acd11593d41507dd11e3f12b29fcd4cdecfe2d"
env = dict(GOGC="100", GOMAXPROCS="4", PATH="/nonexistent", LANG="C")
with (src.parent / "artifacts/p14/linear.log").open("w") as f:
    print("cmp repo=limit.wasm target=wasm bytes=", len(blob), "sha256=", digest, file=f)
    for key in (
        "v8-default",
        "quick-compiler",
        "quick-interpreter",
        "wgc-interpreter",
        "wgc-compiler",
        "wazero-interpreter",
        "wazero-compiler",
        "wago-native",
    ):
        name, mode = key.split("-")
        cmd = (
            [shutil.which("node"), "--expose-gc", src / "v8.mjs"]
            if name == "v8"
            else [w / name / "probe", mode]
        )
        log = sp.check_output(
            cmd + ["linear", "check"], env=env, text=True, cwd=w, stderr=sp.STDOUT, timeout=30
        )
        assert digest in log and "PASS cases=1602 independent_instances=true" in log
        assert "REJECT" not in log
        print("==", key, file=f)
        print(log, file=f, end="")
