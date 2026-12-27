"""Read-only P22 evidence check. No engine, lowering, guest or timer is run."""

import csv
import gzip
import json
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
WASMGC = HERE.parent
LAB = WASMGC / "lab"
DATA = LAB / "records/final"

if not __debug__:
    raise SystemExit("Assertions must be enabled")


def upstream(evidence):
    # Go can exit successfully if a -run filter matches nothing.
    targets = {
        "j-engine": (
            "wasm/internal/engine",
            {
                "TestJITGC",
                "TestOptGC",
                "TestJITGCUnderCollection",
                "TestOptGCUnderCollection",
                "TestJITHostReentry",
                "TestJITDropKeepsFrames",
                "TestJITDropKeepsInterleavedFrames",
            },
            10,
        ),
        "j-api": ("wasm", {"TestHostReentryIsBounded"}, 4),
        "w-lifetime": ("internal/engine/wazevo", {"TestEngine_WasmModulesShareCompiledModule"}, 1),
        "w-api": ("internal/integration_test/engine", {"TestEngineCompiler"}, 8),
        "w-reload": ("internal/integration_test/engine", {"TestEngineCompiler_hammer"}, 3),
        "j-flag": ("internal/jit", {"TestWriteBarrierFlag"}, 1),
        "j-flag-confirm": ("internal/jit", {"TestWriteBarrierFlag"}, 1),
    }
    assert (evidence / "exits.txt").read_text().splitlines() == [k + " 0" for k in targets]
    for key, (pkg, top, count) in targets.items():
        root = "go-quickjs/go-quickjs" if key.startswith("j-") else "tetratelabs/wazero"
        events = list(map(json.loads, (evidence / (key + ".jsonl")).read_text().splitlines()))
        assert all(e["Package"] == f"github.com/{root}/{pkg}" for e in events)
        assert not any(e["Action"] in ("fail", "skip") for e in events)
        assert events[-1]["Action"] == "pass" and "Test" not in events[-1]
        runs = [e["Test"] for e in events if e["Action"] == "run"]
        passed = [e["Test"] for e in events if e["Action"] == "pass" and "Test" in e]
        assert len(set(passed)) == len(passed) == count and sorted(runs) == sorted(passed)
        assert {name for name in passed if "/" not in name} == top
        print(key, len(top), "top-level tests,", count, "pass events including subtests")


def imported_calls(code, imports):
    """Only the ordinary Wasm subset in the selected P18 instruction spans."""
    i = 0
    while i < len(code):
        op = code[i]
        i += 1
        if op in (2, 3, 4, 12, 13, 16, 32, 33, 34, 35, 36, 65):
            # Block type, branch, call, local/global or i32.const. Only call needs the value.
            start = i
            while code[i] & 128:
                i += 1
            i += 1
            if op == 16:
                idx = sum((v & 127) << (7 * k) for k, v in enumerate(code[start:i]))
                if idx < len(imports):
                    yield imports[idx]["Operation"]
        else:
            assert op in (0, 5, 11, 15, 0x45, 0x48, 0x4A, 0x4C, 0x4E, 0x4F, 0x6A, 0x6B, 0x6C), op


def product(name, source):
    base = DATA / "p18/products" / name
    desc = json.loads(base.with_suffix(".json").read_bytes())
    wire = base.with_suffix(".wasm").read_bytes()
    assert sha256(source).hexdigest() == desc["InputSHA"]
    assert sha256(wire).hexdigest() == desc["OutputSHA"]
    with gzip.open(DATA / "p17/ir.jsonl.gz") as f:
        ir = next(r for r in map(json.loads, f) if r["file"] == name + ".wasm")
    assert ir["sha256"] == desc["InputSHA"] and ir["length"] == len(source)
    spans = iter(desc["Positions"])
    imports = desc["Manifest"]["Imports"]
    calls = {}
    for body in ir["ir"]["Bodies"]:
        by_offset = calls[body["Index"]] = {}
        for op in body["Ops"]:
            s = next(spans)
            assert (s["Function"], s["Source"], s["End"]) == (body["Index"], op["Offset"], op["End"])
            segment = wire[s["StartPC"] : s["EndPC"]]
            by_offset[s["Source"]] = list(imported_calls(segment, imports))
    assert next(spans, None) is None
    print(
        name,
        len(source),
        "->",
        len(wire),
        "bytes, import sites by function",
        {k: sum(map(len, v.values())) for k, v in calls.items()},
    )
    return desc, wire, calls


