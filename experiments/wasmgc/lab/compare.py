"""P20. Compare each call with an independently generated model and V8 run."""

import gzip
import json
import re
import subprocess as sp
import sys
from itertools import zip_longest

from control import GC, ROOT, dump, run, sha, trace_check, write_rows
from products import CASES, LOWER, facts, shared


def save_json(path, obj):
    path.write_bytes(
        gzip.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0)
    )


def load_json(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def oracle(work, out):
    out.mkdir(parents=True)
    with (out / "oracle.log").open("wb") as log:
        sp.run(
            [sys.executable, "-B", ROOT / "oracle/run.py", work / "inputs", work / "oracle"],
            check=True,
            stdout=log,
            stderr=sp.STDOUT,
        )
    with (out / "negative.log").open("wb") as log:
        sp.run(
            [sys.executable, "-B", ROOT / "oracle/test_oracle.py", work / "inputs"],
            check=True,
            stdout=log,
            stderr=sp.STDOUT,
        )


def record(work, out):
    for f in (work / "oracle").rglob("*"):
        if not f.is_file():
            continue
        dest = out / f.relative_to(work)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.with_suffix(dest.suffix + ".gz").write_bytes(gzip.compress(f.read_bytes(), mtime=0))


def replay(out, work):
    for f in (out / "oracle").rglob("*.gz"):
        dest = work / f.relative_to(out).with_suffix("")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(gzip.decompress(f.read_bytes()))
    sp.run(
        [sys.executable, "-B", ROOT / "oracle/run.py", "--check", work / "oracle"],
        check=True,
        stdout=sp.DEVNULL,
    )


def plan():
    for diag in (False, True):
        for name in CASES:
            for mode in GC:
                yield name, mode, diag
        yield "linear", "W-C", diag


def inputs(work):
    for name in [*CASES, "linear"]:
        orig = "original" if name == "linear" else name
        model = json.loads((work / "oracle" / (orig + ".json")).read_bytes())
        data = work / "inputs" / (name + ".wasm")
        checksum = sha(data.read_bytes())
        if name != "linear":
            assert model["sha256"] == checksum
        calls = model["calls"]
        actions = {
            "SHA": checksum,
            "Watch": sorted(set(k for v in calls for k in v["globals"])),
            "Phase": any(t["phase"] for t in calls),
            "Calls": [{k: t[k] for k in ("name", "args", "instance")} for t in calls],
        }
        assert all("result" not in c and "trap" not in c for c in actions["Calls"])
        dump(work / "inputs" / (name + ".plan"), actions)


def ident(name, mode, diag):
    return f"{name}-{mode}-" + ("diag" if diag else "plain")


def collect(work, out):
    inputs(work)
    raw = out / "raw"
    raw.mkdir()
    traces = out / "trace"
    traces.mkdir()
    for name, mode, diag in plan():
        key = ident(name, mode, diag)
        trace = (
            traces / (key + ".log") if not diag and name in ("original", "explicit", "linear") else None
        )
        item = run(
            work,
            mode,
            "compare",
            name,
            name + ".plan",
            diagnostic=diag,
            trace=trace,
            timeout=25,
            as_gib=32,
        )
        if trace:
            item["trace"] = trace.name
            item["process_check"] = trace_check(trace)
        save_json(raw / (key + ".json.gz"), item)
        g = item["raw"]
        if g["status"] != "PASS":
            print(key, g.get("stage"), g.get("error", item.get("stop", ""))[:150], flush=True)


def first_difference(r, model, ref):
    g = r["raw"]
    for idx, (want, got) in enumerate(zip_longest(model["calls"], g.get("calls", [])), 1):
        ok = want is not None and got is not None
        if ok:
            ok = all(k in got and got[k] == v for k, v in want.items())
            ok = (
                ok
                and got.get("registered", False) is False
                and bool(got.get("error")) == bool(want["trap"])
            )
            if r["mode"] in LOWER and (g.get("bindings") or 0) > 0 and want["name"] != "@startfail":
                ok = ok and got.get("roots_after") == 0
        if not ok:
            err = next((x for x in ref.get("errors", []) if x["ordinal"] == idx), None)
            return dict(
                ordinal=idx, instance=(want or got)["instance"], expected=want, actual=got, v8_error=err
            )
    return None


def summarize(d, p17, p18):
    from collections import Counter

    from execution import calls_by_index, mode_of, signatures

    irs = dict(signatures(p17))
    products = facts(p18)
    results = []
    failures = []
    for name, mode, diag in plan():
        key = ident(name, mode, diag)
        r = load_json(d / "raw" / (key + ".json.gz"))
        g = r["raw"]
        assert (r["mode"], r["case"], r["diagnostic"]) == (mode, name, diag)
        if r.get("trace"):
            assert trace_check(d / "trace" / r["trace"]) == r["process_check"]
        data = "original" if name == "linear" else name
        model = load_json(d / "oracle" / (data + ".json.gz"))
        ref = load_json(d / "oracle/raw" / (data + ".v8.json.gz"))
        assert model["calls"] == ref["calls"] and model["sha256"] == ref["sha256"]
        if name != "linear":
            assert model["sha256"] == r["input_sha256"] == products[name]["InputSHA"]
        else:
            assert r["input_sha256"] == sha((ROOT.parents[1] / "syscall/wasm/limit.wasm").read_bytes())
        if g["status"] == "PASS":
            assert r["exit"] == 0 and r["input_sha256"] == g["source_sha256"]
            if mode in LOWER:
                shared(r, products)
        status = g["status"]
        diff = first_difference(r, model, ref)
        if status != "PASS" or diff:
            status = "FAIL"
            if g.get("stage") == "compile" and re.match(
                r"section type: unknown type index \d+ in field\[\d+\]", g.get("error", "")
            ):
                status = "REJECT"
            if "ordinal" not in g and g.get("stage") in ("compile", "instantiate/start"):
                diff = dict(
                    ordinal=0,
                    instance=g.get("instance"),
                    expected="accepted source",
                    actual=g.get("error"),
                )
            failures.append(
                dict(
                    key=key,
                    sha=r["input_sha256"],
                    status=status,
                    stage=g.get("stage", "comparison"),
                    error=g.get("error"),
                    difference=diff,
                )
            )
        expect = model["calls"]
        freq = Counter(t["name"] for t in expect if not t["name"].startswith("@"))
        start_count = (0 if expect[0]["name"] == "@startfail" else 2) + sum(
            t["name"].startswith("@") for t in expect
        )
        evidence = mode_of(r, calls_by_index(irs[data], freq, start_count))
        actual = g.get("calls", [])
        head = actual[:1602] if "reserve" in freq else []
        negatives = Counter(
            t["result"][0] for t in head if t["name"] in ("reserve", "used") and t.get("result")
        )
        if status == "PASS" and head and name != "length":
            assert (negatives[-1], negatives[-2]) == (147, 258)
        traps = Counter(t["trap"] for t in actual if t["trap"])
        if status == "PASS" and name in ("nodes", "explicit"):
            assert len(actual) >= 514 and sum(t["trap"] == "unreachable" for t in actual[:514]) == 512
            assert [actual[i]["globals"]["hash"] for i in (0, 513)] == [1295462523, -1100062597]
        if status == "PASS" and mode in LOWER and diag and g["bindings"]:
            assert g["root_summary"]["counts"]["After"] == 0
        results.append(
            dict(
                key=key,
                source=name,
                mode=mode,
                probe=int(diag),
                status=status,
                evidence=evidence,
                input_sha256=r["input_sha256"],
                output_sha256=g.get("output_sha256", ""),
                calls=len(actual),
                model_rows=len(expect),
                minus1=negatives[-1] if head else "",
                minus2=negatives[-2] if head else "",
                bounds=traps["bounds"],
                unreachable=traps["unreachable"],
                null=traps["null"],
                other=sum(traps.values()) - traps["bounds"] - traps["unreachable"] - traps["null"],
                rebuilds=sum(t["name"] == "@rebuild" for t in actual),
                first_difference=diff["ordinal"] if diff else "",
                error=g.get("error", ""),
                raw=f"raw/{key}.json.gz",
            )
        )
    return results, failures


def report(d, p17, p18):
    rows, issues = summarize(d, p17, p18)
    write_rows(d / "comparison.csv", rows)
    dump(d / "differences.json", issues)
    print(
        "P20",
        len(rows),
        "records",
        sum(x["status"] == "REJECT" for x in rows),
        "reject",
        sum(x["status"] == "FAIL" for x in rows),
        "failures",
    )
    return rows


def memory_control(work, d):
    # The same stimulus, changing only the supervised virtual address budget.
    # Collect an additional syscall trace in separate, non-timing processes.
    base = d / "address"
    base.mkdir()
    for tracing in [False, True]:
        for size in [24, 32]:
            dest = base / f"{size}.trace" if tracing else None
            r = run(
                work,
                "L-Q",
                "compare",
                "original",
                "original.plan",
                as_gib=size,
                trace=dest,
                memory_trace=tracing,
            )
            if tracing:
                r["process_check"] = trace_check(dest)
            save_json(base / (f"{size}-" + ("traced" if tracing else "plain") + ".json.gz"), r)
    write_rows(base / "comparison.csv", memory_summary(d))


def memory_summary(d):
    results = []
    base = d / "address"
    for tracing in [False, True]:
        for size in [24, 32]:
            r = load_json(base / (f"{size}-" + ("traced" if tracing else "plain") + ".json.gz"))
            g = r["raw"]
            assert r["address_gib"] == size
            src = load_json(d / "oracle/original.json.gz")
            assert src["sha256"] == r["input_sha256"]
            if g["status"] == "PASS":
                assert first_difference(r, src, {}) is None
            calls = []
            if tracing:
                trace = base / f"{size}.trace"
                assert r["process_check"] == trace_check(trace)
                calls = [
                    line
                    for line in trace.read_text().splitlines()
                    if "mmap(NULL, 8590000128, PROT_NONE" in line
                ]
            results.append(
                dict(
                    cap_gib=size,
                    trace=int(tracing),
                    status=g["status"],
                    completed=len(g.get("calls", [])),
                    attempted=g.get("ordinal", ""),
                    instance=g.get("instance", ""),
                    error=g.get("error", ""),
                    reservations=len(calls) if tracing else "",
                    enomem=sum("ENOMEM" in x for x in calls) if tracing else "",
                )
            )
    return results
