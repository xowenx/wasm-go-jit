import csv
import math
from collections import Counter
from pathlib import Path
from statistics import median

d = Path(__file__).resolve().parents[1] / "artifacts/p14"
data = list(csv.DictReader((d / "samples.csv").open()))
assert len(data) == 150
print("30 new processes per accepted configuration. Microseconds except state pair (ns).")
print(
    "engine compile_p50 inst_p50 first_p50 load_p50 load_p95 reserve_used_pair_p50_ns work4096_p50_us"
)
for key in sorted(set(x["engine"] for x in data)):
    g = [x for x in data if x["engine"] == key]
    assert Counter(x["position"] for x in g) == {str(k): 6 for k in range(5)}
    assert sorted(int(x["trial"]) for x in g) == list(range(30))

    def metric(k, scale=1000, q=0.5):
        values = sorted(int(r[k + "_ns"]) for r in g)
        return round(
            (median(values) if q == 0.5 else values[math.ceil(q * len(values)) - 1]) / scale, 3
        )

    print(
        key,
        *[metric(k) for k in ("compile", "instantiate", "first", "load")],
        metric("load", q=0.95),
        metric("state", 8192),
        metric("work", 32000),
    )

print("go-quickjs, compiler / interpreter per trial | median ratio and compiler wins")
for measure in ("load_ns", "state_ns", "work_ns"):
    ratio = []
    for trial in range(30):
        t = {x["engine"]: int(x[measure]) for x in data if int(x["trial"]) == trial}
        ratio.append(t["quick-compiler"] / t["quick-interpreter"])
    print(measure, round(median(ratio), 3), sum(x < 1 for x in ratio), "/", len(ratio))
