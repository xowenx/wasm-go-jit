"""P22 only. Patch a private copy of lab, reuse its hosts, keep each process record."""

import gzip
import json
import os
import shutil
import subprocess as sp
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1] / "lab"
DATA = LAB / "records/final"
sys.path.insert(0, str(LAB))

import bench
import build
import compare
import control
import execution
import lifetime
import products
import series

from witness import witness

BASE = "L-C"
FUSED = "fused"
SIDES = (BASE, FUSED)
BUSINESS = ("original", "trap", "constant", "length", "renumber")
INITIAL = (*BUSINESS, "nodes", "dense", "slot", "witness")
CASES = (*INITIAL, "explicit", "numeric", "startfail", "dirty", "owned")
POINTS = (("warm", 1024, 64), ("timed", 1024, 0), ("timed", 1024, 128))
OTHERS = (BASE, "J-C", "J-I")
INC = 1 << 20
V1 = "wasmgc-lab/1"
V2 = "wasmgc-lab/p22-path-1"
MODE = {FUSED: BASE, BASE: BASE, "J-C": "J-C", "J-I": "J-I"}


def command(directory, *args):
    return sp.check_output(args, cwd=directory, text=True, stderr=sp.STDOUT)


def inputs(work):
    control.fixtures(work)
    wire, cases = witness()
    d = work / "inputs"
    (d / "witness.wasm").write_bytes(wire)
    control.dump(
        d / "witness.plan",
        {
            "SHA": control.sha(wire),
            "Calls": [{"instance": 0, "name": name, "args": args} for name, args, *_ in cases],
        },
    )


def build_trial(root, out):
    env = {
        "CGO_ENABLED": "0",
        "GOWORK": "off",
        "GOENV": "off",
        "GOAMD64": "v1",
        "GOFLAGS": "",
        "GOEXPERIMENT": "",
        "GOTOOLCHAIN": "local",
        "GOMAXPROCS": "4",
    }
    os.environ.update(env)
    assert command(LAB, "go", "version").strip() == "go version go1.27.5 linux/amd64"
    assert (
        control.sha((LAB / "front/emit.go").read_bytes())
        == "a3cc7a8c9efd62e76cf85073435c9d938fbacc46926039c620d3f9b6ca8a2ec8"
    )
    assert (
        control.sha((LAB / "roots/roots.go").read_bytes())
        == "e990da2fb8af36cdee82f1a7fda9d018ee5c2186a66ee02732b2c2dafc5c1d68"
    )
    out.mkdir()
    control.dump(
        out / "build.json",
        dict(
            time=datetime.now(timezone.utc).isoformat(),
            env=env,
            go=command(LAB, "go", "version").strip(),
            node=command(LAB, "node", "--version").strip(),
            python=sys.version.split()[0],
            sources={p.name: control.sha(p.read_bytes()) for p in sorted(HERE.glob("*")) if p.is_file()},
        ),
    )
    for side in SIDES:
        d = out / side
        d.mkdir()
        work = root / side
        inputs(work)
        src = LAB
        if side == FUSED:
            src = work / "copy" / "wasmgc" / "lab"
            for folder in ("cmd", "front", "roots", "fixtures", "host"):
                shutil.copytree(LAB / folder, src / folder)
            shutil.copyfile(LAB / "go.mod", src / "go.mod")
            for rel in ("loader/next/artifacts/p14/original.wasm", "shadow-stack/nodes.wasm"):
                target = src.parents[1] / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(LAB.parents[1] / rel, target)
            print(command(src, "patch", "--batch", "--fuzz=0", "-p1", "-i", HERE / "path.patch"), end="")
            command(src, "gofmt", "-w", "front/emit.go", "roots/roots.go")
            shutil.copyfile(HERE / "contract_test.go.txt", src / "front/path_test.go")
        os.environ["P22_BASE"] = str(root / BASE)
        (d / "unit.log").write_text(command(src, "go", "test", "-count=1", "-v", "./..."))
        build.ROOT = src
        for key in ("w", "j", "jd") if side == BASE else ("w",):
            build.build(work, key, d / "build")
        if side == BASE:
            log = d / "build/jd.build.log"
            log.write_text(
                log.read_text()
                .replace(command(LAB, "go", "env", "GOMODCACHE").strip(), "$GOMODCACHE")
                .replace(sys.executable, "$PYTHON")
            )
        command(src, "go", "build", "-trimpath", "-o", work / "bin/products", "./cmd/products")
        (d / "emit.log").write_text(command(work, "bin/products", "inputs", "products", *CASES))
        compare.replay(DATA / "p20", work)
        compare.inputs(work)
        files = [work / "products" / (k + ".wasm") for k in CASES]
        wire = command(work, "node", LAB / "fixtures/validate.mjs", *files)
        (d / "v8.jsonl").write_text(wire)
        desc = {
            k: [p.read_bytes().hex(), json.loads(p.with_suffix(".json").read_bytes())]
            for p, k in zip(files, CASES, strict=True)
        }
        compare.save_json(d / "products.json.gz", desc)
        build.ROOT = LAB
    (out / "witness.wasm").write_bytes(witness()[0])
    (out / "witness-v8.json").write_text(command(root / BASE / "inputs", "node", HERE / "witness.mjs"))


