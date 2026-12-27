#!/usr/bin/env python3
"""Verify the retained raw JSON and reconstruct all diagnostic tables and curves."""

import argparse
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import sys

from build import REPO, ENGINES, HERE
import curves
import pressure
import supervise

CONTROL_STAGES = (
    "baseline",
    "loaded",
    "instances-closed",
    "compiled-closed",
    "runtimes-closed",
    "held-gc",
    "dropped-gc",
    "cache-closed",
    "released-gc",
    "control-checked",
)
FIELDS = ("Compile", "Store", "Link", "Linked", "Units", "ILBytes")
MASK = (1 << 32) - 1


def verify(ok, detail):
    if not ok:
        raise ValueError(str(detail))


def affine(x, delta, n):
    # Independent of the repeated multiply-add in fixture.go.
    m, a = 1664525, 1013904223 + delta
    while n:
        if n % 2:
            x = (x * m + a) & MASK
        a, m = (a * (m + 1)) & MASK, (m * m) & MASK
        n //= 2
    return x


def operand(value):
    verify(1 << 27 <= value < 1 << 31, value)
    return bytes(((value >> (7 * i)) & 127) | (128 if i < 4 else 0) for i in range(5))


def validate(result, traced, plain=False):
    from run import INPUTS

    p = result["plan"]
    rows = result["stages"]
    mode, kind, n = p["Mode"], p["Scenario"], p["N"]
    verify(
        result["reason"] == "count" and result["returncode"] == 0,
        (result["reason"], result["stderr"][:512]),
    )
    if traced:
        verify(result.get("trace_check") == supervise.validate_trace(result["trace"]), "trace")
    concurrent = kind.endswith("concurrent") or kind == "coalesced"
    cycling = kind in ("cycle", "cached-cycle")
    expected = [
        "initial",
        "baseline",
        "runtime",
        "host",
        "concurrent-compiled" if concurrent else "first-compiled",
    ]
    expected += (["load", "cycle-closed"] if cycling else ["load"]) * n
    if kind == "rotate":
        expected += ["rotate"] * 8
    if not cycling and kind != "tables":
        expected.append("recheck-first")
    expected.extend(CONTROL_STAGES[1:])
    expected.append("control-released")
    verify([r["Stage"] for r in rows] == expected, "incomplete or reordered lifecycle")
    verify(json.loads(result["command"][-1]) == p, "command and plan disagree")
    verify(rows[0]["Stage"] == "initial" and rows[-1]["Stage"] == "control-released", "first/last")
    verify(len({r["PID"] for r in rows}) == 1, "different PIDs")
    verify([r["Step"] for r in rows if r["Stage"] == "load"] == list(range(1, n + 1)), "load sequence")
    rel, size, sha = INPUTS[mode[0]]
    src = (REPO / "experiments" / rel).read_bytes()
    verify(len(src) == size and hashlib.sha256(src).hexdigest() == sha, "base input")
    if kind == "large":
        src = pressure.extend(src)
        verify(p["ExtraAdds"] == pressure.FUNCTIONS * pressure.ADDS, "bulk operations")
    verify(hashlib.sha256(src).hexdigest() == p["SHA"], "input digest")
    target = b"\x41" + operand(1013904223)
    verify(src.count(target) == 1, "ambiguous immediate")
    off = src.index(target) + 1
    inputs = set()
    calls = {}
    ctr = 0
    fixture = mode.startswith("L-")
    for i, r in enumerate(rows):
        stage = r["Stage"]
        z = r["Proc"]
        verify(max(z["VmHWM"], z["RSS"]) <= supervise.RSS_STOP and z["VmPeak"] <= supervise.AS, "limit")
        if stage.endswith("-gc") or stage in ("baseline", "cycle-closed", "control-released"):
            verify(r["NumGC"] >= rows[i - 1]["NumGC"] + 4, "incomplete GC window")
        if i:
            verify(r["TotalAlloc"] >= rows[i - 1]["TotalAlloc"], "cumulative allocations decreased")
        verify(
            z["ExecAnonRSS"]
            == sum(v[3] for v in z["ExecMaps"] if not v[2] or v[2].startswith("[anon:")),
            "anonymous executable residency",
        )
        verify(
            z["ExecAnon"]
            == sum(
                int(b, 16) - int(a, 16)
                for v in z["ExecMaps"]
                if not v[2] or v[2].startswith("[anon:")
                for a, b in [v[0].split("-")]
            ),
            "executable map accounting",
        )
        if stage != "control-released":
            verify(r["Offset"] == off, "operand offset")
        if stage in CONTROL_STAGES:
            ctr += 1
            verify(r["Check"]["Name"] == "live" and r["ControlChecks"] == ctr, "control instance")
        if stage not in (*CONTROL_STAGES, "load", "recheck-first", "rotate"):
            continue
        check = r["Check"]
        live = check["Name"] == "live"
        if stage == "load":
            verify(check["Name"] == "guest-" + str(r["Step"] - 1), "guest name")
            inputs.add(check["SHA"])
        if stage == "recheck-first":
            # Each host replacement retires the preceding guest.
            first_live = n - 1 if kind == "hosts" else 0
            verify(check["Name"] == f"guest-{first_live}", "first instance")
        if stage == "rotate":
            verify(check["Name"] == f"guest-{(r['Step'] - 1) % n}", "rotating instance")
        expected_delta = (
            r["Step"] - 1
            if stage == "load"
            and kind in ("distinct", "cached-distinct", "cached-reverse", "rotate", "budget", "tables")
            else 0
        )
        if stage == "rotate":
            expected_delta = (r["Step"] - 1) % n
        verify(check["Delta"] == expected_delta, "wrong executable constant")
        digest = (
            sha
            if live
            else hashlib.sha256(
                src[:off] + operand(1013904223 + expected_delta) + src[off + 5 :]
            ).hexdigest()
        )
        verify(check["SHA"] == digest, "variant digest")
        if not live and kind == "tables":
            verify(
                check["Call"] == 0 and r["TargetHeld"] == r["Code"]["Held"] - rows[1]["Code"]["Held"],
                "table budget",
            )
            continue
        calls[check["Name"]] = calls.get(check["Name"], 0) + 1
        k = calls[check["Name"]]
        expected = affine(123, expected_delta, k * 93) if fixture else affine(57, expected_delta, 31)
        verify(
            check["Call"] == k and check["Got"] == check["Want"] == expected,
            f"{mode} {kind} {stage} {check} expected={expected}",
        )
        verify(
            check["Returned"] == (42 if fixture else k) and check["Balance"] == (0 if fixture else k),
            "probe or balance",
        )
        if kind == "large" and not live:
            verify(check["Bulk"] == (12345 + p["ExtraAdds"] * 122333) & MASK, "bulk result")
    verify(
        len(inputs)
        == (
            n
            if kind in ("distinct", "cached-distinct", "cached-reverse", "rotate", "budget", "tables")
            else 1
        ),
        "input count",
    )
    stages = {r["Stage"]: r for r in rows}
    base, load = stages["baseline"], stages["loaded"]
    if plain:
        verify(
            "Quick" not in load and load["Guest"]["Compile"] == load["Host"]["Compile"] == 0,
            "plain build contains probes",
        )
        return stages
    compile_count = load["Guest"]["Compile"] - base["Guest"]["Compile"]
    verify(1 <= compile_count <= n, "guest compile counts")
    host_runs = n if kind == "hosts" or kind.startswith(("shared-", "private-")) else 1
    expected_hosts = host_runs * 2 if fixture else 0
    verify(load["Host"]["Compile"] - base["Host"]["Compile"] == expected_hosts, "host compile count")
    expected_stores = load["Guest"]["Store"] - base["Guest"]["Store"]
    if kind in ("cached", "concurrent", "shared-concurrent", "coalesced", "shared-serial"):
        verify(expected_stores == 1, "unexpected shared cache inserts")
    if kind in (
        "distinct",
        "cached-distinct",
        "cached-reverse",
        "rotate",
        "tables",
        "budget",
        "private-serial",
        "private-concurrent",
    ):
        verify(compile_count == n, "different modules or isolated engines")
    if kind in ("reuse", "hosts", "coalesced", "large"):
        verify(compile_count == 1, "single module")
    if mode == "L-Q":
        for side in ("Host", "Guest"):
            for r in rows:
                t = r[side]
                verify(
                    t["Compile"] == t["Link"] == t["Linked"] and t["Units"] >= t["Compile"],
                    "compile/link",
                )
                verify(t["Store"] <= t["Compile"], "cache stores exceed link count")
        verify(
            base["Host"]["Link"] == 2 and base["Guest"]["Link"] == 1,
            "control link count",
        )
        verify(load["Guest"]["Workers"] == p["Workers"], "workers")
        if kind == "large":
            verify(load["Guest"]["Units"] - base["Guest"]["Units"] > 1, "multiple translation units")
    if mode.startswith("J-"):
        verify(load["Quick"]["Available"], "JIT unavailable")
        if mode == "J-I":
            verify(load["Quick"]["Stats"]["Compiled"] == 0, "interpreter baseline")
        if kind == "tables":
            verify(
                load["Quick"]["Stats"] == base["Quick"]["Stats"],
                "unexpected compilation of function bodies",
            )
    return stages


