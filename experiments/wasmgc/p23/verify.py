"""Check the recorded cohort and derive the tables. Fail on changed observations."""

import csv
import gzip
import io
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from measure import CASES, HERE, LOCK, MODES, PROGRAMS, digest
from oracle import expected

if not __debug__:
    raise RuntimeError("run without -O")
DOCS = expected()
COHORT = (*PROGRAMS, "rules")
EXEC = ("J-C", "J-I", "W-C")
ROOT = Path(sys.argv[1]) if __name__ == "__main__" and len(sys.argv) > 1 else HERE / "records"


def load(stem):
    p = ROOT / (stem + ".jsonl")
    if p.exists():
        f = p.open()
    else:
        f = gzip.open(str(p) + ".gz", "rt")
    with f:
        return [json.loads(line) for line in f]


def check_reference():
    scan = json.loads((ROOT / "scan.json").read_text())
    assert scan["limits"]["typed_offsets"] == [173, 190, 219, 258, 295, 312]
    for name in PROGRAMS:
        assert scan[name]["sha256"] == LOCK[f"wasm-gc/{name}.wasm"]
        assert not scan[name]["typed_offsets"]
    assert scan["soli"]["global_prefix"] == {"i32": 12, "ref_array": 12}
    assert [scan[n]["local_i32_array"] for n in ("soli", "quicksort")] == [10, 33]
    for name, r in zip(LOCK, load("preflight-v8"), strict=True):
        assert r["sha256"] == LOCK[name] and r["stage"] == "complete"
        assert r["exports"] == [{"name": "run", "kind": "function"}]
        assert sorted((x["module"], x["name"]) for x in r["imports"]) == (
            [("math", "cos"), ("math", "sin")] if name.endswith("fft.wasm") else []
        )
    rules = {}
    assert len(DOCS) == 18 and DOCS[0] == DOCS[-1] and len(set(DOCS)) > 4
    for target, x in zip(("wasm-gc", "wasm"), load("rules-v8"), strict=True):
        assert x["results"] == DOCS and x["stage"] == "complete" and not x["imports"]
        rules[target] = x["sha256"]
    assert scan["rules"]["sha256"] == rules["wasm-gc"]
    assert scan["rules"]["start"] == 181 and scan["rules"]["exports"]["evaluate"] == 3
    for target, r in zip(("wasm-gc", "wasm"), load("soli-v8"), strict=True):
        assert r["sha256"] == LOCK[target + "/soli.wasm"] and r["target"] == target
        assert [(c["instance"], c["call"], c["result"]) for c in r["events"]] == [
            (0, 0, "complete"),
            (0, 1, "RuntimeError: unreachable"),
            (1, 0, "complete"),
        ]
    return rules


def dispatch(r):
    x = r["execution"]["dispatch"]
    assert x
    counts = Counter()
    for f in x.values():
        assert f["Dispatch"] == f["Native"] + f["Interpreter"]
        counts.update(f)
    return counts


