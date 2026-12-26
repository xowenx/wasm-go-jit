"""Matched new-module work, without extrapolating steady-state operation timings."""

import argparse
import csv
import os
import shutil
import subprocess as sp
import sys
from pathlib import Path
from statistics import median

if not __debug__:
    sys.exit("Run with assertions enabled")
src = Path(__file__).resolve().parent
cli = argparse.ArgumentParser(description=__doc__)
cli.add_argument(
    "directory", type=Path, help="output directory for --measure, otherwise existing results"
)
cli.add_argument("--measure", action="store_true", help="run in the P14 replay environment")
cli.add_argument(
    "--by-order", action="store_true", help="also split matched deltas by which engine ran first"
)
opt = cli.parse_args()
data = opt.directory / "series.csv"
summary = opt.directory / "series.txt"
cases = [(0, n) for n in (1, 4, 8, 12, 16, 32, 64, 128)] + [
    (1024, n) for n in (0, 8, 16, 32, 64, 128)
]
modes = ["compiler", "interpreter"]
fields = "block position pairs tasks mode first_ns total_ns balance checksum compiled interpreted optimized instr_exits".split()


def order():
    for block in range(30):
        j = block % len(cases)
        for index, (pairs, tasks) in enumerate(cases[j:] + cases[:j]):
            seq = modes if (block + cases.index((pairs, tasks))) % 2 == 0 else modes[::-1]
            for i, mode in enumerate(seq):
                yield block, index * 2 + i, pairs, tasks, mode


if opt.measure:
    w = Path(os.environ["NEXT"]) / "work/fourteen"
    build = w / "series"
    build.mkdir(exist_ok=True)
    for dep in ("go.mod", "go.sum"):
        shutil.copyfile(w / "quick" / dep, build / dep)
    shutil.copyfile(src / "series.go.txt", build / "main.go")
    sp.run(
        ["go", "build", "-mod=readonly", "-tags=quickjs_jit", "-o", "probe", "."],
        cwd=build,
        check=True,
        timeout=180,
    )
    env = dict(GOMAXPROCS="4", GOGC="100", PATH="/nonexistent", LANG="C")
    with data.open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(fields)
        for spec in order():
            _, _, pairs, tasks, mode = spec
            record = sp.check_output(
                [build / "probe", mode, str(pairs), str(tasks)],
                cwd=w,
                env=env,
                timeout=30,
                text=True,
            ).split()
            assert len(record) == 8
            writer.writerow([*spec, *record])


def work(seed):
    for _ in range(4096):
        seed = (seed * 1664525 + 1013904223) & 0xFFFFFFFF
    return (seed ^ (1 << 31)) - (1 << 31)


checks = [0]
for k in range(128):
    checks.append(checks[-1] + work(57 + k))
totals = {case: {} for case in cases}
starts = {case: {} for case in cases}
with data.open() as f:
    table = csv.DictReader(f)
    assert table.fieldnames == fields
    for spec, row in zip(order(), table, strict=True):
        block, pos, pairs, tasks, mode = spec
        assert None not in row and tuple(row.values())[:5] == tuple(map(str, spec))
        assert 0 < int(row["first_ns"]) < int(row["total_ns"])
        assert int(row["balance"]) == 32 * (pairs // 32) * (1 + pairs // 32)
        assert int(row["checksum"]) == checks[tasks]
        n = 2 + int(pairs > 0) + int(tasks > 0)
        assert (int(row["compiled"]), int(row["interpreted"])) == (
            (n, 0) if mode == "compiler" else (0, n)
        )
        assert 0 <= int(row["optimized"]) <= int(row["compiled"])
        assert int(row["instr_exits"]) == 0
        totals[pairs, tasks][block, mode] = int(row["total_ns"])
        if pos % 2 == 0:
            starts[pairs, tasks][block] = mode

lines = [
    "Per workload, 30 process pairs. Total time starts before CompileModule and includes used(0), then state pairs, then work(4096).",
    "pairs tasks compiler_p50_us interpreter_p50_us paired_delta_us compiler_wins",
]
by_order = ["pairs tasks runs_first paired_delta_us compiler_wins processes_per_mode"]
for pairs, tasks in cases:
    values = totals[pairs, tasks]
    assert len(values) == 60
    x, y = ([values[i, k] for i in range(30)] for k in modes)
    delta = [a - b for a, b in zip(x, y, strict=True)]
    for mode in modes:
        subset = [t for b, t in enumerate(delta) if starts[pairs, tasks][b] == mode]
        assert len(subset) == 15
        by_order.append(
            f"{pairs} {tasks} {mode} {median(subset) / 1e3:.3f} {sum(t < 0 for t in subset)} {len(subset)}"
        )
    lines.append(
        f"{pairs} {tasks} {median(x) / 1e3:.3f} {median(y) / 1e3:.3f} {median(delta) / 1e3:.3f} {sum(v < 0 for v in delta)}"
    )
report = "\n".join(lines) + "\n"
if opt.measure:
    summary.write_text(report)
else:
    assert summary.read_text() == report
print(report, end="")
if opt.by_order:
    print(*by_order, sep="\n")