def value(r, key):
    val = r
    for part in key.split("."):
        if not isinstance(val, dict):
            return 0
        val = val.get(part, 0)
    return val or 0


def flatten(r):
    d = {
        key: r[key]
        for key in (
            "Stage",
            "Step",
            "ControlChecks",
            "Heap",
            "HeapInuse",
            "TotalAlloc",
            "HeapSys",
            "HeapReleased",
            "NumGC",
        )
    }
    d.update({key: v for key, v in r["Proc"].items() if key != "ExecMaps"})
    d.update({f"{k}{name}": v for k in ("Host", "Guest") for name, v in r[k].items()})
    d.update(r["Code"])
    d["TargetHeld"] = r.get("TargetHeld", "")
    for key in (
        "Compiled",
        "Interpreted",
        "Optimized",
        "OSR",
        "Dropped",
        "DroppedReplaced",
        "InstrExits",
        "Refused.budget",
    ):
        d[key] = value(r, "Quick.Stats." + key)
    return d


def recalculate(name, res, traced, plain=False):
    stages = validate(res, traced, plain)
    p = res["plan"]
    info = dict(
        file=name,
        mode=p["Mode"],
        scenario=p["Scenario"],
        n=p["N"],
        workers=p["Workers"],
        rep=res["rep"],
        budget=p["Budget"],
        reason=res["reason"],
    )
    base = flatten(stages["baseline"])
    loaded = flatten(stages["loaded"])
    previous = flatten(stages["host"])
    rows = []
    for r in res["stages"]:
        f = flatten(r)
        point = {**info, **f}
        for field in ("Heap", "RSS", "ExecAnon", "ExecAnonRSS", "TotalAlloc", "VmSize", "Held"):
            point[field + "Delta"] = f[field] - base[field]
        for k in (
            "Heap",
            "RSS",
            "ExecAnon",
            "ExecAnonRSS",
            "TotalAlloc",
            "Held",
            "GuestCompile",
            "GuestLinked",
            "HostCompile",
            "HostLinked",
        ):
            point[k + "Step"] = f[k] - previous[k] if f["Stage"] == "load" else ""
        if f["Stage"] == "load":
            previous = f
        rows.append(point)
    record = dict(info)
    for side in ("Host", "Guest"):
        for field in FIELDS:
            col = side + field
            record[col] = loaded[col] - base[col]
    for k in ("Compiled", "Interpreted", "Optimized", "OSR", "Dropped", "InstrExits", "Refused.budget"):
        record[k] = loaded[k] - base[k]
    for k in ("GuestPeak", "HostPeak", "BufferPeak", "BufferFallback", "Reused", "Decommit"):
        record[k] = loaded[k]
    record["ProcHWM"] = max(r["VmHWM"] for r in rows)
    record["RSSSamplePeak"] = max(r["RSS"] for r in rows)
    record["HeapSamplePeak"] = max(r["Heap"] for r in rows)
    for field in ("LastTailGuest", "LastTailHost", "EmptySorted"):
        record[field] = flatten(stages["compiled-closed"]).get(field, 0)
    record["BudgetMax"] = max((r["TargetHeld"] or 0) for r in rows)
    for stage in ("runtime", "host", *CONTROL_STAGES[1:], "control-released"):
        v = flatten(stages[stage])
        for field in ("ExecAnon", "ExecAnonRSS", "RSS", "Heap", "VmSize", "Held", "Unmapped"):
            record[stage + "_" + field] = v[field] - base[field]
    for k in ("ExecAnon", "Heap", "RSS", "TotalAlloc"):
        record["per_load_" + k] = round((loaded[k] - flatten(stages["host"])[k]) / p["N"], 2)
    for item in [record, *rows]:
        mark_unavailable(item, plain)
    return record, rows


