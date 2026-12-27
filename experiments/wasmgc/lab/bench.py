"""P21. One fresh process per side, with separate untimed dispatch witnesses."""

import csv
import gzip
import json
import math
import statistics
from collections import defaultdict

from compare import load_json, save_json
from control import ALL, ROOT, dump, rows, run, sha, write_rows
from execution import EXPECTED, calls_by_index, mode_of, signatures
from products import LOWER, facts, shared

POINTS = [(0, n) for n in (1, 4, 8, 12, 16, 32, 64, 128)] + [(1024, n) for n in (0, 8, 16, 32, 64, 128)]
EXTRAS = {"dense": 4096, "ping": 16384, "trap": 512}
MAIN = [("J-I", "J-C"), ("J-C", "W-C"), ("J-C", "L-C"), ("I", "L-I"), ("L-I", "L-C"), ("L-C", "L-Q")]
OTHER = [("J-I", "J-C"), ("J-C", "L-C"), ("L-I", "L-C"), ("L-C", "L-Q")]
POINT = {
    "timed": POINTS,
    "warm": [(1024, 64)],
    "cache": [(0, 0)],
    **{k: [(0, n)] for k, n in EXTRAS.items()},
}
METRICS = {
    "timed": [
        "total_ns",
        "cold_ns",
        "first_ns",
        "startup_ns",
        "read_setup_ns",
        "runtime_ns",
        "decode_ns",
        "lower_ns",
        "bind_ns",
        "host_ns",
        "compile_ns",
        "audit_ns",
        "instantiate_ns",
        "export_ns",
        "first_call_ns",
        "short_ns",
        "work_ns",
    ],
    "warm": ["hot_short_ns", "hot_work_ns"],
    "cache": ["app_hit_first_ns", "engine_repeat_ns"],
    **{k: ["batch_ns"] for k in EXTRAS},
}
TIMES = list(dict.fromkeys(t for ts in METRICS.values() for t in ts))
REPEATS = 30


def guest(mode, job):
    if mode == "W-C":
        return "linear"
    if job in EXTRAS:
        return "explicit" if job == "trap" else job
    return "original"


def command(job, n, tasks):
    if job == "timed":
        return job, [n, tasks]
    if job in EXTRAS:
        return "batch", [job, tasks]
    return job, []


def counts(job, n, tasks):
    if job == "warm":
        return dict(used=1057, reserve=1056, work=128), 1
    if job == "cache":
        return dict(used=2), 2
    if job == "dense":
        return dict(churn=1, peek=2, allocs=1, release=1), 1
    if job == "ping":
        return dict(ping=1), 1
    if job == "trap":
        return dict(probe=tasks + 2), 1
    assert job == "timed"
    return dict(reserve=n, used=n + 1, work=tasks), 1


def points():
    for job, workloads in POINT.items():
        for n, tasks in workloads:
            for mode in ALL:
                if job in EXTRAS and mode in ("W-C", "I"):
                    continue
                yield mode, job, n, tasks


def checksums():
    out = [0]
    for j in range(128):
        v = 57 + j
        for _ in range(4096):
            v = (v * 1664525 + 1013904223) & 0xFFFFFFFF
        out.append(out[-1] + (v - (1 << 32) if v >= 1 << 31 else v))
    return out


SUMS = checksums()


