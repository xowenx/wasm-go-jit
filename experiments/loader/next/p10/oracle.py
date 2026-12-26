"""Compile each P5 reference externally in the path the isolated app will see."""

import hashlib
import os
import shutil
import struct
import subprocess as sp
from pathlib import Path

lab = Path(os.environ["LAB"])
work = Path(os.environ["NEXT"]) / "work/ten"
d = work / "rundir"
d.mkdir(exist_ok=True)
assert not list(d.iterdir()), "non-empty scratch directory"
src = lab / "src/target/experiments/compiler"
shutil.copyfile(src / "guest.go.txt", d / "guest.go")
fixtures = [(src / f"fixtures/{k}.wasm").read_bytes() for k in "AB"]
env = dict(
    GOMAXPROCS="4",
    GOGC="100",
    HOME=str(lab / "work/emptyhome"),
    GOAMD64="v1",
    CGO_ENABLED="0",
    LANG="C",
    PATH="/nonexistent",
    WASM_IR_PATH="input.wasm",
)
with (work / "expected.bin").open("wb") as framed, (work / "reference.tsv").open("w") as report:
    for i in range(256):
        raw = bytearray(fixtures[i % 2])
        raw[raw.index(bytes([0x41, 0x19, 0x6A])) + 1] = i // 2
        pkg = "example.org/wasmjitlab/s" + hashlib.sha256(raw).hexdigest()
        (d / "input.wasm").write_bytes(raw)
        p = sp.run(
            [
                lab / "work/reference/ircompile",
                "-o",
                "guest.a",
                "-p",
                pkg,
                "-lang=go1.27",
                "-complete",
                "-goversion",
                "go1.27.5",
                "-pack",
                "guest.go",
            ],
            env=env,
            cwd=d,
            capture_output=True,
            timeout=12,
            check=False,
        )
        if p.returncode or b"WASM-IR Eval" not in p.stderr:
            raise RuntimeError((i, p.stderr[:1000]))
        archive = (d / "guest.a").read_bytes()
        framed.write(struct.pack("<I", len(archive)))
        framed.write(archive)
        print(i + 1, len(archive), hashlib.sha256(archive).hexdigest(), sep="\t", file=report)
for name in ("guest.go", "guest.a", "input.wasm"):
    (d / name).unlink()
assert not list(d.iterdir())
