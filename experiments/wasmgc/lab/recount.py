"""Independently recount the complete two-order P21 archive. No imports from the benchmark driver."""

import collections
import csv
import gzip
import json
import math
import pathlib
import statistics
import sys

if not __debug__:
    raise SystemExit("Assertions required")
D = (
    pathlib.Path(sys.argv[1])
    if len(sys.argv) > 1
    else pathlib.Path(__file__).resolve().parent / "records/final/p21"
)
R = [json.loads(i) for i in gzip.open(D / "processes.jsonl.gz", "rt")]
G = collections.defaultdict(list)
for (ha, ra), (hb, rb) in zip(R[::2], R[1::2]):
    _, _, k, n, u, A, B, _, first = ha
    for r in (ra, rb):
        if k == "timed":
            r["raw"]["cold_ns"] = r["raw"]["first_wall"] - r["launch_wall"]
            r["raw"]["startup_ns"] = r["raw"]["entry_wall"] - r["launch_wall"]
    for order in ("all", "AB" if first == A else "BA"):
        G[k, n, u, A, B, order].append((ra["raw"], rb["raw"]) if first == A else (rb["raw"], ra["raw"]))


def calc(x):
    if x[0] is None:
        assert all(k is None for k in x)
        return [None, None]
    return [statistics.median(x), sorted(x)[math.ceil(0.95 * len(x)) - 1]]


def row(v, m):
    left = [a.get(m) for a, b in v]
    r = [b.get(m) for a, b in v]
    basic = [len(v), len(v)] + calc(left) + calc(r)
    if left[0] is None or r[0] is None:
        return basic + [None] * 5
    d = [b - a for a, b in zip(left, r)]
    return basic + calc(d) + [sum(x > 0 for x in d), sum(x < 0 for x in d), d.count(0)]


expected = {}
for (k, n, u, A, B, g), v in G.items():
    keys = (
        [
            s
            for s in set(v[0][0]) | set(v[0][1])
            if s.endswith("_ns") and (s != "short_ns" or n) and (s != "work_ns" or u)
        ]
        if k == "timed"
        else {
            "warm": ["hot_short_ns", "hot_work_ns"],
            "cache": ["app_hit_first_ns", "engine_repeat_ns"],
        }.get(k, ["batch_ns"])
    )
    for m in keys:
        expected[k, str(n), str(u), A, B, m, g] = row(v, m)
actual = {}
with open(D / "paired.csv") as file:
    rd = csv.reader(file)
    next(rd)
    for i, a in enumerate(rd, 2):
        key = tuple(a[:7])
        assert key not in actual
        actual[key] = [float(x) if x else None for x in a[7:]]
print(
    "actual", len(actual), "expected", len(expected), "key mismatch", len(set(expected) ^ set(actual))
)
diff = [k for k in expected.keys() & actual.keys() if expected[k] != actual[k]]
print("value mismatches", len(diff), collections.Counter(k[5] for k in diff))
for key in diff[:1]:
    print(key, expected[key], actual[key])
print("valid fields", sum(sum(x is not None for x in a) for a in actual.values()))
print("phase only", sum(a[-1] is None for a in actual.values()))

assert actual == expected and len(R) == 6480 and len(G) == 324
for key, v in G.items():
    assert len(v) == (30 if key[-1] == "all" else 15)