def check_products(out, side, calibration=False):
    d = out / side
    desc = compare.load_json(d / "products.json.gz")
    result = {}
    for row, name in zip(control.read(d / "v8.jsonl"), INITIAL if calibration else CASES, strict=True):
        assert row == dict(file=name + ".wasm", ok=True, error="")
        encoded, p = desc[name]
        wire = bytes.fromhex(encoded)
        m = p["Manifest"]
        assert control.sha(wire) == p["OutputSHA"]
        assert m["Version"] == (V1 if side == BASE else V2)
        assert control.sha(json.dumps(m, separators=(",", ":")).encode()) == p["ManifestSHA"]
        for s in p["Positions"]:
            assert 0 <= s["StartPC"] < s["EndPC"] <= len(wire) and s["Source"] < s["End"]
        if name != "witness":
            ref = DATA / "p18/products" / (name + ".json")
            old = json.loads(ref.read_bytes())
            if side == BASE:
                assert wire == ref.with_suffix(".wasm").read_bytes() and p == old
            assert p["InputSHA"] == old["InputSHA"]
            assert (old["OutputSHA"] != p["OutputSHA"]) == (side == FUSED and name in BUSINESS)
        else:
            assert p["InputSHA"] == control.sha(witness()[0])
        result[name] = p
    return result


def semantics(calibration=False):
    yield "contracts", "original", ["start"], True
    yield "contracts", "witness", [], True
    yield "contracts", "nodes", ["phase"], True
    if not calibration:
        yield "contracts", "numeric", [], True
    for mode, action, case, args in lifetime.plan():
        if (
            mode == BASE
            and (
                case in ("nodes", "slot", "dense")
                or (not calibration and case in ("explicit", "startfail", "dirty", "owned"))
            )
            and action != "absent"
        ):
            yield action, case, args, True
    for diag in (False, True):
        for name in (*BUSINESS, "nodes", "witness"):
            yield "compare", name, [name + ".plan"], diag


def source_error(row, at):
    desc = (
        "null reference"
        if row["trap"] == "null"
        else f"array index {row['args'][0] & 0xFFFFFFFF} out of bounds"
    )
    expected = f"{desc} at source offset {at} (recovered by wazero)"
    assert row["error"].splitlines()[0] == expected, (row["name"], expected)


def compare_witness(out, calls):
    wire, cases = witness()
    assert (out / "witness.wasm").read_bytes() == wire
    refs = json.loads((out / "witness-v8.json").read_bytes())
    for (fn, args, expected, *at), row, v8 in zip(cases, calls, refs, strict=True):
        assert row["name"] == v8["name"] == fn and row["args"] == v8["args"] == args
        assert row["roots_after"] == 0 and row["instance"] == 0
        if isinstance(expected, list):
            assert not row["trap"] and v8["result"] == row["result"] == expected
        else:
            assert row["trap"] == expected and not row["result"]
            assert {"bounds": "out of bounds", "null": "null", "other": "divide by zero"}[expected] in v8[
                "error"
            ]
            if at:
                source_error(row, at[0])
            else:
                assert "divide by zero" in row["error"]


def business_counts(calls):
    # Successful and rejected guest operations take different paths.
    starts, paths = 2, 0
    for c in calls:
        k = c["name"]
        if k == "@rebuild":
            starts += 1
        elif k == "trap_access":
            paths += 1
        elif k in ("used", "reserve"):
            paths += int(c["args"][0] >= 0)  # length
            paths += int(c["result"] != [-2])  # read
            paths += 2 * int(k == "reserve" and c["result"][0] >= 0)  # write + reread
        else:
            assert k == "work"
    return starts, paths


def passed(r):
    assert r["raw"]["status"] == "PASS" and r["exit"] == 0 and "stop" not in r, (
        r["action"],
        r["case"],
        r.get("stop"),
        r["raw"].get("error", "")[:150],
    )
    assert r["raw"]["source_sha256"] == r["input_sha256"]


