"""One host per treatment. Calibrate last-PC timing independently of chain length."""

import csv
import os
import shutil
import subprocess as sp
from pathlib import Path

src = Path(__file__).resolve().parent
w = Path(os.environ["NEXT"]) / "work/thirteen"
out = src.parent / "artifacts/p13"
out.mkdir(exist_ok=True, parents=True)
env = dict(GOMAXPROCS="1", GODEBUG="adaptivestackstart=0", PATH="/nonexistent", GOGC="100")
shutil.copyfile(w / "archives.txt", out / "archives.txt")


def invoke(exe, n, width, sizing=False):
    cmd = [w / exe, str(n), str(width)] + (["inspect"] if sizing else [])
    p = sp.run(cmd, stdout=sp.PIPE, stderr=sp.STDOUT, text=True, cwd=w, env=env, timeout=300)
    if p.returncode:
        raise RuntimeError((cmd, p.stdout[:800]))
    lines = p.stdout.splitlines()
    if sizing:
        assert len(lines) == 1
    else:
        assert lines[-1] == "PASS" and len(lines) == 23
    return lines


def fields(line):
    return dict(x.split("=") for x in line.split()[1:])


with (out / "boundary.log").open("w") as f:
    for width in (1, 16, 128, 512, 2048, 10000):
        for exe in ("original", "bound"):
            line = invoke(exe, width, width, True)[0]
            data = fields(line)
            assert int(data["text"]) == 96 * width
            assert int(data["outside"]) == int(exe == "original" and width in (128, 512, 2048))
            print(exe, line, file=f)
cases = [(n, k) for n in [128, 512, 2048] for k in dict.fromkeys([1, 16, 128, n])]
with (
    (out / "sizes.csv").open("w", newline="") as sf,
    (out / "trials.csv").open("w", newline="") as tf,
):
    a = b = None
    for rnd in range(6):
        order = (
            cases[4 * rnd :] + cases[: 4 * rnd]
            if rnd < 3
            else [(10000, 1), (10000, 16), (10000, 10000)]
        )
        if rnd >= 3:
            order = order[rnd - 3 :] + order[: rnd - 3]
        for n, width in order:
            print("run", rnd, n, width, flush=True)
            raw = invoke("bound", n, width)
            size = {"round": rnd, **fields(raw[0])}
            assert int(size["modules"]) * width == n and int(size["text"]) == n * 96
            assert size["outside"] == size["excess"] == "0"
            if not a:
                a = csv.DictWriter(sf, size.keys(), lineterminator="\n")
                a.writeheader()
            a.writerow(size)
            sf.flush()
            idle = {}
            for line in raw[1:-1]:
                row = fields(line)
                if line.startswith("idle "):
                    idle[row["trial"]] = row["gc_ns"]
                    continue
                assert int(row["stack1"]) > int(row["stack0"])
                v = dict(round=rnd, n=n, width=width, **row, idle_gc_ns=idle[row["trial"]])
                if not b:
                    b = csv.DictWriter(tf, v.keys(), lineterminator="\n")
                    b.writeheader()
                b.writerow(v)
            tf.flush()
