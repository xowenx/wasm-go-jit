"""All samples for latency. Paired comparisons use one median per new process."""

import csv
import math
from pathlib import Path
from statistics import median

out = Path(__file__).resolve().parents[1] / "artifacts/p12"
p = list(csv.DictReader((out / "processes.csv").open()))
s = list(csv.DictReader((out / "samples.csv").open()))
assert len(p) == 128 and len(s) == 4096
modes = ("00", "01", "10", "11")


def pct(values):
    return tuple(
        round(x / 1e3, 2)
        for x in (median(values), sorted(values)[math.ceil(len(values) * 0.95) - 1])
    )


pairs = {}
for label, n in [("bench12", 24), ("allocation12", 8)]:
    for i in range(n):
        runs = [r for r in p if r["run"] == label and int(r["pair"]) == i]
        assert set(r["mode"] for r in runs) == set(modes) and len(runs) == 4
        for r in runs:
            take = [x for x in s if all(x[k] == r[k] for k in ("run", "pair", "mode", "position"))]
            assert [int(x["idx"]) for x in take] == list(range(32))
            assert all(int(x["compile_ns"]) >= int(x["emit_ns"]) > 0 for x in take)
            assert int(r["activated"]) == 32 and int(r["reused"]) == 32 * int(r["mode"][1])
            for x in take:
                x["ready_ns"] = sum(
                    int(x[k + "_ns"]) for k in ["compile", "parse", "finalize", "instantiate"]
                )
            if label == "bench12":
                pairs[i, r["mode"]] = median(x["ready_ns"] for x in take)
for key in modes:
    rows = [x for x in s if x["run"] == "bench12" and x["mode"] == key]
    mem = [x for x in s if x["run"] == "allocation12" and x["mode"] == key]
    procs = [x for x in p if x["run"] == "bench12" and x["mode"] == key]
    print(
        "treatment",
        key,
        "direct",
        key[0],
        "reuse",
        key[1],
        "timed",
        len(rows),
        "instrumented",
        len(mem),
    )
    for col in ("compile_ns", "emit_ns", "parse_ns", "finalize_ns", "instantiate_ns", "ready_ns"):
        print(col[:-3], "us p50 p95", *pct([int(x[col]) for x in rows]))
    for col in ("compile_bytes", "compile_allocs", "loader_bytes", "loader_allocs"):
        print(col, "median", median(int(x[col]) for x in mem))
    print(
        "gc/32",
        median(int(x["gc_count"]) for x in procs),
        "bytes/op",
        round(median(int(x["bytes"]) for x in procs) / 32),
        "mallocs/op",
        round(median(int(x["allocs"]) for x in procs) / 32),
    )
for base, test in [("00", "01"), ("00", "10"), ("01", "11"), ("10", "11"), ("00", "11")]:
    ratios = [pairs[i, test] / pairs[i, base] for i in range(24)]
    print(
        test,
        "vs",
        base,
        "median paired change %",
        round((median(ratios) - 1) * 100, 2),
        "wins",
        sum(x < 1 for x in ratios),
        "/ 24",
    )