def validate_semantics(out, side, prods, calibration=False):
    observations = []
    records = compare.load_json(out / side / "semantic.json.gz")
    for r, task in zip(records, semantics(calibration), strict=True):
        action, case, args, diag = task
        assert (r["action"], r["case"], r["args"], r["diagnostic"]) == task and r["mode"] == BASE
        passed(r)
        g = r["raw"]
        products.shared(r, prods)
        if case == "numeric":
            # No imports. The adapter is never registered (install.go.txt:55).
            assert action == "contracts" and diag and g["bindings"] == 0 and "root_summary" not in g
            assert not args and not g["callbacks"] and g["output_sha256"] == g["source_sha256"]
        elif diag:
            assert g["root_summary"]["counts"]["After"] == 0
            if action != "contracts" or args:
                assert execution.mode_of(r) == "wazevo"
        if action == "contracts":
            assert g["cache_hit"] and g["callbacks_before_start"] == 0
            rejected = {v["case"] for v in g["rejections"]}
            assert "version" in rejected
            assert all(t["callbacks"] == 0 and not t["hit"] and t["error"] for t in g["rejections"])
            if case == "numeric":
                assert g["bindings"] == 0 and g["callbacks"] == 0 and rejected == {"version"}
                continue
            assert {
                "version",
                "operation",
                "name",
                "parameters",
                "results",
                "missing",
                "namespace",
            } <= rejected
            if case == "witness":
                assert "same_signature" in rejected
        elif action == "compare":
            calls = g["calls"]
            if case == "witness":
                compare_witness(out, calls)
            else:
                oracle = DATA / "p20/oracle"
                model = compare.load_json(oracle / (case + ".json.gz"))
                v8 = compare.load_json(oracle / "raw" / (case + ".v8.json.gz"))
                assert model["sha256"] == r["input_sha256"]
                assert compare.first_difference(r, model, v8) is None
            if case == "trap":
                bounds = [c for c in calls if c["trap"]]
                assert len(bounds) == 2
                assert [c["args"] for c in bounds] == [[32], [-1]]
                for c in bounds:
                    assert c["name"] == "trap_access" and c["trap"] == "bounds"
                    source_error(c, 351)
            if diag and case in BUSINESS:
                starts, count = business_counts(calls)
                observed = g["root_summary"]["callbacks"]
                assert observed == 3 * starts + (1 if side == FUSED else 4) * count, (
                    case,
                    starts,
                    count,
                    observed,
                )
                observations.append(
                    dict(
                        side=side,
                        case=case,
                        actions=len(calls),
                        starts=starts,
                        paths=count,
                        callbacks=observed,
                    )
                )
        else:
            evidence, flag = lifetime.validate(r)
            assert evidence != "unconfirmed", (side, task, flag)
            if action == "lifetime" and args == ["normal"]:
                assert g["root_summary"]["callbacks"] == 4150
    return observations


def schedules(calibration=False):
    for p in (1, 4):
        for event in ("gc", "pre", "cancel", "gc", "cancel"):
            for switch in ("off", "on"):
                n = 4 * INC if not calibration and p == 1 and event == "gc" else INC
                yield p, ["work", event, switch, n]


def check_schedule(out, side, prods):
    rows = []
    for r, (p, args) in zip(compare.load_json(out / side / "schedule.json.gz"), schedules(), strict=True):
        assert r["args"] == args and r["P"] == p and r["diagnostic"]
        passed(r)
        products.shared(r, prods)
        g = r["raw"]
        assert r["case"] == "witness" and r["mode"] == BASE and execution.mode_of(r) == "wazevo"
        event, enabled = args[1], args[2] == "on"
        assert g["roots_after"] == g["root_summary"]["counts"]["After"] == 0
        stop = enabled and event != "gc"
        assert g["closed"] == stop and (g["after"] == "rebuilt" if stop else g["after"] == "reused")
        assert bool(g.get("returned_error")) == stop
        if stop:
            assert not g["registered_after_close"] and "cancel" in g["returned_error"].lower()
        if event != "pre":
            assert g["requested_during"] and g["completed_during"], (side, p, args, g["window"])
        if event == "gc":
            assert g["num_gc_delta"] > 0
        # reset: array, drop(null), copy (tee), copy (get), new, global_write, drop. Two short checks of 64 iterations.
        unit = 1 if side == FUSED else 4
        count = g["root_summary"]["callbacks"]
        extra = count - 7 * (1 + stop) - 128 * unit
        if not stop:
            assert extra == args[-1] * unit, (side, count, extra)
        elif event == "pre":
            assert extra == 0
        else:
            assert 0 < extra < args[-1] * unit
        rows.append(
            dict(
                side=side,
                P=p,
                event=event,
                iterations=args[-1],
                switch=args[2],
                requested=g["requested_during"],
                completed=g["completed_during"],
                interrupted=stop,
                after=g["after"],
                callbacks_in_call=extra,
            )
        )
    return rows


