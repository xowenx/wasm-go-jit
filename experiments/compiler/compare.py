"""Compare every in-process .a with a fresh compilation of the same bytes."""
from pathlib import Path
import hashlib
import os
import subprocess
import sys

work = Path(sys.argv[1]).resolve()
modules = sorted(work.glob("m*.wasm"))
if len(modules) != 3:
    raise SystemExit("Expected all three Wasm fixtures")
labels = {(Path("fixtures") / f"{x}.wasm").read_bytes(): x for x in "ABC"}
for mod in modules:
    label = labels[mod.read_bytes()]
    target = mod.with_suffix(".a")
    ref = mod.with_suffix(".fresh.a")
    flags = [
        str(work / "ircompile"), "-o", str(ref),
        "-p", "example.org/wasmjitlab/" + mod.stem, "-lang=go1.27", "-complete",
        "-installsuffix", "dynlink", "-goversion", "go1.27.5", "-dynlink",
        "-importcfg", str(work / "deps.cfg"), "-pack", str(work / "guest.go")
    ]
    run = subprocess.run(flags, env={**os.environ, "WASM_IR_PATH": str(mod)},
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if run.returncode != 0:
        raise SystemExit(run.stdout.decode(errors="replace"))
    a = target.read_bytes()
    b = ref.read_bytes()
    if a != b:
        raise SystemExit(f"DIFFERENT {label}, lengths {len(a)}, {len(b)}, {target} vs {ref}")
    print(f"byte-identical label={label} archive_bytes={len(a)} sha256={hashlib.sha256(a).hexdigest()}")