def dispatch(nodes):
    for mode, targets in (("J-I", [0, 1]), ("J-C", [0, 1, 0, 1])):
        with gzip.open(WASMGC / f"direct/records/raw/diag-{mode}-nodes.jsonl.gz") as stream:
            events = list(map(json.loads, stream))
        traps = [e for e in events if e["event"] == "trap"]
        good = [e for e in events if e["event"] == "normal"]
        assert [e["call"] for e in traps] == list(range(1, 513))
        assert all(
            (e["offset"], e["func"], e["phases"], e["hash"], e["active_slots"], e["slot_targets"])
            == (167, 2, 0, 1295462523, 0, targets)
            for e in traps
        )
        assert [(e["result"], e["hash"]) for e in good] == [(42, 1295462523), (42, -1100062597)]
        assert [(e["call"], e["phases"], e["active_slots"]) for e in good] == [(0, 6, 0), (513, 6, 0)]
        print(mode, "P15-J", len(traps), "traps, backing targets", targets)
    for mode in ("J-C", "L-C"):
        with gzip.open(DATA / f"p20/raw/nodes-{mode}-diag.json.gz") as f:
            raw = json.load(f)["raw"]
        assert raw["source_sha256"] == nodes["InputSHA"] and raw["status"] == "PASS"
        shapes = Counter((r["name"], r["trap"]) for r in raw["calls"])
        assert shapes == {("probe", ""): 6, ("probe", "unreachable"): 515, ("@rebuild", ""): 1}
        assert sum(r["args"][:1] in ([0], [-1]) for r in raw["calls"]) == 2
        for i, expected in [(0, 1295462523), (513, -1100062597)]:
            r = raw["calls"][i]
            assert r["args"] == [4096, 0] and r["result"] == [42] and r["globals"]["hash"] == expected
            assert r["phase"] == [1, 2, 3, 4, 5, 6] and not r["trap"]
        assert all(
            r["args"] == [5, 1]
            and r["trap"] == "unreachable"
            and not r["phase"]
            and r["globals"]["hash"] == 1295462523
            for r in raw["calls"][1:513]
        )
        if mode == "J-C":
            d = raw["execution"]["dispatch"]["2"]
            assert d["Dispatch"] == d["Native"] == d["Trap"] + d["Return"] == 521
            assert d["Resumed"] == d["Poll"] + d["Call"] == 45
            assert (d["Return"], d["Trap"], d["Poll"], d["Call"]) == (6, 515, 8, 37)
            assert not any(d[k] for k in ("Interpreter", "OptNative", "OptResumed", "OSR", "Instr"))
        else:
            assert raw["output_sha256"] == nodes["OutputSHA"] and raw["shared"]
            assert raw["root_summary"]["callbacks"] == 6 * 27 + 513 * 8
            assert all(r["roots_after"] == 0 for r in raw["calls"] if r["name"] == "probe")
        print(mode, "P20", len(raw["calls"]), "actions, 521 probe calls")