def capture(path, it):
    rows = []
    try:
        for row in it:
            rows.append(row)
            passed(row)
    finally:
        compare.save_json(path, rows)


def gates(root, out):
    for side in SIDES:
        work = root / side
        d = out / side
        prods = check_products(out, side)
        capture(
            d / "semantic.json.gz",
            (
                control.run(work, BASE, a, c, *args, diagnostic=diag, as_gib=32, timeout=25)
                for a, c, args, diag in semantics()
            ),
        )
        print(side, validate_semantics(out, side, prods), flush=True)
        capture(
            d / "schedule.json.gz",
            (
                control.run(work, BASE, "sched", "witness", *args, diagnostic=True, procs=p, timeout=25)
                for p, args in schedules()
            ),
        )
        print(side, "GC/cancel cases", len(check_schedule(out, side, prods)), flush=True)


def readiness(out):
    # Apply P21 gates to the actual products on each side. Keep the original
    # direct and smoke records as historical prerequisites only.
    checks = {}
    for side in SIDES:
        e = bench.Evidence(DATA, LAB.parent / "direct/records", LAB.parent / "smoke/records")
        if side == BASE:
            for j in ("J-I", "J-C"):
                for job, _, _ in POINTS:
                    assert not e.reasons(j, job)
                checks[j] = e
        e.products = check_products(out, side)
        validate_semantics(out, side, e.products)
        check_schedule(out, side, e.products)
        e.p18, e.p19 = [], []
        for r in compare.load_json(out / side / "semantic.json.gz"):
            g = r["raw"]
            name = r["case"]
            if r["action"] == "contracts":
                e.p18.append(
                    dict(
                        mode=BASE,
                        name=name,
                        action=r["action"],
                        status=g["status"],
                        output=g["output_sha256"],
                    )
                )
            elif r["action"] == "compare":
                key = compare.ident(name, BASE, r["diagnostic"])
                if name == "original":
                    model = compare.load_json(DATA / "p20/oracle/original.json.gz")
                    e.p20[key] = dict(
                        status=g["status"],
                        calls=len(g["calls"]),
                        model_rows=len(model["calls"]),
                        evidence=execution.mode_of(r),
                    )
            else:
                weak, _ = lifetime.validate(r)
                e.p19.append(
                    dict(
                        mode=BASE,
                        action=r["action"],
                        source=name,
                        arg=next(iter(r["args"]), ""),
                        status=g["status"],
                        weak=weak,
                        after=str(g["root_summary"]["counts"]["After"]),
                    )
                )
        for job, _, _ in POINTS:
            assert not e.reasons(BASE, job)
        checks[side] = e
    return checks


def request(root, side, point, diag):
    job, n, tasks = point
    action, args = bench.command(job, n, tasks)
    return control.run(
        root / (FUSED if side == FUSED else BASE),
        MODE[side],
        action,
        "original",
        *args,
        diagnostic=diag,
        as_gib=32,
        timeout=15,
        bench=not diag,
    )


def diagnostics(d, checks):
    records = compare.load_json(d / "diagnostics.json.gz")
    rows = []
    for (side, point), r in zip(((s, p) for s in MODE for p in POINTS), records, strict=True):
        mode = MODE[side]
        observed = checks[side].validate(r, (mode, *point), True)
        assert observed == execution.EXPECTED[mode], (side, point, observed)
        job, n, tasks = point
        g = r["raw"]
        count = ""
        if side in SIDES:
            count = g["root_summary"]["callbacks"]
            units = 1 + 3 * (n + 32 * (job == "warm"))
            assert count == 3 + units * (2 if side == FUSED else 8), (side, point, count)
        rows.append(
            dict(
                side=side,
                job=job,
                tasks=tasks,
                observed=observed,
                callbacks=count,
                balance=g["balance"],
                checksum=g["checksum"],
            )
        )
    return rows


def order():
    # Same shift and parity as lab/bench.py, different comparison list.
    pairs = [(p, left) for p in POINTS for left in OTHERS]
    for block in range(bench.REPEATS):
        for slot in range(len(pairs)):
            i = (block * 7 + slot) % len(pairs)
            point, left = pairs[i]
            ab = (i + block) % 2 == 0
            for pos, side in enumerate((left, FUSED) if ab else (FUSED, left)):
                yield dict(
                    block=block,
                    slot=slot,
                    job=point[0],
                    pairs=point[1],
                    tasks=point[2],
                    left=left,
                    right=FUSED,
                    order="AB" if ab else "BA",
                    position=pos,
                    mode=side,
                )


