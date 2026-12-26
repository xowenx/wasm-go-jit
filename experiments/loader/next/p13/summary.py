"""Report medians of per-process medians. Count idle GC once per trial."""

import csv
from pathlib import Path
from statistics import median

out = Path(__file__).resolve().parents[1] / "artifacts/p13"
sizes = list(csv.DictReader((out / "sizes.csv").open()))
rows = list(csv.DictReader((out / "trials.csv").open()))
assert len(sizes) == 42 and len(rows) == 14 * len(sizes)
assert len({(x["round"], x["n"], x["width"]) for x in sizes}) == len(sizes)
groups = sorted(set((int(r["n"]), int(r["width"])) for r in sizes))
print("Median of per-process medians | 7 samples per position per process")
print(
    "N width modules processes text RX+RW pcln RSS_delta heap_delta load_ms lowVMAs idleGC_us | first,last: FuncForPC_ns capture_us symbolize_total_us growth_us warmed_us parkedGC_us"
)
for n, width in groups:
    subset = [x for x in sizes if int(x["n"]) == n and int(x["width"]) == width]
    assert len(subset) == 3
    trialsets = []
    for p in subset:
        assert int(p["modules"]) * width == n and int(p["text"]) == 96 * n
        assert p["excess"] == p["outside"] == "0"
        assert (
            int(p["rx"]) % (4096 * (n // width)) == 0 and int(p["rw"]) % (4096 * (n // width)) == 0
        )
        a = [r for r in rows if all(r[k] == p[k] for k in ("round", "n", "width"))]
        assert len(a) == 14 and len(set((r["trial"], r["where"]) for r in a)) == 14
        assert all(
            int(x["stack1"]) > int(x["stack0"]) and int(x["trace_ns"]) >= int(x["capture_ns"]) > 0
            for x in a
        )
        assert len(set((x["trial"], x["idle_gc_ns"]) for x in a)) == 7
        trialsets.append(a)

    def metric(field, key, scale=1000):
        return round(
            median(median(float(x[field]) for x in a if x["where"] == key) for a in trialsets)
            / scale,
            3,
        )

    def size(k):
        return median(int(r[k]) for r in subset)

    def mapping(x):
        return int(x["rx"]) + int(x["rw"])

    print(
        n,
        width,
        n // width,
        len(subset),
        size("text"),
        median(map(mapping, subset)),
        size("pcln"),
        median(int(p["rss_end"]) - int(p["rss_base"]) for p in subset),
        size("heap_delta"),
        round(size("load_ns") / 1e6, 3),
        size("low_vma_delta"),
        metric("idle_gc_ns", "first"),
        end="",
    )
    for where in ("first", "last"):
        print(
            " |",
            metric("lookup_ns", where, 1),
            *[
                metric(k, where)
                for k in ("capture_ns", "trace_ns", "grow_ns", "warm_ns", "parked_gc_ns")
            ],
            end="",
        )
    print()
print(
    "growth observations",
    len(rows),
    "byte ranges",
    sorted(set((r["stack0"], r["stack1"]) for r in rows)),
)
print(
    "P6 empty budget (128 slots, 1048576 bytes). N width modules/version worst_bytes/version complete_versions"
)
for n, width in groups:
    b = max(
        int(r["rx"]) + int(r["rw"]) for r in sizes if int(r["n"]) == n and int(r["width"]) == width
    )
    m = n // width
    print(n, width, m, b, min(128 // m, (1 << 20) // b))
