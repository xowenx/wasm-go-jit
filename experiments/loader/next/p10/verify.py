"""Separate process per run, only mount /app, procfs, and an empty working directory."""

import gzip
import hashlib
import os
import re
import shutil
import subprocess as sp
import sys
from collections import Counter
from pathlib import Path

nextdir = Path(os.environ["NEXT"])
w = nextdir / "work/ten"
out = Path(__file__).resolve().parents[1] / "artifacts/p10"
out.mkdir(exist_ok=True, parents=True)
args = [
    "bwrap",
    "--unshare-pid",
    "--ro-bind",
    "APP",
    "/app",
    "--proc",
    "/proc",
    "--dir",
    str(w / "rundir"),
    "--chdir",
    str(w / "rundir"),
    "--clearenv",
    "--setenv",
    "GOMAXPROCS",
    "4",
    "--setenv",
    "GOGC",
    "100",
    "--setenv",
    "PATH",
    "/nonexistent",
    "--",
    "/app",
]
# The reference stream is used only by the diagnostic sweep. Check that a
# one-byte discrepancy is detected at the exact offset before loading it.
n = int((w / "reference.tsv").read_text().splitlines()[0].split()[1])
first = bytearray((w / "expected.bin").read_bytes()[: n + 4])
assert int.from_bytes(first[:4], "little") == n
first[-1] ^= 1
cmd = [str(w / "normal") if x == "APP" else x for x in args] + ["sweep"]
probe = sp.run(cmd, input=first, stdout=sp.PIPE, stderr=sp.STDOUT, timeout=25, check=False)
body = probe.stdout.decode()
reason = f"mismatch k=0 j=0 len={n} ref={n} off={n - 1}"
assert (
    probe.returncode != 0 and reason in body and "archive idx=" not in body and "PASS" not in body
)
(out / "mismatch.log").write_text(body.splitlines()[0] + "\n")
if sys.argv[1:] == ["--mismatch-only"]:
    sys.exit(0)
deps = (w / "deps").read_text().splitlines()
assert (
    "example.org/normalapp" in deps and "cmd/compile" not in deps and "cmd/compile/jitlab" in deps
)
assert not set(deps) & {"runtime/cgo", "plugin"}
stock = (nextdir / "logs/stock.log").read_text().splitlines()[0].split(" (")[0]
assert "is not in std" in stock
shutil.copyfile(w / "inventory.txt", out / "overlay.txt")
shutil.copyfile(w / "deps", out / "deps.txt")
shutil.copyfile(w / "reference.tsv", out / "reference.tsv")
print("stock", stock)
print(
    "private packages cmd/compile/internal + cmd/internal",
    sum(bool(re.match("cmd/(compile/)?internal/", k)) for k in deps),
)
print("loader packages", sum(k.startswith("cmd/labloader/") for k in deps))
for f in ("normal", "stripped"):
    blob = (w / f).read_bytes()
    print(f, "exe", len(blob), hashlib.sha256(blob).hexdigest())
    raw = sp.check_output(["readelf", "-SW", w / f]).decode()
    assert (".symtab" in raw) == (f == "normal")
    assert "NEEDED" not in sp.check_output(["readelf", "-d", w / f]).decode()

