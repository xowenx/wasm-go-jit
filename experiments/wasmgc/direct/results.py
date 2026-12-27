"""Validate the archived JSONL streams and reproduce CSVs without a Go build."""

import argparse
import csv
import gzip
import json
from pathlib import Path

COMMON = ("original trap nodes explicit dense pressure startfail objects objects-limit "
          "small small-383 small-384 small-jit cold cold-4096 cold-256 wrong").split()
EXTRA = "exits osr tiers tiers-limit".split()
COUNTERS = ("Compiled Interpreted Optimized Refused OptRefused InstrExits OSR Dropped "
            "DroppedReplaced BaselineTime OptTime PlaceTime InterpTime").split()
EXITS = "Return Trap Poll TierUp Alloc Op Instr Other".split()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def only(rows, kind):
    match, = (r for r in rows if r["event"] == kind)
    return match


def classify(entries, stats):
    require(entries, "missing dispatches")
    for fn, c in entries.items():
        require(c["Dispatch"] == c["Interpreter"] + c["Native"], f"unresolved dispatch {fn}")
        require(c["OSR"] <= c["Interpreter"], f"unmatched OSR {fn}")
        require(sum(c[k] for k in EXITS) == c["Native"] + c["OSR"] + c["Resumed"],
                f"unmatched EnterAt return {fn}")
    native = sum(c["Native"] for c in entries.values())
    interp = sum(c["Interpreter"] for c in entries.values())
    osr = sum(c["OSR"] for c in entries.values())
    instr = sum(c["Instr"] for c in entries.values())
    require(bool(instr) == bool(stats["InstrExits"]), "instruction exit counters disagree")
    require(osr == stats["OSR"], "OSR counters disagree")
    if osr:
        return "mixed-OSR"
    if native and (interp or instr):
        return "mixed"
    return "native" if native else "interpreter"