samples = list(csv.DictReader(gzip.open(D / "samples.csv.gz", "rt")))
E = list(csv.DictReader(open(D / "eligibility.csv")))
proofs = {}
assert len(E) == 127 and len(samples) == len(R)
for row in E:
    k = row["job"]
    m = row["mode"]
    n, u = int(row["pairs"]), int(row["tasks"])
    rid = f"{m}-{k}-{n}-{u}"
    assert row["proof"] == f"probes/{rid}.json.gz" and not row["excluded"] and row["eligible"] == "1"
    assert rid not in proofs
    p = proofs[rid] = json.load(gzip.open(D / row["proof"]))
    raw = p["raw"]
    assert (
        p["mode"] == m == raw["mode"]
        and p["exit"] == 0
        and row["status"] == raw["status"] == "PASS"
        and p["diagnostic"]
        and p["case"] == row["source"]
        and p["P"] == raw["P"] == 4
    )
    if k in ("ping", "trap"):
        assert raw["seen"] == (16384 if k == "ping" else 12)
    if m.startswith("J-"):
        assert row["observed"] == ("native" if m == "J-C" else "interpreter")
        dispatch = raw["execution"]["dispatch"]
        for j in dispatch.values():
            assert (
                j["Dispatch"] == j["Native"] + j["Interpreter"]
                and j["OSR"] == j["DroppedBefore"] == j["Instr"] == 0
            )
            assert j["Interpreter" if m == "J-C" else "Native"] == 0
            if m == "J-C":
                assert j["Native"] == j["Return"] + j["Trap"]
        seen = {int(i): v["Dispatch"] for i, v in dispatch.items()}
        if k == "timed":
            assert seen == {i: x for i, x in enumerate([u, n + 1, n, 1]) if x}
        elif k == "warm":
            assert seen == {0: 128, 1: 1057, 2: 1056, 3: 1}
        elif k == "cache":
            assert seen == {1: 2, 3: 2}
        elif k == "dense":
            assert seen == {0: 1, 1: 2, 2: 1, 3: 1}
        elif k == "trap":
            assert seen == {1: 1, 2: 514}
        elif k == "ping":
            assert seen == {1: 1}
    elif m == "I":
        assert row["observed"] == "interpreter" and all(
            "interpreter" in s for s in raw["function_types"].values()
        )
    elif m == "W-C":
        assert (
            row["observed"] == "wazevo"
            and all("wazevo" in s for s in raw["function_types"].values())
            and "wazevo" in raw["stack_evidence"]
        )
        t = raw["listener"]
        if k == "timed":
            assert (t.get("20", 0), t["21"], t.get("22", 0)) == (u, n + 1, n)
        elif k == "warm":
            assert (t["20"], t["21"], t["22"]) == (128, 1057, 1056)
        elif k == "cache":
            assert t["21"] == 2
    else:
        assert row["observed"] == {"L-I": "interpreter", "L-C": "wazevo", "L-Q": "qbe"}[m]
        assert {"L-I": "/engine/interpreter", "L-C": "/engine/wazevo", "L-Q": "internal/rt.Xhostcall"}[
            m
        ] in raw["stack_evidence"]
        assert raw["root_summary"]["counts"]["After"] == 0
        assert raw["root_summary"]["counts"]["Errors"] == (512 if k == "trap" else 0)
        if k == "dense":
            assert raw["root_summary"]["counts"]["Allocations"] == 8192
        if k == "ping":
            assert raw["root_summary"]["callbacks"] == 16384
        if k == "timed":
            assert (
                raw["root_summary"]["callbacks"] == 11 + 24 * n
                and raw["root_summary"]["counts"]["Frames"] == 2 * n + u + 2
            )
print("proofs", len(proofs))
errors = collections.Counter()
for i, ((h, r), s) in enumerate(zip(R, samples)):
    t, pos, k, n, u, A, B, serial, mode = h
    raw = r["raw"]
    st = raw["execution"]["stats"] if mode.startswith("J-") else {}
    rid = f"{mode}-{k}-{n}-{u}"
    p = proofs[rid]
    for field in ["input_sha256", "case", "args", "action", "mode", "P"]:
        assert r[field] == p[field]
    for field in [
        "balance",
        "checksum",
        "last",
        "allocations",
        "traps",
        "source_sha256",
        "binding_sha256",
        "output_sha256",
        "bytes",
        "mode",
        "P",
        "bindings",
        "app_hit",
    ]:
        assert raw.get(field) == p["raw"].get(field)
    assert (pos + 7 * t) % 108 == next(hh[1] for hh, rr in R[:216] if hh[2:7] == h[2:7])
    assert (pos % 2 == 0) == (R[i - serial][0][-1] == A)
    expected = dict(
        block=t,
        slot=pos,
        job=k,
        pairs=n,
        tasks=u,
        left=A,
        right=B,
        order="AB" if (mode == A) == (serial == 0) else "BA",
        position=serial,
        mode=mode,
        status=raw["status"],
        source=r["case"],
        input_sha256=r["input_sha256"],
        output_sha256=raw.get("output_sha256", ""),
        proof=rid,
        observed="counters-only" if st else "unverified",
        compiled=st.get("Compiled", ""),
        interpreted=st.get("Interpreted", ""),
        optimized=st.get("Optimized", ""),
        exits=st.get("InstrExits", ""),
        dropped=st.get("Dropped", ""),
        exit_code=r["exit"],
        error=raw.get("error", ""),
    )
    if k == "timed":
        expected["cold_ns"] = raw["first_wall"] - r["launch_wall"]
        expected["startup_ns"] = raw["entry_wall"] - r["launch_wall"]
        if not n:
            expected["short_ns"] = ""
        if not u:
            expected["work_ns"] = ""
    for field, value in s.items():
        if str(expected.get(field, raw.get(field, ""))) != value:
            errors[field] += 1
print("sample comparison", len(R), len(samples[0]), errors)
print("distinct observations", collections.Counter(s["observed"] for s in samples))

assert not errors