def check(r, rules, binaries):
    p, m, s, task = r["program"], r["mode"], r["scale"], r["task"]
    target = "wasm" if m == "W-C" else "wasm-gc"
    if p == "rules":
        assert s == "custom" and r["documents_sha256"] == digest(CASES)
        sha = rules[target]
    else:
        sha = LOCK[("smoke/" if s == "smoke" else "") + target + "/" + p + ".wasm"]
    g = r["row"]
    assert r["sha256"] == g["source_sha256"] == sha and g["P"] == 4
    assert (m, p, task, r["repeat"], r["diag"]) == (
        g["mode"],
        g["kind"],
        g["task"],
        g["repeat"],
        g["diag"],
    )
    binary = ("jd" if r["diag"] else "j") if m.startswith("J-") else "w"
    assert binary == r["binary"] and r["exe_sha256"] == binaries[binary]
    if m == "L-C" and p != "loop":
        assert r["exit"] == 1 and g["status"] == "FAIL" and g["stage"] == "lower"
        assert g["error"] == (
            "unsupported at 0xd: subtyping declarations"
            if p == "rules"
            else "unsupported at 0xc: packed field"
        )
        return "frontend_refusal"
    if p == "soli" and r["repeat"]:
        assert r["exit"] == 1 and g["status"] == "FAIL" and g["stage"] == "call"
        assert "unreachable" in g["error"] and g["results"] == []
        return "repeat_trap"
    assert r["exit"] == 0 and g["status"] == "PASS"
    if m in ("L-C", "W-C"):
        assert g["callee"] == "*wazevo.callEngine"
    if task in ("pre", "during"):
        assert g["rebuilt"]
        if p == "rules":
            assert g["recovered"] == DOCS[0]
        if task == "pre":
            assert g["requested_ns"] <= 0
            if m in ("J-I", "J-C") and p == "rules":
                assert not g["interrupted"] and not g["closed"] and g["results"] == [DOCS[0]]
                return "pre_cancel_missed"
        else:
            assert 0 < g["requested_ns"] < g["returned_ns"]
        assert g["interrupted"] and g["closed"] and g["cancel_error"]
        return "cancelled"
    assert g["results"] == (DOCS if p == "rules" else [])
    assert 0 < g["call_ns"] <= g["first_ns"]
    if r["repeat"]:
        assert g["repeat_ns"] > 0
    if task == "profile":
        assert g["active"]["total"] >= g["loaded"]["total"]
        assert g["post"]["gc"] >= g["active"]["gc"] + 2
    if r["diag"] and m.startswith("J-"):
        c = dispatch(g)
        if m == "J-I":
            assert c["Interpreter"] > 0 and not c["Native"]
        elif p == "rules":
            fs = g["execution"]["dispatch"]
            assert c["Interpreter"] == fs["181"]["Interpreter"] == 1
            assert fs["3"]["Native"] == len(DOCS) and not fs["3"]["Interpreter"]
            assert c["Instr"] == 0 and c["Op"] > 0
        else:
            assert c["Native"] > 0 and not c["Interpreter"] and not c["Instr"]
    if task == "timed" and m == "J-C" and p == "rules":
        stats = g["execution"]["stats"]
        assert stats["Refused"] == {"internal": 1} and stats["Interpreted"] == 1
    return "completed"


def checks(rules, binaries):
    matrices = {
        "smoke": (PROGRAMS, MODES, "smoke", "call", [False], [0]),
        "full": (PROGRAMS, MODES, "full", "call", [False], [0]),
        "dispatch": (PROGRAMS, MODES, "smoke", "call", [True], [0]),
        "full-jit": (PROGRAMS, ["J-C"], "full", "call", [True], [0]),
        "rules": (["rules"], MODES, "custom", "call", [False, True], [0]),
        "profile": (COHORT, MODES, "smoke", "profile", [False], [4]),
        "soli-repeat": (["soli"], EXEC, "full", "profile", [False], [0, 1, 0]),
    }
    for part, (names, modes, scale, task, diags, ns) in matrices.items():
        rows = load(part)
        expected_keys = Counter(
            (p, m, "custom" if p == "rules" else scale, task, b, n)
            for p in names
            for m in modes
            for b in diags
            for n in ns
        )
        actual = Counter(
            tuple(r[k] for k in ("program", "mode", "scale", "task", "diag", "repeat")) for r in rows
        )
        assert actual == expected_keys, part
        print(part, dict(Counter(check(r, rules, binaries) for r in rows)))
    rows = load("cancel")
    assert Counter((r["program"], r["mode"], r["task"]) for r in rows) == Counter(
        (p, m, t) for p in ("loop", "rules") for m in MODES for t in ("pre", "during")
    )
    print("cancel", dict(Counter(check(r, rules, binaries) for r in rows)))
    more = load("cancel-check")
    assert Counter((r["trial"], r["program"], r["mode"], r["task"]) for r in more) == Counter(
        (i, p, m, t)
        for i in range(1, 5)
        for p in ("loop", "rules")
        for m in MODES
        for t in ("pre", "during")
    )
    print("cancel-check", dict(Counter(check(r, rules, binaries) for r in more)))
    probes = load("refusal")
    assert len(probes) == 3
    for p in probes:
        assert p["sha256"] == p["row"]["source_sha256"] == rules["wasm-gc"]
        assert "fn=181 reason=internal" in p["stderr"] and "no general register to spill" in p["stderr"]
        assert p["row"]["results"] == DOCS and dispatch(p["row"])["Interpreter"] == 1
    print("start refusal observed in", len(probes), "additional diagnostics")