def mark_unavailable(row, plain):
    """Do not report unsupported measurements as a measured zero."""
    mode = "plain" if plain else row["mode"]
    for key in row:
        if plain and key.startswith(("Host", "Guest")):
            row[key] = ""
        if mode != "L-Q" and (
            key.startswith("Buffer")
            or key.startswith(("Guest", "Host"))
            and key.endswith(("Peak", "Link", "Linked", "Units", "ILBytes", "Workers", "LinkedStep"))
        ):
            row[key] = ""
        if not mode.startswith("J-") and key in (
            "Compiled",
            "Interpreted",
            "Optimized",
            "OSR",
            "Dropped",
            "DroppedReplaced",
            "InstrExits",
            "Refused.budget",
        ):
            row[key] = ""
        if mode != "J-C" and (
            key in ("Reused", "Decommit", "Returned", "TargetHeld", "BudgetMax", "HeldDelta", "HeldStep")
            or key.endswith("Held")
        ):
            row[key] = ""
        if mode not in ("L-C", "W-C") and key in ("LastTailGuest", "LastTailHost", "EmptySorted"):
            row[key] = ""
        if mode not in ("L-C", "W-C", "J-C") and key.endswith("Unmapped"):
            row[key] = ""
    if mode == "L-Q":
        row["HostStore"] = ""
    row["JITLimitBytes"] = (row["budget"] or 64 << 20) if row["mode"] == "J-C" else ""