def callbacks():
    shadow = (WASMGC.parent / "shadow-stack/nodes.wasm").read_bytes()
    nodes, wire, calls = product("nodes", shadow)
    assert shadow[155:163].hex() == "20022003fb050001" and shadow[167] == 0
    assert wire[303:322].hex() == "2002419b0110032003419d011003419f011004"
    assert [
        (s["Source"], s["End"], s["StartPC"], s["EndPC"])
        for s in nodes["Positions"]
        if s["Source"] in (155, 157, 159, 167)
    ] == [(155, 157, 303, 310), (157, 159, 310, 317), (159, 163, 317, 322), (167, 168, 326, 327)]
    assert wire[326] == 0
    probe = calls[2]
    assert [probe[k] for k in (155, 157, 159)] == [["copy"], ["copy"], ["set"]]
    assert not any(calls[1].values())  # burn has no imports
    normal = [c for part in probe.values() for c in part]
    trapped = [c for pc, part in probe.items() if pc < 167 for c in part]
    assert len(normal) == 27 and normal.count("phase") == 6
    assert len(trapped) == 8 and "phase" not in trapped
    with (DATA / "p19/events.jsonl").open() as stream:
        life, leak, nest = [
            e["raw"]
            for e in map(json.loads, stream)
            if e["mode"] == "L-C" and e["case"] == "nodes" and e["action"] in ("lifetime", "nest")
        ]
    assert life["source_sha256"] == nodes["InputSHA"] and life["output_sha256"] == nodes["OutputSHA"]
    assert life["root_summary"]["callbacks"] == 2 * len(normal) + 512 * len(trapped)
    counts = life["root_summary"]["counts"]
    assert (counts["Frames"], counts["Allocations"], counts["Errors"], counts["Peak"]) == (515, 1028, 512, 4)
    assert len(life["traps"]) == 512 and all((t["before"], t["after"]) == (2, 0) for t in life["traps"])
    assert all(t["hash"] == 1295462523 and "unreachable" in t["error"] for t in life["traps"])
    assert [(p["roots"], p["ring"]) for p in life["phases"]] == ([(1, True)] * 4 + [(0, False)] * 2) * 2
    assert [p["weak"] for p in life["phases"]] == ([[2, 2]] * 4 + [[2, 0], [0, 0]]) * 2
    assert leak["negative_error"] == "unreleased handle on normal return"
    assert nest["nested_callbacks"] == len(trapped)
    print("P19 L-C imports, normal/trap/total", len(normal), len(trapped), life["root_summary"]["callbacks"])
    dispatch(nodes)

    business = WASMGC.parent / "loader/next/artifacts/p14/original.wasm"
    original, _, ops = product("original", business.read_bytes())
    assert not {"copy", "set"}.intersection(i["Operation"] for i in original["Manifest"]["Imports"])
    sites = [sum(map(len, ops[i].values())) for i in range(4)]
    assert sites == [0, 8, 16, 3]  # work, used, reserve, start
    # Keep the empty spans: an intervening non-import instruction breaks adjacency.
    prefixes = []
    for func in (1, 2):
        spans = list(ops[func].items())
        prefix = [["global_read"], ["nonnull"], ["get"]]
        offsets = [
            spans[i][0] for i in range(len(spans) - 2) if [calls for _, calls in spans[i : i + 3]] == prefix
        ]
        prefixes.append(offsets)
    assert prefixes == [[173, 190], [219, 258, 295, 312]]
    print("original adjacent global_read/nonnull/get, offsets in used and reserve", prefixes)
    dense, _, churn = product("dense", (LAB / "fixtures/dense.wasm").read_bytes())
    assert [churn[0][pc] for pc in (153, 155, 157)] == [["copy"], ["copy"], ["set"]]
    loop = sum(len(v) for pc, v in churn[0].items() if pc < 243)
    assert loop == 25 and churn[0][243] == ["drop", "drop"]
    for series in (DATA / "p21", LAB / "records/replication/p21"):
        with (series / "eligibility.csv").open() as f:
            rows = [r for r in csv.DictReader(f) if r["mode"] == "L-C" and r["job"] in ("timed", "dense")]
        totals = Counter()
        for r in rows:
            assert r["eligible"] == "1" and r["observed"] == "wazevo"
            with gzip.open(series / r["proof"]) as f:
                val = json.load(f)["raw"]
            manifest = original if r["job"] == "timed" else dense
            assert (
                val["source_sha256"] == manifest["InputSHA"] and val["output_sha256"] == manifest["OutputSHA"]
            )
            count = val["root_summary"]["callbacks"]
            if r["job"] == "timed":
                assert count == sites[3] + sites[1] + int(r["pairs"]) * (sites[1] + sites[2])
            else:
                # Two final drops, peek (7), release (1), empty peek (2).
                assert int(r["tasks"]) == 4096 and count == loop * 4096 + 2 + 7 + 1 + 2
            totals[count] += 1
        assert totals == {11: 8, 24587: 6, 102412: 1}
        print(series.relative_to(LAB), "L-C callbacks -> point count", dict(totals))


