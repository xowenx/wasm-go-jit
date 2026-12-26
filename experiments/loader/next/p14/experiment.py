"""Rejects are first-class outcomes. Never time rejected modules as accepted."""

import csv
import hashlib
import os
import re
import shutil
import subprocess as sp
import sys
from pathlib import Path

src = Path(__file__).resolve().parent
w = Path(os.environ["NEXT"]) / "work/fourteen"
out = src.parent / "artifacts/p14"
logs = Path(os.environ["NEXT"]) / "logs"
node = shutil.which("node")
assert node is not None
env = dict(GOGC="100", GOMAXPROCS="4", PATH="/nonexistent", LANG="C")
ok = ["v8-default", "quick-compiler", "quick-interpreter", "wgc-interpreter", "wago-native"]
bad = ["wgc-compiler", "wazero-interpreter", "wazero-compiler"]


def run(key, mod, action):
    name, mode = key.split("-")
    if name == "v8":
        cmd = [node, "--expose-gc"]
        if action == "check":
            cmd += ["--trace-wasm-compilation-times"]
        cmd += [src / "v8.mjs", mod, action]
    else:
        cmd = [w / name / "probe", mode, mod, action]
    p = sp.run(cmd, stdout=sp.PIPE, stderr=sp.STDOUT, cwd=w, env=env, text=True, timeout=30)
    s = p.stdout
    if p.returncode:
        raise RuntimeError((key, mod, action, s[:1200]))
    assert hashlib.sha256((w / (mod + ".wasm")).read_bytes()).hexdigest() in s
    if key in bad:
        assert "REJECT compile" in s and "PASS" not in s
        assert (
            "not supported by the optimizing compiler" if key == "wgc-compiler" else "0x5e != 0x60"
        ) in s
        return s
    assert "PASS" in s
    if action == "check":
        assert "PASS cases=1602 independent_instances=true" in s
        assert len(re.findall("^trap ", s, re.MULTILINE)) == (2 if mod == "trap" else 0)
        if name == "v8":
            actual = set(re.findall(r"#(\d+) using Liftoff", s))
            assert actual == set("0123" if mod == "original" else "01234"), actual
        if name == "wago" and mod == "trap":
            assert s.count("typed=TrapBuiltin") == 2
    if name == "wago":
        assert "Required:true Exact:true" in s and re.search("code_bytes=[1-9]", s)
    if name == "quick":
        rows = [line for line in s.splitlines() if line.startswith("jit ")]
        assert rows and all("available=true" in line and "refused=map[]" in line for line in rows)
        assert "instr_exits=0" in rows[-1]
        count = 5 if mod == "trap" else 4
        if count == 5:
            assert "stage=after_traps" in rows[-1]
        assert (
            (f"compiled={count} " in rows[-1] and "interpreted=0 " in rows[-1])
            if mode == "compiler"
            else ("compiled=0 " in rows[-1] and f"interpreted={count} " in rows[-1])
        )
    return s


with (out / "engines.log").open("w") as f:
    for key in ok + bad:
        for mod in ("original", "trap"):
            text = run(key, mod, "check")
            print("==", key, mod, file=f)
            print(text, file=f, end="")
            print(key, mod, "PASS" if key in ok else "REJECT", flush=True)
if sys.argv[1:] == ["--check-only"]:
    sys.exit(0)
# Equal frequency in each position and a reversed round every five series.
with (out / "samples.csv").open("w", newline="") as f, (logs / "p14-hosts.log").open("w") as h:
    t = csv.writer(f, lineterminator="\n")
    t.writerow(
        "trial position engine compile_ns instantiate_ns first_ns load_ns state_ns work_ns compiled interpreted instr_exits optimized".split()
    )
    for key in ok:
        run(key, "original", "bench")
    for i in range(30):
        order = ok[i % 5 :] + ok[: i % 5]
        if i // 5 % 2:
            order.reverse()
        for pos, key in enumerate(order):
            text = run(key, "original", "bench")
            h.write(f"trial {i} position {pos} {key}\n" + text)
            numbers = list(map(int, re.search("^TIME (.*)$", text, re.MULTILINE)[1].split()))
            assert len(numbers) == 6 and min(numbers) > 0 and sum(numbers[:3]) == numbers[3]
            counts = [""] * 4
            if key.startswith("quick-"):
                last = [line for line in text.splitlines() if "stage=work_timed" in line][0]
                stats = dict(x.split("=") for x in last.split()[1:])
                counts = [stats[k] for k in ("compiled", "interpreted", "instr_exits", "optimized")]
            t.writerow([i, pos, key, *numbers, *counts])
        f.flush()