def csv_bytes(rows):
    stream = io.StringIO()
    w = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return stream.getvalue().encode()


def check_deps(text):
    unwanted = [
        p
        for p in text.splitlines()
        if p in ("plugin", "runtime/cgo") or p.startswith(("cmd/compile", "cmd/link"))
    ]
    verify(not unwanted, unwanted)


def check_builds(root, meta):
    table = []
    bare = {}
    for key, (mod, version, revision, modes) in ENGINES.items():
        if not set(modes).intersection(meta["modes"]):
            continue
        d = root / key
        dl = json.loads((d / "download.json").read_text())
        verify(dl["Version"] == version and dl["Path"] == mod, "unexpected " + key + " module")
        if dl.get("Origin"):
            verify(dl["Origin"]["Hash"] == revision, "module revision")
        sums = (HERE / f"locks/{key}.sum").read_text().splitlines()
        verify(f"{mod} {version} {dl['Sum']}" in sums, "dependency digest")
        graph = (d / "modules.log").read_text()
        verify("=>" not in graph, "consumer module replace")
        info = (d / "version.log").read_text()
        verify(
            "CGO_ENABLED=0" in info and "go1.27.5" in info and "quickjs_jit" in info, "build settings"
        )
        check_deps((d / "deps.log").read_text())
        required = [(mod, version)]
        if key == "qbe":
            required += [("modernc.org/jit/qbe", "v0.7.0"), ("modernc.org/qbe", "v0.20.5")]
        for name, v in required:
            verify(name + " " + v in graph.splitlines() and f"\t{name}\t{v}" in info, "module graph")
        verify("all modules verified" in (d / "verified.log").read_text(), "verification")
        verify("PASS" in (d / "test.log").read_text(), "unit tests")
        if meta["suite"] == "plain":
            verify(not (d / "instrumented.json").exists(), "plain build probes")
            commands = [json.loads(line) for line in (d / "commands.jsonl").read_text().splitlines()]
            verify(
                any(c[:2] == ["go", "build"] and "-mod=readonly" in c for c in commands),
                "plain build command",
            )
            continue
        verify(json.loads((d / "instrumented.json").read_text()), "diagnostic provenance")
        if meta["suite"] == "basic":
            continue
        entries = json.loads((d / "minimal.json").read_text())
        families = {key, "bare"} | ({"I"} if key == "wazero" else set())
        verify(
            {(e["family"], e["flags"]) for e in entries}
            == {(k, opt) for k in families for opt in ("normal", "stripped")},
            "size variants",
        )
        for r in entries:
            family, flags = r["family"], r["flags"]
            expected_modes = {"quick": "ic", "wazero": "ic", "I": "i", "qbe": "c", "bare": "c"}[family]
            verify(set(r["checks"]) == set(expected_modes), "minimal mode")
            for t in r["checks"].values():
                verify(t["code"] == 0 and t["stdout"] == "4294967295\n", "minimal execution")
                if meta["strace"]:
                    verify(t["processes"] == supervise.validate_trace(t["trace"]), "minimal trace")
            check_deps((d / (family + "-" + flags + ".deps")).read_text())
            binary = (d / (family + "-" + flags + ".version")).read_text()
            for flag in ("-trimpath=true", "go1.27.5", "CGO_ENABLED=0", "quickjs_jit", "GOAMD64=v1"):
                verify(flag in binary, flag)
            if family == "bare":
                identity = (r["bytes"], r["sha"])
                verify(
                    bare.setdefault(flags, identity) == identity, "empty host changed between consumers"
                )
        for r in entries:
            if r["family"] == "bare" and any(
                t["family"] == "bare" and t["flags"] == r["flags"] for t in table
            ):
                continue
            table.append(
                {k: r[k] for k in ("family", "flags", "bytes", "sha", "input")}
                | {"delta": r["bytes"] - bare[r["flags"]][0]}
            )
    if table:
        verify(len({r["input"] for r in table}) == 1, "minimal hosts changed input")
    return sorted(table, key=lambda r: (r["flags"], r["bytes"]))