for name, actions in [
    ("api", ["api"]),
    ("stripped", ["api"]),
    ("normal", ["p7check", "normal"]),
    ("noinline", ["p7check", "noinline"]),
    ("sweep", ["sweep"]),
    ("trace", ["sweep"]),
]:
    exe = w / ("stripped" if name == "stripped" else "normal")
    cmd = [str(exe) if x == "APP" else x for x in args] + actions
    trace = nextdir / "logs" / ("p10-" + name + ".trace")
    if name in ("normal", "trace"):
        cmd = [
            "strace",
            "-f",
            "-qq",
            "-s",
            "256",
            "-e",
            "trace=%file,%process",
            "-o",
            str(trace),
        ] + cmd
    frames = (w / "expected.bin").read_bytes() if actions[0] == "sweep" else b""
    p = sp.run(cmd, input=frames, stdout=sp.PIPE, stderr=sp.STDOUT, timeout=150)
    raw = p.stdout.decode()
    (nextdir / "logs" / ("p10-" + name + ".log")).write_text(raw)
    print(
        name,
        "exit",
        p.returncode,
        raw.splitlines()[-1] if p.returncode == 0 else raw.splitlines()[0],
        flush=True,
    )
    if name == "stripped":
        assert p.returncode != 0 and "not found function:runtime.lock" in raw and "api A" not in raw
        (out / "stripped.log").write_text(raw.splitlines()[0] + "\n")
        continue
    assert p.returncode == 0 and "PASS" in raw
    (out / f"{name}.log").write_text("\n".join(x.rstrip() for x in raw.splitlines()) + "\n")
    if name == "api":
        assert "PASS API escaped_B=102" in raw
    if actions[0] == "p7check":
        assert re.findall(r"check label=(\w) result=(\d+) allocs_per_eval=(\d+)", raw) == [
            ("A", "42", "0"),
            ("B", "42", "1"),
            ("C", "43", "1"),
        ]
        assert (
            "publish old_inflight_B=42 new_C=43 old_held=17 new_held=88" in raw
            and "compiled=3 cache_hits=1 result=42" in raw
        )
    if actions[0] == "sweep":
        ref = [tuple(x.split()) for x in (w / "reference.tsv").read_text().splitlines()]
        records = re.findall(
            r"archive idx=(\d+) k=(\d+) layout=(\d+) sha=(\w+) bytes=(\d+) ns=(\d+)", raw
        )
        assert len(ref) == len(records) == 256 and len(set(re.findall(r"pid=(\d+)", raw))) == 1
        assert sorted(Counter(re.findall("err=Wasm IR: (.*)", raw)).values()) == [4] * 6
        for i, (idx, k, j, h, n, _) in enumerate(records):
            assert (
                (idx, n, h) == ref[i] and int(idx) == i + 1 and int(k) == i // 2 and int(j) == i % 2
            )
        assert "byte_identical=256 rejected=24 loaded=256" in raw
    if name in ("normal", "trace"):
        lines = trace.read_text().splitlines()
        (start,) = [i for i, line in enumerate(lines) if 'execve("/app",' in line]
        lines = lines[start:]
        (out / f"{name}.trace.gz").write_bytes(
            gzip.compress(("\n".join(lines) + "\n").encode(), mtime=0)
        )
        stats = [x for x in lines if "newfstatat(" in x]
        assert stats and all(
            'AT_FDCWD, "."' in x or f'AT_FDCWD, "{w / "rundir"}"' in x for x in stats
        )
        procs = [x for x in lines if re.search(r"\b(execve|execveat|fork|vfork)\(", x)]
        assert len(procs) == 1
        clones = [x for x in lines if re.search(r"\bclone3?\(", x)]
        assert all("CLONE_THREAD" in x for x in clones)
        files = [
            x for x in lines if re.search(r"\b(open(at|at2)?|creat|unlink(at)?|readlink(at)?)\(", x)
        ]
        assert not any(
            re.search(
                r'guest\.go|\.a"|\.so"|\.wasm"|O_WRONLY|O_RDWR|O_CREAT|O_TRUNC|/bin/(go|gcc)|/go/pkg',
                x,
            )
            for x in files
        )
        assert any('"/app"' in line and "open" in line for line in files)
        print(
            "after app exec: extra exec/fork=0 thread calls=",
            len(clones),
            "directory stats=",
            len(stats),
            "open/readlink/create/unlink calls=",
            len(files),
        )
        (out / (name + "-files.log")).write_text("\n".join(procs + files) + "\n")
assert not list((w / "rundir").iterdir())
