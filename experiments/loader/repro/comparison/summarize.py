"""Validate raw paired observations. Percentiles use nearest rank except medians."""

import csv
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

base = Path(__file__).resolve().parents[1]
out = base / "logs"
d = Path(sys.argv[1]) if len(sys.argv) > 1 else out / "p7-pairs"
out = d.parent
plan = json.loads((d / "plan.json").read_text())
assert not json.loads((d / "failures.json").read_text())
assert len(plan["schedule"]) == 60 and len(list(d.glob("*.log"))) == 120


def pct(v):
    return sorted(v)[math.ceil(len(v) * 0.95) - 1]


def pair(v, scale=1e6):
    return f"{median(v) / scale:.4f}/{pct(v) / scale:.4f}"


allrows = []
obs = defaultdict(list)
history = {}
order_counts = Counter()
for i, order, sequence in plan["schedule"]:
    assert sorted(order) == list("ABC") and sorted(sequence) == ["mem", "plugin"]
    order_counts[order, sequence[0]] += 1
    for impl in sequence:
        p = d / f"{i:02d}-{impl}.log"
        lines = p.read_text().splitlines()
        assert lines[-1] == "PASS" and len(lines) == 11
        a, b, c, j, cold, status = lines[0].split()
        assert (a, b, c, int(j), status) == ("PROBE", impl, order, i, "0")
        assert lines[1] == f"FIRST {order[0]} {43 if order[0] == 'C' else 42}"
        assert lines[2].startswith("INIT ") and lines[-2].startswith("MEM ")
        init = int(lines[2].split()[1])
        rss, hwm, heap, maps, pcln = map(int, lines[-2].split()[1:])
        if impl == "mem":
            assert maps == 24576 and 0 < pcln < maps
        for key, x in [
            ("setup", init),
            ("rss", rss),
            ("hwm", hwm),
            ("heap", heap),
            ("mappings", maps),
            ("pcln", pcln),
        ]:
            obs[impl, key].append(x)
        for j, label in enumerate(order):
            row = lines[3 + j * 2].split()
            hits = lines[4 + j * 2].split()
            assert row[:2] == ["MISS", label] and hits[:2] == ["HIT", label] and len(hits) == 103
            ct, lt, rt, ready, first, rep, ar = map(int, row[2:])
            assert ct + lt + rt == ready and min(ct, lt, rt, first, rep) > 0
            if impl == "mem":
                assert ar > 0
            kind = "warm" if j else "first"
            if j == 0:
                obs[impl, label, "cold"].append(int(cold))
            for key, val in [
                ("compile", ct),
                ("link", lt),
                ("register", rt),
                ("ready", ready),
                ("eval1", first),
                ("evalN", rep / 10000),
            ]:
                obs[impl, label, kind, key].append(val)
            obs[impl, label, "hit"].extend(map(int, hits[2:]))
            history[impl, i, label] = (int(cold) if not j else ready, lt, ready)
            allrows.append(
                [
                    i,
                    impl,
                    order,
                    label,
                    j + 1,
                    kind,
                    int(cold) if not j else "",
                    init,
                    ct,
                    lt,
                    rt,
                    ready,
                    first,
                    rep,
                    ar if impl == "mem" else "",
                    rss,
                    hwm,
                    heap,
                    maps,
                    pcln if impl == "mem" else "",
                ]
            )
assert len(order_counts) == 12 and set(order_counts.values()) == {5}
with (out / "p7-samples.csv").open("w") as f:
    w = csv.writer(f)
    w.writerow(
        "pair engine order input position type cold_ns init_ns compile_ns link_ns register_ns ready_ns first_eval_ns repeat_10000_ns archive_bytes RSS_B peakRSS_B live_heap_B guest_map_B pcln_subset_B".split()
    )
    w.writerows(allrows)
print("60 pairs, 120 hosts, 360 loads. Median/p95 by nearest rank. All stage sums verified.")
print(
    "engine label type n  compile_ms link_ms register_publish_ms ready_ms first_eval_ns repeat_eval_ns  cold_ms_or_dash"
)
for impl in ["mem", "plugin"]:
    for label in "ABC":
        for kind, n in [("warm", 40), ("first", 20)]:
            assert len(obs[impl, label, kind, "link"]) == n
            print(
                impl,
                label,
                kind,
                n,
                *[
                    pair(obs[impl, label, kind, k], scale)
                    for k, scale in [
                        ("compile", 1e6),
                        ("link", 1e6),
                        ("register", 1e6),
                        ("ready", 1e6),
                        ("eval1", 1),
                        ("evalN", 1),
                    ]
                ],
                pair(obs[impl, label, "cold"]) if kind == "first" else "-",
            )
    print(
        impl,
        "n=60 init_ms",
        pair(obs[impl, "setup"]),
        "rss_MiB",
        pair(obs[impl, "rss"], 2**20),
        "VmHWM_MiB",
        pair(obs[impl, "hwm"], 2**20),
        "heap_MiB",
        pair(obs[impl, "heap"], 2**20),
        "mapped_B",
        pair(obs[impl, "mappings"], 1),
        "pcln_subset_B",
        pair(obs[impl, "pcln"], 1) if impl == "mem" else "-",
    )
    for label in "ABC":
        v = obs[impl, label, "hit"]
        print(impl, label, "cache_hits", len(v), "hit_ns", pair(v, 1))
for label in "ABC":
    for j in ("warm", "first"):
        ids = [i for i, order, _ in plan["schedule"] if (j == "first") == (order[0] == label)]
        mem = [history["mem", i, label] for i in ids]
        pl = [history["plugin", i, label] for i in ids]
        print(
            label,
            j,
            "paired endpoint wins",
            sum(m[0] < p[0] for m, p in zip(mem, pl)),
            "/",
            len(ids),
            "median paired speed ratio",
            round(median(p[0] / m[0] for m, p in zip(mem, pl)), 2),
            "link_under_1ms",
            sum(m[1] < 1e6 for m in mem),
            "ready_under_10ms",
            sum(m[2] < 1e7 for m in mem),
        )
