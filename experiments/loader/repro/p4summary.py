import math
import re
import statistics
from collections import Counter
from pathlib import Path


def summarize(fn):
    log = fn.read_text()
    assert "runs complete" in log
    records = [line.split() for line in log.splitlines() if line.startswith("result ")]
    for name in ("dynamic", "static"):
        rows = [r for r in records if r[1] == name]

        def q(i, k=1e6):
            v = sorted(int(r[i]) / k for r in rows)
            return "%.3f/%.3f" % (statistics.median(v), v[math.ceil(0.95 * len(rows)) - 1])

        print(
            fn.stem,
            name,
            len(rows),
            q(5),
            q(6),
            q(7),
            q(8, 1e3),
            q(9, 1),
            sum(r[12] == "true" for r in rows),
        )
    if "cross" in fn.name:
        print(
            Counter(
                (name, pre, post)
                for name, pre, post in re.findall(r"inside (\w+) \d+ pre=(\w+) post=(\w+)", log)
            )
        )
    if "-trace" in fn.stem or "cross" in fn.name:
        lo, hi = [int(x, 16) for x in re.search(r"code=\[(0x\w+),(0x\w+)\)", log).groups()]
        eventfile = fn.with_name(fn.stem.replace("-trace", "") + ".events")
        events = re.split("(?m)(?=^M=)", eventfile.read_text())
        state, after, marked = "", False, False
        counts = Counter()
        offsets = set()
        for e in events:
            head = e.split("\n")[0]
            match = re.search(r'Category="(\w+)" Message="(\w+)"', head)
            if match:
                typ, kind = match.groups()
                if typ == "entering":
                    state, after, marked = kind, False, False
                elif typ == "postGC":
                    after = True
                elif typ == "returned":
                    state = ""
            if "RangeEnd" in head and "GC concurrent mark phase" in head:
                marked = True
            if (
                'Running->Runnable Reason="preempted"' not in head
                or "runtime.asyncPreempt @" not in e
            ):
                continue
            match = re.search(r"(dyn/spin|probe.local/lab/spin)\.Loop @ (0x\w+)", e)
            if not match:
                continue
            name, pc = match.groups()
            kind = "dynamic" if name.startswith("dyn/") else "static"
            if kind == "dynamic":
                assert lo <= int(pc, 16) < min(hi, lo + 38)
                offsets.add(int(pc, 16) - lo)
            counts[kind] += 1
            if state == kind and marked:
                counts[kind + "AfterMark"] += 1
            if state == kind and after:
                counts[kind + "AfterGC"] += 1
        print(
            "  asyncPreempt events (one count per transition)",
            dict(counts),
            "dynamic pc offsets",
            sorted(offsets),
        )


print(
    "median/nearest-rank p95 | n loop_ms late_ms GC_end_ms PauseTotalDelta_us peer_steps GC_end_before_timestamp_count"
)
for p in sorted(Path("logs").glob("p4-*.log")):
    if p.stem != "p4-driver":
        summarize(p)