def inspect(case, mode, diagnostic, rows):
    require(rows[0]["mode"] == mode and rows[0]["diagnostic"] == diagnostic, "unexpected host")
    if case == "wrong":
        bad = only(rows, "model")
        require((bad["case"], bad["instance"], bad["name"], bad["got"], bad["want"]) ==
                (0, 0, "used", -2, -1) and rows[-1]["event"] == "failure", "wrong-result control missed")
        if diagnostic:
            info = only(rows, "exports")
            index = info["functions"][bad["name"]]
            require(bad["body_offset"] == info["body_offsets"][str(index)], "missing negative control location")
        return "detected", "negative-control"
    require(rows[-1] == {"event": "end", "status": "checked"}, "incomplete stream")
    stages = {r["stage"]: r for r in rows if r["event"] == "sample"}
    require(all(r["jit_available"] for r in stages.values()), "JIT not built")
    stats = stages["closed"]["stats"]
    actual, outcome = "counters-only", "pass"
    if diagnostic:
        entries = stages["closed"]["entries"]
        actual = classify(entries, stats)
        expected = "interpreter" if mode == "J-I" else {
            "exits": "mixed", "cold-4096": "mixed", "cold-256": "interpreter", "small-jit": "interpreter", "osr": "mixed-OSR",
        }.get(case, "native")
        require(actual == expected, f"execution mode {actual}, expected {expected}")
        if actual == "interpreter":
            require(stats["Compiled"] == stats["Optimized"] == stats["OSR"] == 0,
                    "interpreter configuration entered JIT")
        if actual == "native":
            require(not stats["Refused"] and not stats["Interpreted"] and not stats["InstrExits"],
                    "unexpected fallback detected")
            for name, idx in only(rows, "exports")["functions"].items():
                if case in ("tiers", "tiers-limit") and name != "work":
                    continue
                require(entries[str(idx)]["Native"] > 0, f"{name} missing native hit")
        for item in rows:
            if item["event"] == "release":
                require(item["unverified"] == 0, item)
    if case in ("original", "trap", "exits"):
        if case == "exits":
            require(rows[0]["exits"] == "all" and stats["InstrExits"] > 0, "exit control missing")
            if diagnostic:
                require(sum(c["Instr"] for c in entries.values()) > stats["InstrExits"] and
                        not any(c["Interpreter"] for c in entries.values()), "exit control path")
        seq = [r for r in rows if r["event"] == "model"]
        require([r["case"] for r in seq] == list(range(1602)) and
                all(r["got"] == r["want"] for r in seq), "model disagreement")
        require([r["index"] for r in rows if r["event"] == "bounds"] ==
                ([32, -1] if case == "trap" else []), "bounds sequence")
        require(only(rows, "rebuild")["fresh"] == [7] + [0] * 31, "wrong replacement")
        counter = "Compiled" if mode == "J-C" else "Interpreted"
        require(stages["model-complete"]["stats"][counter] == 4 and
                stats[counter] == (5 if case == "trap" else 4), "lazy function preparation")
        if case == "trap":
            require(stages["bounds-32"]["stats"][counter] == 5, "trap_access stage")
        if diagnostic:
            require(only(rows, "release")["active"] == 2, "live peer missing")
    elif case in ("nodes", "explicit"):
        traps = [r for r in rows if r["event"] == "trap"]
        require([t["call"] for t in traps] == list(range(1, 513)) and
                all(t["error"] == "unreachable" and t["phases"] == 0 and t["hash"] == 1295462523
                    for t in traps), "trap sequence")
        require([(r["call"], r["result"], r["hash"]) for r in rows if r["event"] == "normal"] ==
                [(0, 42, 1295462523), (513, 42, -1100062597)], "hash or result")
        phases = [r for r in rows if r["event"] == "phase"]
        require([r["phase"] for r in phases] == list(range(1, 7)) * 2, "phases")
        if diagnostic:
            w = only(rows, "trap-window")
            require(all(r["active_slots"] == 0 for r in traps) and
                    all(r["live"] == 2 for r in phases if r["phase"] < 5) and
                    w["distinct_cycles"] == 512 and w["weak_before_then_after_gc"][-1] == 0,
                    "unverified ring lifetime")
            require(entries[str(only(rows, "exports")["functions"]["probe"])]["Dispatch"] == 514,
                    "probe dispatches")
    elif case in ("dense", "pressure"):
        q = only(rows, "overlap")
        inside = [w for w in q["windows"] if q["start_ns"] < w["RequestNS"] < w["DoneNS"] < q["end_ns"]]
        require(len(inside) == q["inside"] > 0, "no verified GC overlap")
        r = only(rows, "dense")
        require((r["allocs"], r["last"], r["result"]) == (1000002, 1000045, 914896832), r)
        if diagnostic:
            require(only(rows, "hold-one")["weak_live"] == 2 and
                    any(w["PriorLive"] == 0 for w in inside), "weak control or in-call release missing")
    elif case.startswith("small"):
        q = only(rows, "small")
        reject = mode == "J-C" and case == "small-383"
        require(q["memory_limit"] == reject and (reject or q["result"] == [42]), q)
        if reject:
            outcome = "object-limit-rejection"
            if diagnostic:
                last = stages["result"]["meter"]["Last"]
                require(last == {"At": 43, "Each": 48, "Batch": 8, "Denied": 384}, last)
    elif case == "objects-limit":
        q = only(rows, "hoard")
        require(q["memory_limit"] and not q["closed"] and 0 < q["committed"] < q["requested"], q)
        outcome = "object-limit-recovered"
    elif case == "startfail":
        require([r["attempt"] for r in rows if r["event"] == "start-rejected"] == [0, 1],
                "start retry")
        outcome = "start-trap"
    if mode == "J-C" and case in ("small-jit", "cold-256"):
        require(stats["Refused"]["budget"] > 0 and stats["Compiled"] == 0, "expected fallback")
        outcome = "budget-fallback"
        if diagnostic:
            meter = stages["started"]["meter"]
            require(meter["Held"] == meter["JIT"]["Tables"] > meter["Limit"], meter)
            outcome = "tables-over-limit"
    if mode == "J-C" and case == "cold-4096" and diagnostic:
        def resident(stage):
            return set(stages[stage]["meter"]["Native"])
        early, retry, final = map(resident, ("pressure", "retry-f23", "revisit"))
        require(0 in early & retry & final and 23 in retry - early and (early - retry) & final,
                f"eviction or recompile unverified: {early} {retry} {final}")
    if case == "tiers" and diagnostic:
        require(entries["0"]["OptNative"] > 0, "optimized body not entered")
    if case == "tiers-limit":
        require(stats["OptRefused"]["budget"] > 0 and not stats["Interpreted"], stats)
    return outcome, actual


