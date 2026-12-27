"""Independently verify the saved P16 host logs and reproduce both CSVs."""

import csv
import gzip
import io
import json
from pathlib import Path
import re
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rows(path):
    raw = path.read_bytes()
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    return [json.loads(line) for line in raw.splitlines()]


def process_trace(path):
    starts = 0
    for line in path.read_text().splitlines():
        event = re.match(r"^\s*\d+\s+(execveat|execve|clone3?|vfork|fork)\(", line)
        if event:
            if event[1] == "execve":
                starts += 1
            elif event[1] not in ("clone", "clone3") or "CLONE_THREAD" not in line:
                raise ValueError(f"unexpected process event: {line}")
    require(starts == 1, f"expected only the initial execve, found {starts}")
    return starts


def cycle(h):
    for _ in range(3 * 4096):
        h = (h * 1664525 + 1013904223) & 0xffffffff
    return h if h < 2**31 else h - 2**32


def probes(data, row):
    require([c["case"] for c in data[:514]] == list(range(514)), "missing sequence index")
    require(sorted(c["case"] for c in data) == list(range(520)), "missing isolation calls")
    trap_ops = "new put new put link"
    normal_ops = trap_ops + " put next put put value next value put"
    h = 123
    for i, c in enumerate(data[:514]):
        require(c["instance"] == "left" and c["allocations"] == c["peak"] == 2 and
                c["roots_after"] == 0, f"frame at {i}")
        if 1 <= i <= 512:
            require(c["args"] == [5, 1] and not c["result"] and not c["phases"] and
                    c["error"].split("\n")[0] == "wasm error: unreachable" and
                    c["ops"] == trap_ops and c["roots_at_return"] == 2, f"trap at {i}")
        else:
            h = cycle(h)
            require(c["args"] == [4096, 0] and c["result"] == [42] and not c["error"] and
                    c["ops"] == normal_ops and c["phases"] == [1, 2, 3, 4, 5, 6] and
                    c["phase_after_ops"] == [6, 6, 9, 9, 13, 13] and
                    c["phase_roots"] == [1, 1, 1, 1, 0, 0] and c["weak_live"][:4] == [2]*4 and
                    c["roots_at_return"] == 0, f"normal path at {i}")
        require(c["hash"] == c["want_hash"] == h, f"hash at {i}")
    row.update(calls=514, traps=512, peak=2, before_cleanup=2, after_cleanup=0)