def validate_rejection(neg, traced):
    from run import INPUTS

    original = (REPO / "experiments" / INPUTS["L"][0]).read_bytes()
    broken = pressure.extend(original, wrong_type=True)
    digest = hashlib.sha256(broken).hexdigest()
    spec = neg["plan"]
    verify(spec["SHA"] == digest, "negative digest")
    verify(spec["Scenario"] == "wrong-type" and spec["Mode"] == "L-Q", "negative plan")
    verify(json.loads(neg["command"][-1]) == spec, "negative command")
    stages = neg["stages"]
    verify(
        [r["Stage"] for r in stages] == ["initial", "baseline", "runtime", "host"],
        "rejection before guest instantiation",
    )
    verify(
        stages[-1]["Guest"] == stages[1]["Guest"] and stages[1]["Guest"]["Linked"] == 1,
        "negative control",
    )
    off = broken.index(b"\x41" + operand(1013904223)) + 1
    location = f"stage=compile instance=guest-0 sha={digest} delta=0 immediate_offset={off} call=0"
    verify(neg["stderr"].startswith(location + "\n"), "rejection location")
    verify(
        neg["returncode"] != 0 and "invalid module: offset 0x3d2: unknown local 0" in neg["stderr"],
        "expected local validation error",
    )
    if traced:
        verify(neg["trace_check"] == supervise.validate_trace(neg["trace"]), "negative trace")