def sample_rows(d, checks):
    with gzip.open(d / "processes.jsonl.gz", "rt") as f:
        for spec, line in zip(order(), f, strict=True):
            key, r = json.loads(line)
            assert key == spec
            alias = spec["mode"]
            mode = MODE[alias]
            point = (spec["job"], spec["pairs"], spec["tasks"])
            observed = checks[alias].validate(r, (mode, *point), False)
            assert observed == ("counters-only" if mode.startswith("J-") else "unverified"), (spec, observed)
            g = r["raw"]
            assert r["address_gib"] is None and r["rss_mib"] is None
            assert g["status"] == "PASS" and r["exit"] == 0
            times = {k: g.get(k, "") for k in bench.TIMES}
            if point[0] == "timed":
                times["cold_ns"] = r["cold_ns"]
                times["startup_ns"] = g["entry_wall"] - r["launch_wall"]
                assert times["startup_ns"] > 0
                if not point[2]:
                    times["work_ns"] = ""
            yield dict(
                **spec,
                **times,
                status=g["status"],
                balance=g["balance"],
                checksum=g["checksum"],
                output_sha256=g.get("output_sha256", ""),
            )


def tables(out):
    checks = readiness(out)
    result = {"business.csv": [], "schedule.csv": [], "decisions.csv": []}
    for side in SIDES:
        result["business.csv"].extend(validate_semantics(out, side, checks[side].products))
        result["schedule.csv"].extend(check_schedule(out, side, checks[side].products))
    data = []
    for part in ("first", "second"):
        d = out / part
        result[part + "/diagnostics.csv"] = diagnostics(d, checks)
        rows = list(bench.aggregate(sample_rows(d, checks)))
        assert all(r["count"] == r["required"] for r in rows)
        result[part + "/paired.csv"] = rows
        data.append({(r["job"], r["tasks"], r["left"], r["metric"], r["order"]): r for r in rows})
    for job, _, tasks in POINTS:
        for metric in ["hot_short_ns", "hot_work_ns"] if job == "warm" else ["first_ns", "total_ns"]:
            for left in OTHERS:
                cells = [[table[job, tasks, left, metric, k] for k in ("all", "AB", "BA")] for table in data]
                row = dict(
                    job=job, tasks=tasks, metric=metric, left=left, right=FUSED, winner=series.stable(*cells)
                )
                for n, (all_, ab, ba) in enumerate(cells, 1):
                    for key in ("left_p50", "right_p50", "delta_p50", "left_wins", "right_wins"):
                        row[key + "_" + str(n)] = all_[key]
                    for group in (ab, ba):
                        row[group["order"] + "_" + str(n)] = group["delta_p50"]
                result["decisions.csv"].append(row)
    return result


def measure(root, out):
    checks = readiness(out)
    for part in ("first", "second"):
        d = out / part
        d.mkdir()
        capture(d / "diagnostics.json.gz", (request(root, s, p, True) for s in MODE for p in POINTS))
        diagnostics(d, checks)
        print(part, "diagnostics passed", flush=True)
        with gzip.open(d / "processes.jsonl.gz", "xt") as f:
            for spec in order():
                r = request(root, spec["mode"], (spec["job"], spec["pairs"], spec["tasks"]), False)
                f.write(json.dumps([spec, r], separators=(",", ":")) + "\n")
                passed(r)
        assert len(list(sample_rows(d, checks))) == len(list(order()))
        print(part, "pairs checked", flush=True)
    for filename, rows in tables(out).items():
        control.write_rows(out / filename, rows)


def verify(out):
    for filename, rows in tables(out).items():
        text_rows = [{k: str(v) for k, v in row.items()} for row in rows]
        assert text_rows == control.rows(out / filename), filename
    print("P22 verified: products, semantics, scheduling, diagnostics, both paired rounds")


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "check":
        verify(HERE.parent / "records")
    elif len(sys.argv) == 3 and sys.argv[1] in ("run", "check"):
        root = Path(sys.argv[2]).resolve()
        out = root / "records"
        if sys.argv[1] == "run":
            root.mkdir()
            build_trial(root, out)
            gates(root, out)
            measure(root, out)
        verify(out)
    else:
        raise SystemExit("Usage: run.py run NEW_DIRECTORY | check [EXISTING_DIRECTORY]")