class Evidence:
    def __init__(self, base, direct, smoke):
        self.products = facts(base / "p18")
        self.irs = dict(signatures(base / "p17"))
        self.direct = {v["run"]: v for v in rows(direct / "runs.csv")}
        self.p16 = rows(smoke / "results.csv")
        self.p18 = rows(base / "p18/bindings.csv")
        self.p19 = rows(base / "p19/roots.csv")
        self.p20 = {v["key"]: v for v in rows(base / "p20/comparison.csv")}
        self.linear = sha((ROOT.parents[1] / "syscall/wasm/limit.wasm").read_bytes())

    def reasons(self, mode, job):
        name = guest(mode, job)
        missing = []
        for build in ("plain", "diag"):
            check = self.p20.get(f"{name}-{mode}-{build}")
            if not check or check["status"] != "PASS" or check["calls"] != check["model_rows"]:
                missing.append("P20 " + build)
            elif build == "diag" and check["evidence"] != EXPECTED[mode]:
                missing.append("P20 mode")
        if mode.startswith("J-") and name != "ping":
            for build in ("plain", "diag"):
                row = self.direct.get(f"{build}-{mode}-{name}")
                if (
                    not row
                    or row["result"] != "pass"
                    or (build == "diag" and row["execution"] != EXPECTED[mode])
                ):
                    missing.append("P15-J " + build)
        if mode == "W-C" or mode in LOWER:
            tasks = (
                {"business", "memory", "dispatch"}
                if mode == "W-C"
                else {"probe", "bindings", "roundtrip"}
            )
            passed = {v["task"] for v in self.p16 if v["mode"] == mode and v["status"] == "PASS"}
            if tasks - passed:
                missing.append("P16 " + ",".join(sorted(tasks - passed)))
        if mode in LOWER:
            wanted = {name, "original", "nodes", "numeric"}
            bindings = {
                v["name"]
                for v in self.p18
                if v["mode"] == mode
                and v["action"] == "contracts"
                and v["status"] == "PASS"
                and v["output"] == self.products[v["name"]]["OutputSHA"]
            }
            if wanted - bindings:
                missing.append("P18 bindings")
            # Cancellation is explicitly off for timing. Its failures are
            # preserved in P19 and P20, outside the non-cancelable ranking.
            required = [
                ("lifetime", "explicit", "normal"),
                ("lifetime", "explicit", "leak"),
                ("nest", "nodes", ""),
                ("initfail", "startfail", ""),
                ("retain", "dense", ""),
                ("edge", "slot", "sole"),
                ("edge", "dirty", "dirty"),
                ("edge", "owned", "global"),
            ]
            eligible = {
                (v["action"], v["source"], v["arg"])
                for v in self.p19
                if v["mode"] == mode
                and v["status"] == "PASS"
                and v["weak"] != "unconfirmed"
                and v["after"] == "0"
            }
            if set(required) - eligible:
                missing.append("P19 roots")
        return missing

    def validate(self, r, key, diag):
        mode, job, n, tasks = key
        action, args = command(job, n, tasks)
        source = guest(mode, job)
        assert (r["mode"], r["action"], r["args"], r["case"], r["diagnostic"], r["P"]) == (
            mode,
            action,
            args,
            source,
            diag,
            4,
        )
        g = r["raw"]
        expected = self.linear if mode == "W-C" else self.products[source]["InputSHA"]
        assert expected == r["input_sha256"]
        if g["status"] != "PASS" or r["exit"] != 0:
            return "failed"
        assert g["source_sha256"] == expected
        if mode in LOWER:
            shared(r, self.products, False)
            if diag:
                c = g["root_summary"]["counts"]
                assert c["After"] == 0
                if job == "dense":
                    assert c["Allocations"] == 8192 and c["Closed"] == 1
                if job == "trap":
                    assert c["AtError"] == 2 and c["Errors"] == 512 and c["Allocations"] == 1028
        if not diag:
            assert not any(
                k in g for k in ("stack_evidence", "listener", "function_types", "seen", "root_summary")
            )
        if job in ("timed", "warm"):
            assert (g["pairs"], g["tasks"], g["checksum"]) == (n, tasks, SUMS[tasks])
            assert n % 32 == 0 and g["balance"] == n * (n // 32 + 1 + 2 * (job == "warm"))
        if job == "timed":
            assert g["total_ns"] == g["first_ns"] + g["short_ns"] + g["work_ns"]
            assert (
                r["cold_ns"] == g["first_wall"] - r["launch_wall"]
                and r["cold_ns"] >= g["total_ns"] - g["short_ns"] - g["work_ns"] > 0
            )
        elif job == "cache":
            assert g["app_hit"]
        elif job == "dense":
            assert (g["allocations"], g["last"], g["checksum"]) == (
                tasks * 2,
                2 * (tasks + 57) - 1,
                tasks * (114 + tasks),
            )
        elif job == "trap":
            assert g["traps"] == tasks and g["checksum"] == -1100062597
            if diag:
                assert g["seen"] == 12
        elif job == "ping":
            assert g["checksum"] == 0
            if diag:
                assert g["seen"] == tasks
        if job in EXTRAS:
            assert (g["kind"], g["n"]) == (job, tasks)
        request, starts = counts(job, n, tasks)
        expected_counts = (
            calls_by_index(self.irs[source], request, starts) if mode.startswith("J-") else None
        )
        return mode_of(r, expected_counts)


def identify(key):
    mode, job, n, tasks = key
    return f"{mode}-{job}-{n}-{tasks}"


def diagnose(work, d, e):
    d.mkdir(parents=True)
    (d / "probes").mkdir()
    for key in points():
        mode, job, n, tasks = key
        action, args = command(job, n, tasks)
        r = run(work, mode, action, guest(mode, job), *args, diagnostic=True, as_gib=32)
        save_json(d / "probes" / (identify(key) + ".json.gz"), r)
    return proof_table(d, e, True)


def proof_table(d, e, write=False):
    data = []
    ok = set()
    for key in points():
        mode, job, n, tasks = key
        r = load_json(d / "probes" / (identify(key) + ".json.gz"))
        missing = e.reasons(mode, job)
        witness = e.validate(r, key, True)
        if witness != EXPECTED[mode]:
            missing.append("untimed mode " + witness)
        if not missing:
            ok.add(key)
        data.append(
            dict(
                mode=mode,
                job=job,
                pairs=n,
                tasks=tasks,
                source=r["case"],
                status=r["raw"]["status"],
                observed=witness,
                eligible=int(not missing),
                excluded=" | ".join(missing),
                proof="probes/" + identify(key) + ".json.gz",
            )
        )
    if write:
        write_rows(d / "eligibility.csv", data)
    return data, ok


def jobs(ok, subset=None):
    if subset is not None:
        return [item for item in subset if all((m, *item[:3]) in ok for m in item[3:])]
    active = []
    for job, workloads in POINT.items():
        for n, tasks in workloads:

            def has(m):
                return (m, job, n, tasks) in ok

            for left, right in OTHER if job in EXTRAS else MAIN:
                if left == "J-C" and not has("J-C") and has("J-I"):
                    left = "J-I"
                if has(left) and has(right):
                    active.append((job, n, tasks, left, right))
    return active


def order(ok, subset=None):
    trials = jobs(ok, subset)
    for b in range(REPEATS):
        shift = (b * 7) % len(trials) if trials else 0
        for k in range(len(trials)):
            i = (k + shift) % len(trials)
            job, n, tasks, left, right = trials[i]
            modes = (left, right) if (i + b) % 2 == 0 else (right, left)
            for pos, m in enumerate(modes):
                yield (b, k, job, n, tasks, left, right, pos, m)


def measure(work, d, e, ok, subset=None):
    with gzip.open(d / "processes.jsonl.gz", "xt", compresslevel=3) as f:
        for spec in order(ok, subset):
            b, k, job, n, tasks, left, right, pos, mode = spec
            if k == 0 and pos == 0:
                print("P21 block", b + 1, "of", REPEATS, flush=True)
            action, args = command(job, n, tasks)
            raw = run(work, mode, action, guest(mode, job), *args, bench=True, timeout=15)
            f.write(json.dumps([spec, raw], separators=(",", ":")) + "\n")
            if pos == 1:
                f.flush()
    return report(d, e, ok, True, subset)


def sample_rows(d, e, ok, subset=None):
    # The order generator is part of the audit. Deleting, duplicating or
    # permuting a process must not silently change the denominator.
    with gzip.open(d / "processes.jsonl.gz", "rt") as f:
        for spec, line in zip(order(ok, subset), f, strict=True):
            b, k, job, n, tasks, left, right, pos, mode = spec
            seq, r = json.loads(line)
            assert tuple(seq) == spec
            g = r["raw"]
            witness = e.validate(r, (mode, job, n, tasks), False)
            status = g["status"]
            if witness in ("mixed-or-rejected", "failed"):
                status = "excluded"
            times = {m: g.get(m, "") for m in TIMES}
            if "cold_ns" in r:
                times["cold_ns"] = r["cold_ns"]
                times["startup_ns"] = g["entry_wall"] - r["launch_wall"]
                assert times["startup_ns"] > 0
            if job == "timed" and n == 0:
                times["short_ns"] = ""
            if job == "timed" and tasks == 0:
                times["work_ns"] = ""
            st = (g.get("execution") or {}).get("stats", {})
            yield dict(
                block=b,
                slot=k,
                job=job,
                pairs=n,
                tasks=tasks,
                left=left,
                right=right,
                order="AB" if (pos == 0) == (mode == left) else "BA",
                position=pos,
                mode=mode,
                status=status,
                source=r["case"],
                input_sha256=r["input_sha256"],
                output_sha256=g.get("output_sha256", ""),
                proof=identify((mode, job, n, tasks)),
                observed=witness,
                balance=g.get("balance", ""),
                checksum=g.get("checksum", ""),
                allocations=g.get("allocations", ""),
                compiled=st.get("Compiled", ""),
                interpreted=st.get("Interpreted", ""),
                optimized=st.get("Optimized", ""),
                exits=st.get("InstrExits", ""),
                dropped=st.get("Dropped", ""),
                exit_code=r["exit"],
                error=g.get("error", r.get("stop", "")),
                **times,
            )


def p95(v):
    # Nearest rank, with the entire distribution retained in samples.csv.gz.
    return sorted(v)[math.ceil(len(v) * 0.95) - 1]


def aggregate(samples):
    table = defaultdict(list)
    raw = iter(samples)
    for x, y in zip(raw, raw, strict=True):
        keys = ("block", "slot", "job", "pairs", "tasks", "left", "right", "order")
        assert all(x[k] == y[k] for k in keys) and x["position"] == 0 and y["position"] == 1
        a, b = (x, y) if x["order"] == "AB" else (y, x)
        assert a["mode"] == x["left"] and b["mode"] == x["right"]
        if a["status"] != "PASS" or b["status"] != "PASS":
            continue
        assert a["balance"] == b["balance"] and a["checksum"] == b["checksum"]
        if a["mode"] in LOWER and b["mode"] in LOWER:
            assert a["output_sha256"] == b["output_sha256"]
        for metric in METRICS[x["job"]]:
            if a[metric] == b[metric] == "":
                continue
            for variant in ("all", x["order"]):
                key = tuple(x[k] for k in ("job", "pairs", "tasks", "left", "right")) + (
                    metric,
                    variant,
                )
                table[key].append((a[metric], b[metric]))
    for (job, n, tasks, left, right, metric, variant), values in table.items():
        need = REPEATS if variant == "all" else REPEATS // 2
        assert len(values) <= need
        lefts = [x for x, y in values if x != ""]
        rights = [y for x, y in values if y != ""]
        a, b = bool(lefts), bool(rights)
        if a:
            assert len(lefts) == len(values)
        if b:
            assert len(rights) == len(values)
        deltas = [v - u for u, v in values] if a and b else []
        row = dict(
            job=job,
            pairs=n,
            tasks=tasks,
            left=left,
            right=right,
            metric=metric,
            order=variant,
            count=len(values),
            required=need,
            left_p50=statistics.median(lefts) if a else "",
            left_p95=p95(lefts) if a else "",
            right_p50=statistics.median(rights) if b else "",
            right_p95=p95(rights) if b else "",
            delta_p50=statistics.median(deltas) if deltas else "",
            delta_p95=p95(deltas) if deltas else "",
            left_wins=sum(x > 0 for x in deltas) if deltas else "",
            right_wins=sum(x < 0 for x in deltas) if deltas else "",
            ties=deltas.count(0) if deltas else "",
        )
        if deltas:
            assert row["left_wins"] + row["right_wins"] + row["ties"] == len(values)
        yield row


def report(d, e, ok, save, subset=None):
    records = list(sample_rows(d, e, ok, subset))
    assert len(records) == len(jobs(ok, subset)) * REPEATS * 2
    summary = list(aggregate(records))
    failures = [
        {
            k: r[k]
            for k in ("block", "slot", "mode", "job", "pairs", "tasks", "error", "observed", "status")
        }
        for r in records
        if r["status"] != "PASS"
    ]
    if save:
        if records:
            with gzip.open(d / "samples.csv.gz", "wt", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(records[0]), lineterminator="\n")
                writer.writeheader()
                writer.writerows(records)
        if summary:
            write_rows(d / "paired.csv", summary)
        dump(d / "excluded.json", failures)
    else:
        assert failures == json.loads((d / "excluded.json").read_bytes())
        for generated, persisted in [(summary, rows(d / "paired.csv"))]:
            assert [{k: str(v) for k, v in r.items()} for r in generated] == persisted
        with gzip.open(d / "samples.csv.gz", "rt", newline="") as stream:
            for a, b in zip(records, csv.DictReader(stream), strict=True):
                assert {k: str(v) for k, v in a.items()} == b
    print(
        "P21",
        len(records),
        "fresh processes",
        len(summary),
        "summary rows",
        len(failures),
        "excluded",
        flush=True,
    )
    return summary, failures