def analyze(out, trial, meta, diffs):
    mode, task = trial["mode"], trial["task"]
    variant = "qbe" if mode == "L-Q" else "official"
    build = gzip.decompress((out / "build" / f"{variant}-binary.log.gz").read_bytes()).decode()
    versions = [f"{dep}@{ver}" for dep, ver in re.findall(r"dep\t(\S+)\t(\S+)", build)
                if dep in ("github.com/tetratelabs/wazero", "modernc.org/jit/wasm", "modernc.org/jit/qbe", "modernc.org/qbe")]
    row = dict(mode=mode, versions=" ".join(versions), task=task, input=trial["file"], **meta, pages=trial["pages"] or "default",
               status="PASS", dispatcher="", calls="", traps="", peak="", before_cleanup="",
               after_cleanup="", execve="", log=trial["stdout"], trace=trial["trace"] or "", detail="")

    def diff(kind, instance, index, where, expected, observed, error):
        diffs.append(dict(mode=mode, task=task, input=trial["file"], kind=kind, instance=instance,
                          case=index, location=where, expected=expected, observed=observed,
                          raw_error=error, log=row["log"]))

    try:
        require(len(versions) == (3 if variant == "qbe" else 1), "missing actual linked versions")
        if trial["trace"]:
            row["execve"] = process_trace(out / trial["trace"])
        events = rows(out / trial["stdout"])

        def records(event):
            return [x for x in events if x["event"] == event]

        source = events[0]
        require(source["mode"] == mode and source["task"] == task and
                source["sha256"] == meta["sha256"] and source["bytes"] == meta["bytes"] and
                source["limit_pages"] == trial["pages"], "input or configuration mismatch")
        row["dispatcher"] = ",".join(sorted({v["type"] for v in records("dispatcher")}))
        failed = records("failure")
        if task in ("wrong-low", "wrong-hash") or (task == "strict" and trial["status"] != 0):
            require(trial["status"] == 1 and len(failed) == 1, "negative control did not fail at comparison")
            err = failed[0]["error"]
            if task == "wrong-hash":
                c = records("probe")[0]
                require(c["case"] == 0 and c["hash"] == cycle(123) and c["hash"] ^ c["want_hash"] == 1
                        and c["roots_after"] == 0 and err.startswith("got hash "), "wrong hash control")
                diff(task, "left", 0, "host hash after return", c["want_hash"], c["hash"], err)
            else:
                c = records("exchange")[0]
                require(c["instance"] == "inner" and c["case"] == 0 and c["root_cleared"], "inner failure")
                require(c["decoded"][0] == c["want"][0], "i64 mismatch")
                if task == "strict":
                    require(c["decoded"] == c["want"] and c["result"] != c["want"] and
                            c["result"][1] >> 32 == c["args"][1] >> 32 and err.startswith("roundtrip got "),
                            "different full-slot failure")
                else:
                    require(c["decoded"][1] ^ c["want"][1] == 1 and
                            err.startswith("typed exchange got "), "wrong low-bit control")
                diff(task, "inner", 0, "host result[1]", hex(c["want"][1]),
                     hex(c["result"][1] if task == "strict" else c["decoded"][1]), err)
            row["status"] = "RAW-SLOT-FAIL" if task == "strict" else "DETECTED"
            return row
        require(not failed, str(failed[0] if failed else ""))
        require(trial["status"] == 0 and events[-1]["event"] == "closed", "nonzero exit or missing closure")
        if task == "raw":
            err = records("rejection")[0]["error"]
            require("offset 0xb: malformed function type" in err, "unexpected raw error")
            row.update(status="REJECT", calls=0, detail=err)
            diff("decode", "", "", "0x0b", "0x60", "0x5e", err)
        elif task in ("business", "dispatch"):
            calls = records("business-call")
            require([v["case"] for v in calls] == list(range(1602)) and all(v["got"] == v["want"] for v in calls),
                    "stateful business results")
            require(sum(v["name"] == "reserve" and v["got"] == -1 for v in calls) == 147 and
                    sum(v["name"] != "work" and v["got"] == -2 for v in calls) == 258, "normal error counts")
            cells = records("cells")
            require(len(cells) == 5 and all(len(c["values"]) == 32 for c in cells) and
                    cells[1]["values"] == cells[4]["values"] and cells[2]["values"] == [0]*32 and
                    cells[3]["values"] == [7] + [0]*31, "recreated or retained cell values")
            if task == "dispatch":
                seen = {e["index"] for e in records("listener")}
                require({20, 21, 22, 23} <= seen and records("stack"), "missing Wazevo listener hits")
            row.update(calls=len(calls), traps="N/A")
        elif task == "memory":
            grow = records("grow")
            expected = [(1, 256), (-1, 256), (256, 256)] if trial["pages"] else [(1, 256), (256, 257), (257, 257)]
            require([(g["result"], g["pages"]) for g in grow] == expected * 2 and
                    len(records("memory-state")) == 2, "growth or retained state")
            row.update(calls=len(grow), detail=str(expected))
        elif task == "probe":
            probes(records("probe"), row)
            require(len(records("nested")) == len(records("isolation")) == len(records("stack")) == 1,
                    "missing callback or isolation evidence")
        elif task == "bindings":
            negatives = records("negative")
            native = records("link-control")
            require(len(negatives) == 7 and all(not n["callbacks"] and not n["old_callbacks"] for n in negatives),
                    "negative callback delta")
            require(len(native) == 6 and all(c["linked"] == (c["control"] == "swap") and
                    c["callbacks"] == 0 for c in native), "native linker results")
            require(len(records("probe")) == 10 and sum(not h["registered"] for h in records("host")) == 2,
                    "duplicate registration and original-instance checks")
            swap = records("swap-control")[0]
            require(swap["ops"][6] == "value" and swap["roots_after"] == 0, "no visible misbinding")
            diff("swap", "invalid", 0, "0x102 call heap.next", "next", swap["ops"][6], swap["error"])
            row.update(calls=10, detail="7 preflight, 5 link, 1 swap, 2 duplicate")
        elif task in ("roundtrip", "strict"):
            calls = records("exchange")
            require([e["instance"] for e in calls] == ["inner", "outer"] and all(
                e["decoded"] == e["want"] and e["callbacks"] == 1 and e["root_cleared"] for e in calls),
                "typed exchange or nesting failure")
            gc = records("callback")
            require(len(gc) == 2 and all(e["gc_after"] >= e["gc_before"] + 2 for e in gc), "GC coverage")
            if task == "strict":
                require(all(e["result"] == e["want"] for e in calls), "full-slot check")
            row.update(calls=2)
        elif task == "wrap":
            values = records("wrap")
            require(len(values) == 3 and all(v["decoded"] == v["input"] & 0xffffffff for v in values), "width")
            row.update(calls=3, detail="high words " + " ".join(hex(v["high"]) for v in values))
        else:
            raise ValueError(f"unknown task {task}")
    except (OSError, ValueError, IndexError, KeyError, TypeError) as err:
        row.update(status="FAIL", detail=str(err))
    return row


def csv_data(records):
    fp = io.StringIO()
    if records:
        writer = csv.DictWriter(fp, fieldnames=records[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
    return fp.getvalue()


def report(out, *, verify=False):
    diffs = []
    inputs = json.loads((out / "inputs.json").read_bytes())
    problems = json.loads((out / "problems.json").read_bytes())
    path = out / "trials.jsonl"
    trials = rows(path) if path.exists() else []
    results = [analyze(out, t, inputs[t["file"]], diffs) for t in trials]
    if len(set(t["name"] for t in trials)) != 28 or len(trials) != 28:
        problems.append("incomplete experiment matrix")
    for name, records in (("results.csv", results), ("differences.csv", diffs)):
        text = csv_data(records)
        if verify:
            require((out / name).read_bytes() == text.encode(), f"recomputed {name} differs")
        else:
            (out / name).write_text(text)
    for r in results:
        print(r["status"], r["mode"], r["task"], r["input"], r["pages"], r["detail"])
    for problem in problems:
        print("INCOMPLETE", problem, file=sys.stderr)
    return int(bool(problems) or any(r["status"] == "FAIL" for r in results))


if __name__ == "__main__":
    sys.exit(report(Path(sys.argv[1]), verify=True))