def paired(rules, binaries):
    data = defaultdict(list)
    for run, part in enumerate(("first", "second")):
        rows = load(part)
        assert len(rows) == 960
        for i in range(0, len(rows), 2):
            r, t = rows[i : i + 2]
            block, slot = divmod(i // 2, 16)
            idx = (block * 7 + slot + run * 5) % 16
            name, other = COHORT[idx // 2], ("J-I", "W-C")[idx % 2]
            order = "AB" if (block + idx + run) % 2 == 0 else "BA"
            for pos, x in enumerate((r, t)):
                assert check(x, rules, binaries) == "completed"
                assert x["program"] == name and x["other"] == other and not x["diag"]
                assert x["task"] == "timed" and x["scale"] == ("custom" if name == "rules" else "smoke")
                assert x["repeat"] == (0 if name == "soli" else 4)
                assert (x["block"], x["slot"], x["position"], x["run"], x["order"]) == (
                    block,
                    slot,
                    pos,
                    run,
                    order,
                )
            a, b = (r, t) if order == "AB" else (t, r)
            assert (a["mode"], b["mode"]) == ("J-C", other)
            assert (a["sha256"] == b["sha256"]) == (other == "J-I")
            for metric, divisor in [("first_ns", 1), ("repeat_ns", 4)]:
                if metric == "repeat_ns" and not a["repeat"]:
                    continue
                left, right = (x["row"][metric] / divisor for x in (a, b))
                data[name, other, metric, run].append((order, left, right))
    detail = []
    decisions = defaultdict(list)
    for (name, m, metric, run), rows in sorted(data.items()):
        for order in ("all", "AB", "BA"):
            values = [(a, b) for o, a, b in rows if o == order or order == "all"]
            assert len(values) == (30 if order == "all" else 15)
            a, b = zip(*values)
            diffs = [x - y for x, y in values]
            win = sum(x < 0 for x in diffs)
            lose = sum(x > 0 for x in diffs)
            delta = median(diffs)
            if order != "all":
                decisions[name, m, metric].append(
                    "J-C" if win >= 8 and delta < 0 else m if lose >= 8 and delta > 0 else "?"
                )
            detail.append(
                dict(
                    name=name,
                    other=m,
                    metric=metric,
                    round=run + 1,
                    order=order,
                    count=len(values),
                    JC_p50_ns=median(a),
                    other_p50_ns=median(b),
                    difference_p50_ns=delta,
                    JC_wins=win,
                    other_wins=lose,
                )
            )
    assert len(detail) == 180 and len(decisions) == 30
    for row in detail:
        votes = decisions[row["name"], row["other"], row["metric"]]
        assert len(votes) == 4
        row["winner"] = votes[0] if len(set(votes)) == 1 else "?"
    print(
        "1920 paired processes, 30 decisions",
        dict(Counter(r["winner"] for r in detail if r["round"] == 1 and r["order"] == "all")),
    )
    return detail


def large(rules, binaries):
    rows = load("large")
    assert len(rows) == 63
    groups = defaultdict(list)
    for index, x in enumerate(rows):
        assert check(x, rules, binaries) == "completed"
        block, slot = divmod(index, 21)
        i, pos = divmod(slot, 3)
        assert x["task"] == "timed" and not x["diag"] and not x["repeat"] and x["scale"] == "full"
        assert (x["block"], x["program"], x["position"], x["mode"]) == (
            block,
            PROGRAMS[i],
            pos,
            EXEC[(pos + block + i) % 3],
        )
        groups[x["program"], x["mode"]].append(x["row"]["first_ns"])
    print("63 full-scale timed processes, three observations per cell")
    return [
        dict(name=n, mode=m, min_ns=min(v), p50_ns=median(v), max_ns=max(v))
        for (n, m), v in sorted(groups.items())
    ]


def table(name, rows, write):
    s = io.StringIO()
    writer = csv.DictWriter(s, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    p = ROOT / name
    if write:
        with p.open("x") as f:
            f.write(s.getvalue())
    else:
        assert p.read_text() == s.getvalue(), name


def main(write=False):
    rules = check_reference()
    bins = {
        k: json.loads((ROOT / "build" / (k + ".json")).read_text())["sha256"] for k in ("j", "jd", "w")
    }
    checks(rules, bins)
    table("paired.csv", paired(rules, bins), write)
    table("large.csv", large(rules, bins), write)
    print("reference, observations and derived tables verified")


if __name__ == "__main__":
    main("--write" in sys.argv[2:])
