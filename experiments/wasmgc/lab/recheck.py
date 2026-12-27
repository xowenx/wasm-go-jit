"""Read-only checks of archived and replayed evidence, including wrong-answer controls."""

import argparse
import gzip
import json
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import bench
import compare
import lifetime
import products
import schedule
from control import ALL, ROOT, read, rows, sha


def equal(expected, path):
    saved = rows(path)
    actual = [{k: str(v) for k, v in item.items()} for item in expected]
    if actual != saved:
        for n, (a, b) in enumerate(zip(actual, saved)):
            if a != b:
                raise ValueError(f"{path}: row {n + 1} mismatch {[k for k in a if b.get(k) != a[k]]}")
        raise ValueError(f"{path}: lengths {len(actual)} vs {len(saved)}")


def decode_check(d, manifest):
    controls = json.loads((d / "inputs.json").read_bytes())
    entries = rows(d / "acceptance.csv")
    assert len(entries) == len(controls) + len(products.EMITTED)
    with gzip.open(d / "ir.jsonl.gz") as stream:
        for r, v8, line in zip(entries, read(d / "v8.jsonl"), stream, strict=True):
            raw = json.loads(line)
            name = r["name"]
            issue = raw["issue"] or {}
            assert raw["file"] == v8["file"] == name + ".wasm"
            assert raw["length"] == int(r["bytes"]) and raw["sha256"] == r["sha256"]
            assert r["actual"] == r["want"] == issue.get("Category", "ok")
            assert v8["ok"] == (r["actual"] in ("ok", "unsupported")) == bool(int(r["v8_valid"]))
            assert r["offset"] == str(issue.get("Offset", "")) and r["error"] == issue.get("Detail", "")
            if name in controls:
                c = controls[name]
                assert sha(bytes.fromhex(c["hex"])) == raw["sha256"] and c["class"] == r["actual"]
            else:
                product = manifest[name]
                assert product["InputSHA"] == r["sha256"]
                ir = raw["ir"]
                instructions = [
                    (fn["Index"], op["Offset"], op["End"]) for fn in ir["Bodies"] for op in fn["Ops"]
                ]
                spans = product["Positions"]
                assert instructions == [(z["Function"], z["Source"], z["End"]) for z in spans]
    print("P17", Counter(r["actual"] for r in entries))


def rejects(f):
    try:
        f()
    except (ValueError, AssertionError):
        return
    raise AssertionError("negative control escaped validation")


def mutations(data, e):
    # Failure witnesses live only in memory. No archived sample is edited.
    r = next(
        v
        for v in read(data / "p19/events.jsonl")
        if v["action"] == "lifetime" and v["args"] == ["normal"]
    )
    bad = deepcopy(r)
    bad["raw"]["traps"][511]["after"] = 1
    rejects(lambda: lifetime.validate(bad))
    bad = deepcopy(r)
    bad["raw"]["phases"][0]["weak"][-1] = 0
    rejects(lambda: lifetime.validate(bad))
    late = deepcopy(r)
    late["raw"]["after_traps"][-1] = 1
    assert lifetime.validate(late)[0] == "unconfirmed"
    sample = compare.load_json(data / "p20/raw/original-L-C-diag.json.gz")
    model = compare.load_json(data / "p20/oracle/original.json.gz")
    sample["raw"]["calls"][37]["result"][0] ^= 1
    assert compare.first_difference(sample, model, {})["ordinal"] == 38
    r = compare.load_json(data / "p21/probes/J-C-timed-1024-128.json.gz")
    key = ("J-C", "timed", 1024, 128)
    assert e.validate(r, key, True) == "native"
    bad = deepcopy(r)
    bad["raw"]["checksum"] += 1
    rejects(lambda: e.validate(bad, key, True))
    del r["raw"]["execution"]["dispatch"]["0"]
    assert e.validate(r, key, True) == "unverified"
    r = compare.load_json(data / "p21/probes/J-C-timed-1024-128.json.gz")
    r["raw"]["execution"]["dispatch"]["0"]["Instr"] = 1
    assert e.validate(r, key, True) == "mixed-or-rejected"
    print("Evidence mutation checks passed")


def check(data, direct, smoke):
    products_by_name = products.facts(data / "p18")
    decode_check(data / "p17", products_by_name)
    bindings = products.summarize(data / "p18")
    equal(bindings, data / "p18/bindings.csv")
    roots = lifetime.summarize(data / "p19", products_by_name)
    equal(roots, data / "p19/roots.csv")
    d = data / "p20"
    with TemporaryDirectory(prefix="oracle-") as tmp:
        compare.replay(d, Path(tmp))
    report, diffs = compare.summarize(d, data / "p17", data / "p18")
    equal(report, d / "comparison.csv")
    assert diffs == json.loads((d / "differences.json").read_bytes())
    equal(compare.memory_summary(d), d / "address/comparison.csv")
    short = schedule.cutoff_summary(data / "short")
    equal(short, data / "short/results.csv")
    scheduling = schedule.summarize(data / "schedule", ALL)
    equal(scheduling, data / "schedule/summary.csv")
    for k, events in (("P18", bindings), ("P19", roots), ("P20", report), ("pre-cancel", short)):
        print(k, dict(Counter(v["status"] for v in events)), flush=True)
    print(
        "Scheduling", len(scheduling), "groups, failures", sum(int(v["failures"]) for v in scheduling)
    )
    e = bench.Evidence(data, direct, smoke)
    t = data / "p21"
    table, ok = bench.proof_table(t, e)
    equal(table, t / "eligibility.csv")
    bench.report(t, e, ok, False)
    mutations(data, e)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=ROOT / "records/final")
    p.add_argument("--direct", type=Path, default=ROOT.parent / "direct/records")
    p.add_argument("--smoke", type=Path, default=ROOT.parent / "smoke/records")
    opts = p.parse_args()
    check(opts.data, opts.direct, opts.smoke)