def check_rejection(root, meta):
    if meta["suite"] in ("basic", "plain") or "L-Q" not in meta["modes"]:
        return 0
    neg = json.loads(gzip.decompress((root / "wrong-type.json.gz").read_bytes()))
    validate_rejection(neg, bool(meta["strace"]))
    return 1


def summarize(root, check=False):
    from run import jobs

    meta = json.loads((root / "environment.json").read_text())
    expected = {
        f"{mode}.{kind}.{n}.w{workers}.{rep}.json.gz": (mode, kind, n, workers, budget, rep)
        for mode in meta["modes"]
        for kind, n, workers, budget, rep in jobs(mode, meta["suite"])
    }
    files = sorted((root / "raw").glob("*.json.gz"))
    failures = sorted(set(expected).symmetric_difference({f.name for f in files}))
    records = []
    stages = []
    sizes = []
    rejected = 0
    errors = (KeyError, ValueError, OSError, TypeError, IndexError, RuntimeError, EOFError)
    try:
        verify(
            meta["go"] == "go version go1.27.5 linux/amd64" and meta["limits"] == supervise.LIMITS,
            "platform",
        )
        verify(meta["env"] == supervise.ENV, "guest environment")
        sizes = check_builds(root, meta)
        rejected = check_rejection(root, meta)
    except errors as e:
        failures.append(f"build or negative control: {e}")
    for f in files:
        try:
            data = json.loads(gzip.decompress(f.read_bytes()))
            p = data["plan"]
            verify(
                (p["Mode"], p["Scenario"], p["N"], p["Workers"], p["Budget"], data["rep"])
                == expected[f.name],
                "job mismatch",
            )
            record, group = recalculate(
                f.name, data, meta["strace"] is not None, meta["suite"] == "plain"
            )
            records.append(record)
            stages.extend(group)
        except errors as e:
            failures.append(f"{f.name}: {e}")

    def emit(name, raw):
        dest = root / name
        compressed = name.endswith(".gz")
        if check:
            if not dest.exists():
                failures.append("missing " + name)
                return
            stored = dest.read_bytes()
            if (gzip.decompress(stored) if compressed else stored) != raw:
                failures.append("changed " + name)
        else:
            dest.write_bytes(gzip.compress(raw, mtime=0) if compressed else raw)

    if records:
        emit("runs.csv", csv_bytes(records))
        emit("stages.csv.gz", csv_bytes(stages))
        if any(x["scenario"] == "distinct" for x in stages):
            emit("growth.svg", curves.render(stages))
    if sizes:
        emit("sizes.csv", csv_bytes(sizes))
    counts = dict(
        verified=len(records),
        snapshots=len(stages),
        expected_rejections=rejected,
        process_trace=bool(meta["strace"]),
        failures=failures,
    )
    emit("checks.json", (json.dumps(counts, indent=2) + "\n").encode())
    print(
        f"verified={len(records)} snapshots={len(stages)} rejected={rejected} failures={len(failures)}"
    )
    if meta["suite"] == "all":
        failures.extend(summarize(root / "plain", check))
    return failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--check", action="store_true", help="compare to saved tables without writing")
    args = parser.parse_args()
    failures = summarize(args.run, args.check)
    if failures:
        sys.exit("\n".join(failures))
