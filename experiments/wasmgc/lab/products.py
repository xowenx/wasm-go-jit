"""Emit once, independently validate, then feed identical products to all L hosts."""

import json
import shutil
import subprocess as sp

from control import GC, ROOT, append, read, run, sha, trace_check, write_rows
from parse import CORE, EDGES

CASES = [*CORE, "constant", "length", "renumber"]
EMITTED = CASES + EDGES
LOWER = GC[3:]


def emit(work, out):
    out.mkdir(parents=True)
    binary = work / "bin/products"
    binary.parent.mkdir(parents=True, exist_ok=True)
    sp.run(["go", "build", "-trimpath", "-o", binary, "./cmd/products"], cwd=ROOT, check=True)
    with (out / "emit.log").open("wb") as f:
        sp.run(
            [binary, work / "inputs", work / "products", *EMITTED],
            stdout=f,
            stderr=sp.STDOUT,
            check=True,
        )
    shutil.copytree(work / "products", out / "products")
    data = [out / "products" / (k + ".wasm") for k in EMITTED]
    with (out / "v8.jsonl").open("wb") as f:
        sp.run(["node", ROOT / "fixtures/validate.mjs", *data], stdout=f, check=True, timeout=20)


def facts(out):
    v8 = list(read(out / "v8.jsonl"))
    products = {}
    for k, row in zip(EMITTED, v8, strict=True):
        f = out / "products" / (k + ".wasm")
        info = json.loads(f.with_suffix(".json").read_bytes())
        assert row["file"] == f.name and row["ok"] and not row["error"], row
        assert sha(f.read_bytes()) == info["OutputSHA"]
        assert info["Manifest"]["Version"] == "wasmgc-lab/1"
        assert sha(json.dumps(info["Manifest"], separators=(",", ":")).encode()) == info["ManifestSHA"]
        if k not in CORE + EDGES:
            assert sha(f.with_suffix(".source").read_bytes()) == info["InputSHA"]
        assert all(
            0 <= i["StartPC"] < i["EndPC"] <= f.stat().st_size and i["Source"] < i["End"]
            for i in info["Positions"]
        )
        products[k] = info
    return products


def shared(rec, products, semantic=True):
    item = products[rec["case"]]
    g = rec["raw"]
    assert rec["input_sha256"] == item["InputSHA"]
    assert (g["output_sha256"], g["binding_sha256"], g["shared"]) == (
        item["OutputSHA"],
        item["ManifestSHA"],
        semantic,
    )
    assert g["bindings"] == len(item["Manifest"]["Imports"] or [])


def plan():
    for mode in LOWER:
        yield mode, "numeric", "numeric", []
    for name in EMITTED:
        args = []
        if name in ("original", "trap", "length", "constant", "renumber"):
            args = ["start"]
        if name in ("nodes", "explicit"):
            args = ["phase"]
        for mode in LOWER:
            yield mode, "contracts", name, args


def summarize(out):
    products = facts(out)
    results = []
    for r, expected in zip(read(out / "contracts.jsonl"), plan(), strict=True):
        mode, action, name, args = expected
        assert (r["mode"], r["action"], r["case"], r["args"]) == expected
        g = r["raw"]
        is_ok = g["status"] == "PASS"
        tests = g.get("rejections", [])
        if is_ok:
            shared(r, products)
            if action == "numeric":
                assert "bound" in g["bounds"].lower() and g["values"] == [-2147483647, 16, -2147483647]
            else:
                assert g["callbacks_before_start"] == 0 and g["cache_hit"]
                if "start" in args:
                    assert g["callbacks_after_start"] > 0
                if args:
                    assert g["callbacks"] > 0 and g["root_summary"]["counts"]["After"] == 0
                reasons = {item["case"] for item in tests}
                assert "version" in reasons
                if g["bindings"]:
                    assert {
                        "missing",
                        "namespace",
                        "name",
                        "parameters",
                        "results",
                        "operation",
                    } <= reasons
                if name in ("original", "trap", "nodes", "explicit"):
                    assert "same_signature" in reasons
                assert all(
                    x["callbacks"] == 0 and not x["hit"] and x["key"] != g["cache_key"] and x["error"]
                    for x in tests
                )
        if r.get("trace"):
            assert trace_check(out / r["trace"]) == r["process_check"]
        results.append(
            dict(
                mode=mode,
                action=action,
                name=name,
                status=g["status"],
                source=r["input_sha256"],
                output=g.get("output_sha256", ""),
                manifest=g.get("binding_sha256", ""),
                imports=g.get("bindings", ""),
                rejections=len(tests),
                start=g.get("callbacks_after_start", ""),
                calls=g.get("callbacks", ""),
                error=g.get("error", ""),
            )
        )
    return results


def measure(work, out):
    for mode, action, name, args in plan():
        tracing = name in (*CORE[:4], "numeric") and (name != "numeric" or action == "numeric")
        log = out / f"{mode}-{name}.trace" if tracing else None
        r = run(work, mode, action, name, *args, diagnostic=True, trace=log)
        if log:
            r.update(trace=log.name, process_check=trace_check(log))
        append(out / "contracts.jsonl", r)
    data = summarize(out)
    write_rows(out / "bindings.csv", data)
    print(
        "P18",
        len(data),
        "processes,",
        sum(d["rejections"] for d in data),
        "negative checks, failures",
        [(d["mode"], d["name"]) for d in data if d["status"] != "PASS"],
        flush=True,
    )
