"""Evidence for actual dispatch. Configuration alone is never a pass."""

import gzip
import json
import re
from collections import Counter


def signatures(p17):
    with gzip.open(p17 / "ir.jsonl.gz") as stream:
        for line in stream:
            item = json.loads(line)
            if item["ir"] is not None:
                yield item["file"].removesuffix(".wasm"), item["ir"]


def calls_by_index(ir, counts, starts):
    indexes = {x["Name"]: x["Index"] for x in ir["Exports"] or [] if x["Kind"] == 0}
    out = Counter()
    for name, count in counts.items():
        if count:
            out[str(indexes[name])] += count
    if ir["Start"] is not None:
        out[str(ir["Start"])] += starts
    return out


def jit_summary(g):
    e = g["execution"]
    assert e["available"]
    st = e["stats"]
    data = e.get("dispatch") or {}
    totals = Counter()
    for row in data.values():
        totals.update(row)
    return st, data, totals


def mode_of(r, expected=None):
    g = r["raw"]
    mode = r["mode"]
    if g["status"] != "PASS":
        return "not-executed"
    if mode.startswith("J-"):
        st, data, totals = jit_summary(g)
        if (
            st["Refused"]
            or st["InstrExits"]
            or totals["Instr"]
            or totals["DroppedBefore"]
            or st["Dropped"]
        ):
            return "mixed-or-rejected"
        if mode == "J-C" and st["Interpreted"] != 0:
            return "mixed-or-rejected"
        if mode == "J-I" and st["Compiled"] != 0:
            return "mixed-or-rejected"
        if not r["diagnostic"]:
            return "counters-only"
        if not data or not totals["Dispatch"] or not expected:
            return "unverified"
        field = "Native" if mode == "J-C" else "Interpreter"
        for k, n in expected.items():
            if data.get(k, {}).get(field) != n:
                return "unverified"
        if totals["Other"]:
            return "unclassified-exit"
        if totals[field] != totals["Dispatch"] or totals["OSR"]:
            return "mixed-or-rejected"
        return field.lower()
    functions = set(g.get("function_types", {}).values())
    stack = g.get("stack_evidence", "")
    if mode in ("I", "L-I"):
        if functions == {"*interpreter.callEngine"} or "/engine/interpreter." in stack:
            return "interpreter"
    elif mode == "W-C":
        if r["diagnostic"] and "/engine/wazevo." in stack and g.get("listener"):
            return "wazevo"
        if functions == {"*wazevo.callEngine"}:
            return "call-engine"
    elif mode == "L-C":
        if "/engine/wazevo." in stack:
            return "wazevo"
        if functions == {"*wazevo.callEngine"}:
            return "call-engine"
    elif mode == "L-Q":
        if re.search(r"/jit/qbe/jit[0-9]+\.f[0-9]+", stack) and "CallABI0" in stack:
            return "qbe"
        if functions == {"*wasm.function"}:
            return "api-only"
    return "unverified"


EXPECTED = {
    "I": "interpreter",
    "L-I": "interpreter",
    "L-C": "wazevo",
    "W-C": "wazevo",
    "L-Q": "qbe",
    "J-C": "native",
    "J-I": "interpreter",
}