def table(path, rows):
    if not rows:
        return
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def highlights(label, rows):
    for r in rows:
        kind = r["event"]
        if kind == "trap" and r["call"] not in (1, 511, 512):
            continue
        if kind in {"phase", "normal", "trap", "trap-window", "release", "hold-one", "overlap",
                    "book", "dense", "hoard", "small", "null", "bounds", "start-rejected", "failure"}:
            yield dict(run=label, event=kind, detail=json.dumps(
                {k: v for k, v in r.items() if k not in ("event", "windows")}, separators=(",", ":")))


def expected_input(case):
    if case in ("tiers", "tiers-limit", "osr", "exits", "wrong"):
        return "original"
    if case == "pressure":
        return "dense"
    return case.split("-")[0]


def summarize(folder, dest=None):
    dest = dest or folder
    inputs = json.loads((folder / "inputs.json").read_bytes())
    known = {v["sha256"]: k for k, v in inputs.items()}
    report, stats, dispatches, details, errors = [], [], [], [], {}
    for binary in ("plain", "diag"):
        for mode in ("J-I", "J-C"):
            for case in COMMON + (EXTRA if mode == "J-C" else []):
                label = f"{binary}-{mode}-{case}"
                path = folder / "raw" / (label + ".jsonl.gz")
                try:
                    with gzip.open(path) as f:
                        rows = list(map(json.loads, f))
                    q = rows[0]
                    name = known[q["sha256"]]
                    require(name == expected_input(case) and q["bytes"] == inputs[name]["bytes"],
                            "unexpected input digest or length")
                    result, actual = inspect(case, mode, binary == "diag", rows)
                    details.extend(highlights(label, rows))
                    report.append(dict(run=label, input=name, sha256=q["sha256"], result=result,
                                       execution=actual, log=str(path.relative_to(folder))))
                    for r in rows:
                        if r["event"] != "sample":
                            continue
                        key = dict(run=label, stage=r["stage"])
                        meter = r.get("meter", {})
                        stats.append(dict(key, available=r["jit_available"],
                                          **{k: json.dumps(r["stats"][k]) for k in COUNTERS},
                                          used=meter.get("Used"), held=meter.get("Held"),
                                          mapped=meter.get("JIT", {}).get("Mapped")))
                        for index, counts in r.get("entries", {}).items():
                            dispatches.append(dict(key, function=index, **counts))
                except Exception as e:
                    errors[label] = str(e)
                    report.append(dict(run=label, input=expected_input(case), sha256="", result="failed",
                                       execution="unknown", log=str(path.relative_to(folder))))
    table(dest / "runs.csv", report)
    table(dest / "stages.csv", stats)
    table(dest / "dispatch.csv", dispatches)
    table(dest / "details.csv", details)
    if errors:
        raise ValueError(json.dumps(errors, indent=2))
    print(f"verified {len(report)} streams, {len(stats)} samples, {len(dispatches)} dispatch records")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    args.out.mkdir(parents=True)
    summarize(args.folder, args.out)
