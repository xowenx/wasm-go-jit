import csv
import math
import statistics as st
from collections import Counter
from pathlib import Path

d = Path(__file__).resolve().parents[1] / "artifacts/p11"
rows = list(csv.DictReader((d / "samples.csv").open()))
assert len(rows) == 180


def pct(x):
    return " ".join(
        f"{v / 1e6:.3f}" for v in [st.median(x), sorted(x)[math.ceil(len(x) * 0.95) - 1]]
    )


for line in (d / "controls.log").read_text().splitlines():
    if "generation_ns" in line:
        print(line.split()[0], "generation ms p50 p95", pct(list(map(int, line.split()[2:]))))
for mode in ("elf", "full", "note"):
    data = [r for r in rows if r["mode"] == mode]
    assert Counter(r["position"] for r in data) == {"0": 20, "1": 20, "2": 20}
    assert len(set(r["order"] for r in data)) == 6
    print(mode, "n", len(data))
    for key in (
        "cold_ns",
        "init_ns",
        "header_ns",
        "host_hash_ns",
        "symbols_ns",
        "cache_ns",
        "types_ns",
        "itabs_ns",
    ):
        values = [int(r[key]) for r in data]
        print(key[:-3], "ms p50 p95", pct(values))
for m in ("full", "note"):
    for k in ("cold_ns", "init_ns"):
        delta = []
        for n in range(60):
            group = [r for r in rows if int(r["pair"]) == n]
            assert len(group) == 3 and len({r["order"] for r in group}) == 1
            times = {r["mode"]: int(r[k]) for r in group}
            delta.append(times["elf"] - times[m])
        print(
            "elf minus",
            m,
            k,
            "median_ms",
            round(st.median(delta) / 1e6, 3),
            "wins",
            sum(t > 0 for t in delta),
            "/",
            len(delta),
        )