def trial():
    """Check both emitted bodies, the pilot observations and the two input streams directly."""
    results = HERE / "records"
    for name, expected in json.loads((results / "build.json").read_bytes())["sources"].items():
        assert sha256((HERE / "fusion" / name).read_bytes()).hexdigest() == expected

    def read(file):
        with gzip.open(file) as f:
            return json.load(f)

    base = read(results / "L-C/products.json.gz")
    fused = read(results / "fused/products.json.gz")
    assert base.keys() == fused.keys()
    for name, (_, orig) in base.items():
        for raw, desc in (base[name], fused[name]):
            assert desc["InputSHA"] == orig["InputSHA"]
            assert sha256(bytes.fromhex(raw)).hexdigest() == desc["OutputSHA"]
            end = {}
            for p, a in zip(desc["Positions"], orig["Positions"], strict=True):
                k = p["Function"]
                assert (k, p["Source"], p["End"]) == (a["Function"], a["Source"], a["End"])
                if k in end:
                    assert end[k] == (p["Source"], p["StartPC"])
                assert 0 <= p["StartPC"] < p["EndPC"] <= len(raw) // 2
                end[k] = (p["End"], p["EndPC"])
    print("P22 paired source and output spans checked", len(base), "products per side")
    for label, data, sites, unit in (("L-C", base, [0, 8, 16, 3], 4), ("fused", fused, [0, 2, 4, 3], 1)):

        def by_function(case, idx):
            raw, desc = data[case]
            return [
                op
                for p in desc["Positions"]
                if p["Function"] == idx
                for op in imported_calls(
                    bytes.fromhex(raw)[p["StartPC"] : p["EndPC"]], desc["Manifest"]["Imports"]
                )
            ]

        assert [len(by_function("original", i)) for i in range(4)] == sites
        reset = by_function("witness", 0)
        assert reset == ["array", "drop", "copy", "copy", "new", "global_write", "drop"]
        expected = ["path_read"] if unit == 1 else ["global_read", "nonnull", "get", "read"]
        assert by_function("witness", 11) == expected
        pilot = results / "calibration" / label
        prior = read(pilot / "products.json.gz")
        assert all(data[k] == v for k, v in prior.items())
        rows = read(pilot / "schedule.json.gz")
        assert len(rows) == 20
        for p in (1, 4):
            gc = [r["raw"] for r in rows if r["P"] == p and r["args"][1] == "gc"]
            assert len(gc) == 4 and all(g["requested_during"] and g["roots_after"] == 0 for g in gc)
            assert all(g["root_summary"]["callbacks"] == len(reset) + unit * ((1 << 20) + 128) for g in gc)
            inside = sum(0 < g["window"]["Done"] < g["call_ns"] for g in gc)
            assert inside == (0 if p == 1 and unit == 1 else 4)
            print(label, "sites", sites, "pilot P", p, "GC completed during", inside, "of 4")

    # All calls, including faults. Ignore stack formatting below the first
    # line: reducing the import table renumbers functions in the product.
    for directory in (results / "calibration", results):
        for diagnostic in (False, True):
            sides = []
            for label in ("L-C", "fused"):
                rows = read(directory / label / "semantic.json.gz")
                calls = []
                for r in rows:
                    if r["diagnostic"] == diagnostic and r["action"] == "compare":
                        for event in r["raw"]["calls"]:
                            if "error" in event:
                                event["error"] = event["error"].splitlines()[0]
                            calls.append((r["case"], event))
                sides.append(calls)
            assert sides[0] == sides[1]
            errors = sum(bool(c["trap"]) for _, c in sides[0])
            assert (len(sides[0]), errors) == (9262, 524)
            print(directory.name, "diagnostic", diagnostic, "matched actions", len(sides[0]), "traps", errors)

    seen = set()
    for part in ("first", "second"):
        diag = read(results / part / "diagnostics.json.gz")
        with gzip.open(results / part / "processes.jsonl.gz") as f:
            timed = [v for _, v in map(json.loads, f)]
        assert (len(diag), len(timed)) == (12, 540)
        for group, diagnostic in ((diag, True), (timed, False)):
            for r in group:
                g = r["raw"]
                assert r["diagnostic"] is diagnostic and g["entry_wall"] not in seen
                assert g["source_sha256"] == base["original"][1]["InputSHA"]
                seen.add(g["entry_wall"])
    print("P22 distinct process entry timestamps", len(seen))


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("Usage: verify.py [upstream-output-directory]")
    evidence = Path(sys.argv[1]) if len(sys.argv) == 2 else HERE / "evidence"
    upstream(evidence)
    for filename, locations in [
        ("j-wb.log", ("ssacode.go:630",)),
        ("l-wb.log", ("roots.go:73", "roots.go:165", "roots.go:170", "roots.go:189")),
    ]:
        records = (evidence / filename).read_text().splitlines()
        for loc in locations:
            assert any("/" + loc + ":" in s and s.endswith("write barrier") for s in records)
        print(filename, "compiler write barrier sites confirmed", *locations)
    callbacks()
    trial()
