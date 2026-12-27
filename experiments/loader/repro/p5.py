"""The Python verifier builds its independent oracles BEFORE the candidate starts."""

import hashlib
import shutil
import statistics
import struct
import subprocess as sp
import tempfile
import time
from pathlib import Path

base = Path(__file__).resolve().parent
work = base / "work"
logs = base / "logs"
src = base / "src/target/experiments/compiler"
ref = work / "reference/ircompile"
env = dict(
    GOMAXPROCS="4",
    GOGC="100",
    HOME=str(work / "emptyhome"),
    GOAMD64="v1",
    CGO_ENABLED="0",
    LANG="C",
    PATH="/nonexistent",
)
(work / "emptyhome").mkdir(exist_ok=True)
raws = [(src / f"fixtures/{l}.wasm").read_bytes() for l in "AB"]


def compile_reference(d):
    frames = bytearray()
    durations = []
    with (logs / "p5-oracle.log").open("w") as log:
        for k in range(128):
            for j, template in enumerate(raws):
                raw = bytearray(template)
                raw[raw.index(bytes([0x41, 0x19, 0x6A])) + 1] = k
                pkg = "example.org/wasmjitlab/s" + hashlib.sha256(raw).hexdigest()
                (d / "input.wasm").write_bytes(raw)
                args = [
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
                ]
                start = time.perf_counter_ns()
                result = sp.run(
                    [ref] + args,
                    env={**env, "WASM_IR_PATH": "input.wasm"},
                    cwd=d,
                    capture_output=True,
                    timeout=12,
                )
                durations.append(time.perf_counter_ns() - start)
                if result.returncode:
                    raise RuntimeError(result.stderr)
                assert b"WASM-IR Eval" in result.stderr
                archive = (d / "guest.a").read_bytes()
                frames.extend(struct.pack("<I", len(archive)))
                frames.extend(archive)
                print(
                    "ref",
                    k,
                    j,
                    pkg,
                    len(archive),
                    hashlib.sha256(archive).hexdigest(),
                    durations[-1],
                    file=log,
                )
    print(
        "oracles",
        len(durations),
        "median_ns",
        statistics.median(durations),
        "p95_ns",
        sorted(durations)[243],
        flush=True,
    )
    return frames


def candidate(d, frames, label, trace):
    command = [work / "testlab", "sweep"]
    if trace:
        command = [
            shutil.which("strace"),
            "-f",
            "-o",
            logs / "p5.strace",
            "-e",
            "trace=%file,%process",
        ] + command
    with (logs / f"p5-{label}.log").open("wb") as log:
        res = sp.run(
            command, cwd=d, input=frames, stdout=log, stderr=sp.STDOUT, env=env, timeout=90
        )
    out = (logs / f"p5-{label}.log").read_text()
    if res.returncode:
        print(out[-1600:])
        raise SystemExit(res.returncode)
    assert "byte_identical=256 rejected=24 loaded=256" in out and not list(d.iterdir())
    print(label, out.splitlines()[-1])


with tempfile.TemporaryDirectory(dir=work / "tmp") as tmp:
    d = Path(tmp)
    shutil.copyfile(src / "guest.go.txt", d / "guest.go")
    frames = compile_reference(d)
    # Remove only this control's three disposable inputs/outputs. The candidate
    # runs in the now empty directory, receiving expected bytes solely to compare.
    for f in ("input.wasm", "guest.go", "guest.a"):
        (d / f).unlink()
    candidate(d, frames, "sweep", False)
    candidate(d, frames, "traced", True)
