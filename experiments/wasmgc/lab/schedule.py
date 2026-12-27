"""Control GC/termination requests outside the guest. CPU quotas are not execution proof."""

import argparse
from itertools import product
from pathlib import Path
from statistics import median

from control import ALL, append, read, run, write_rows

# Durations are calibrated by backend for coverage. Do not rank these calls by wall time.
SIZES = {
    "I": (1_600_000, 65_536),
    "J-I": (12_000_000, 320_000),
    "J-C": (110_000_000, 384_000),
    "W-C": (120_000_000, 0),
    "L-I": (1_600_000, 16_384),
    "L-C": (30_000_000, 32_768),
    "L-Q": (120_000_000, 65_536),
}
EVENTS = ["gc", "cancel", "pre", "gc", "cancel"] + ["plain"] * 8


def plan(mode):
    for p, (idx, kind) in product([1, 4], enumerate(("work", "churn"))):
        n = SIZES[mode][idx]
        if not n:
            continue
        case = "dense" if idx else ("linear" if mode == "W-C" else "original")
        for k, ev in enumerate(EVENTS):
            for switch in ["on", "off"] if k % 2 else ["off", "on"]:
                size = n if ev != "plain" else n // 6
                yield p, kind, case, ev, switch, size


def measure(work, out, modes):
    out.mkdir(parents=True, exist_ok=False)
    for mode in modes:
        log = out / (mode + ".jsonl")
        for p, kind, case, ev, switch, size in plan(mode):
            r = run(
                work,
                mode,
                "sched",
                case,
                kind,
                ev,
                switch,
                size,
                procs=p,
                bench=ev == "plain",
                timeout=10,
            )
            append(log, r)
            if r["raw"]["status"] != "PASS":
                print(
                    mode,
                    kind,
                    ev,
                    switch,
                    r["raw"].get("error", r.get("stop", "unknown"))[:120],
                    flush=True,
                )
        print("completed", mode, flush=True)
    summarize(out, modes)


def summarize(out, modes):
    results = []
    for mode in modes:
        groups = {}
        for event, spec in zip(read(out / (mode + ".jsonl")), plan(mode), strict=True):
            p, kind, case, ev, switch, size = spec
            assert event["mode"] == mode and event["P"] == p and event["case"] == case
            assert event["args"] == [kind, ev, switch, size]
            r = event["raw"]
            bucket = groups.setdefault((p, kind), {}).setdefault(
                switch, {"gc": [], "cancel": [], "pre": [], "plain": []}
            )
            if r["status"] == "PASS":
                assert event["exit"] == 0
                assert r["close_on"] == (switch == "on")
                assert r.get("roots_after", 0) == 0
                if ev == "gc":
                    assert r["num_gc_delta"] >= 1
                    assert r["completed_during"] == (0 < r["window"]["Done"] < r["call_ns"])
                if ev == "pre":
                    assert r["after"] == ("rebuilt" if switch == "on" else "reused")
                    if mode.startswith("J-") and switch == "off":
                        assert r["context_canceled"]
            bucket[ev].append(r)
        for (p, kind), both in groups.items():
            a, b = both["on"]["plain"], both["off"]["plain"]
            gains = [
                x["call_ns"] / y["call_ns"]
                for x, y in zip(a, b, strict=True)
                if x["status"] == y["status"] == "PASS"
            ]
            for switch, events in both.items():

                def ok(k):
                    return [x for x in events[k] if x["status"] == "PASS"]

                gc = ok("gc")
                c = [x for x in ok("cancel") if x["requested_during"]]
                stops = [x for x in c if "returned_error" in x]
                pre = ok("pre")
                lat = [x["request_to_return_ns"] for x in stops]
                results.append(
                    dict(
                        mode=mode,
                        P=p,
                        kind=kind,
                        switch=switch,
                        n=SIZES[mode][kind == "churn"],
                        failures=sum(
                            x["status"] != "PASS" for series in events.values() for x in series
                        ),
                        gc_requests=sum(x["requested_during"] for x in gc),
                        gc_completions=sum(x["completed_during"] for x in gc),
                        cancel_in_call=len(c),
                        interrupts=len(stops),
                        cancel_us_p50=round(median(lat) / 1000, 3) if lat else "",
                        pre=("error/" if "returned_error" in pre[0] else "value/") + pre[0]["after"]
                        if pre
                        else "failure",
                        plain_pairs=len(gains),
                        on_over_off_p50=round(median(gains), 4) if gains else "",
                    )
                )
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("modes", choices=ALL, nargs="+")
    ap.add_argument("--measure", type=Path, help="prepared binary and input root")
    args = ap.parse_args()
    if args.measure:
        measure(args.measure, args.out, args.modes)
        write_rows(args.out / "summary.csv", summarize(args.out, args.modes))
    else:
        for row in summarize(args.out, args.modes):
            print(*row.values())

# Small calls may complete without reaching a periodic check. Do not turn this
# failure into a successful cancel. Store the exact call and rebuild outcome.
THRESHOLDS = (0, 1, 64, 998, 999, 1000, 1001, 2000, 4096)


def cutoff(work, out):
    out.mkdir(parents=True)
    for mode in ALL:
        for n in THRESHOLDS:
            name = "linear" if mode == "W-C" else "original"
            r = run(work, mode, "precancel", name, n)
            append(out / "events.jsonl", r)
    write_rows(out / "results.csv", cutoff_summary(out))


def cutoff_summary(out):
    results = []
    for r, (mode, n) in zip(read(out / "events.jsonl"), product(ALL, THRESHOLDS), strict=True):
        assert r["mode"] == mode and r["args"] == [n] and r["action"] == "precancel"
        g = r["raw"]
        if g["status"] == "PASS":
            assert g["closed"] and g["rebuilt"] and "cancel" in g["returned_error"]
        results.append(
            dict(
                mode=mode,
                n=n,
                status=g["status"],
                closed=g.get("closed", ""),
                rebuilt=g.get("rebuilt", ""),
                error=g.get("error", ""),
                returned=g.get("returned_error", ""),
            )
        )
    return results
