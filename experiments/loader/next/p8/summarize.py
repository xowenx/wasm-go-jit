"""Verify windows against trace events once per Go state transition on Go 1.27.5 amd64."""

import csv
import os
import re
from collections import Counter, defaultdict
from pathlib import Path

logs = Path(os.environ["NEXT"]) / "logs"
out = Path(__file__).resolve().parents[1] / "artifacts/p8"
out.mkdir(parents=True, exist_ok=True)
assert "new([257]uint64) escapes to heap" in (logs / "p8-escape.log").read_text()
asm = (logs / "p8-compiler.asm").read_text()
static = (logs / "p8-static.asm").read_text()
loops = {}
names = ("Hold", "Drop", "Early")
with (out / "loops.txt").open("w") as fp:
    for name in names:
        func = asm.split("dyn/live." + name + " STEXT")[1].split("\ndyn/live.")[0]
        ops = [
            (int(pc), op.strip())
            for pc, op in re.findall(r"^\s+0x\w+ (\d+) \([^\n]*?\)\t(.*)", func, re.MULTILINE)
            if not op.startswith(("TEXT", "PCDATA", "FUNCDATA"))
        ]
        (i,) = [i for i, (_, op) in enumerate(ops) if op.startswith("JHI")]
        low = int(ops[i][1].split()[1])
        high = ops[i + 1][0]
        loops[name] = [pc for pc, _ in ops if low <= pc < high]
        assert [op.split()[0] for pc, op in ops if pc in loops[name]] == [
            "MOVQ",
            "IMULQ",
            "MOVQ",
            "ADDQ",
            "DECQ",
            "TESTQ",
            "JHI",
        ]
        st = static.split("TEXT probe.local/lab/live." + name + "(SB)")[1].split("\nTEXT ")[0]
        ins = re.findall(r"\s+(0x\w+)\s+\w+\s+([A-Z]+) (.*)", st)
        start = int(ins[0][0], 16)
        stloop = [
            (int(pc, 16) - start, op) for pc, op, _ in ins if low <= int(pc, 16) - start < high
        ]
        assert stloop == list(
            zip(loops[name], "MOVQ IMULQ MOVQ ADDQ DECQ TESTQ JA".split(), strict=True)
        )
        if name == "Hold":
            assert ops[i + 1][1] == "MOVQ\tAX, dyn/live.p+24(SP)"
            assert not any("AX" in op for pc, op in ops if 39 < pc < high)
        print(f"{name} dynamic and static loop offsets [{low},{high})", file=fp)
        for pc, op in ops:
            if pc <= high:
                print(f"{pc:3} {op}", file=fp)
        if name != names[-1]:
            print(file=fp)

rows = []
for mode, reps in [("default", 5), ("off", 2), ("checkmark", 2), ("clobber", 2)]:
    log = (logs / f"p8-{mode}.log").read_text().splitlines()
    assert log[-1] == "PASS values identity release" and log[0].split()[:2] == [
        "go1.27.5",
        "GOMAXPROCS=1",
    ]
    assert (
        log[0].removeprefix("go1.27.5 GOMAXPROCS=1").strip()
        == dict(
            default="",
            off="asyncpreemptoff=1",
            checkmark="gccheckmark=1,clobberfree=1",
            clobber="clobberfree=1",
        )[mode]
    )
    marks = defaultdict(dict)
    preempt = []
    gc = []
    for block in re.split(r"(?m)(?=^M=)", (logs / f"p8-{mode}.events").read_text()):
        head = block.partition("\n")[0]
        if "Time=" not in head:
            continue
        t = int(re.search(r"Time=(\d+)", head)[1])
        if m := re.search(r'Category="(\w+)" Message="(\w+)"', head):
            assert m[1] not in marks[m[2]]
            marks[m[2]][m[1]] = t
        if 'Name="GC concurrent mark phase"' in head:
            gc.append((t, head.split()[3]))
        if (
            'GoID=1 Running->Runnable Reason="preempted"' in head
            and "runtime.asyncPreempt @" in block
        ):
            stack = set(
                re.findall(
                    r"\b(dyn/live|probe\.local/lab/live)\.(Hold|Drop|Early) @ (0x\w+)", block
                )
            )
            if stack:
                ((path, name, pc),) = stack
                preempt.append((t, path, name, int(pc, 16)))
    expected = {
        f"{k}_{name}_{n:02d}" for k in ("dynamic", "static") for name in names for n in range(reps)
    }
    assert set(marks) == expected and len(log) == len(expected) + 2
    answers = {}
    for line in log[1:-1]:
        _, id, *rest = line.split()
        expected.remove(id)
        kind, name, num = id.split("_")
        args = dict(x.split("=", 1) for x in rest)
        key = int(num)
        assert answers.setdefault(key, args["answer"]) == args["answer"]
        assert (args["identity"] == "true") == (name == "Hold") and 1 <= int(args["release"]) <= 8
        a, b, c, d = [marks[id][k] for k in ("enter", "request", "postGC", "returned")]
        assert a < d and a < b < c
        stages = [(t, s) for t, s in gc if b < t < c]
        assert (
            stages[0][1] == "RangeBegin"
            and stages[-1][1] == "RangeEnd"
            and all(s == "RangeActive" for _, s in stages[1:-1])
        ), (id, stages)
        hits = [Counter(), Counter(), Counter()]
        in_mark = 0
        for t, p, n, pc in preempt:
            if not a < t < d:
                continue
            assert (kind == "dynamic") == (p == "dyn/live") and n == name
            # This Go/amd64 FP trace reports returnPC-1. Verify instruction boundaries.
            raw = pc - int(args["entry"], 16)
            if raw + 1 in loops[name]:
                in_mark += int(stages[0][0] < t < stages[-1][0])
                hits[0 if t < b else 1 if t < c else 2][raw] += 1
        counts = [h.total() for h in hits]
        window = int(
            args["pre"] == args["post"] == "true" and c < d and counts[0] > 0 and counts[2] > 0
        )
        if window and name == "Hold":
            assert args["live"] == "true"
        rows.append(
            dict(
                mode=mode,
                id=id,
                window=window,
                **{k: v for k, v in args.items() if k != "entry"},
                request_ns=b - a,
                mark_begin_ns=stages[0][0] - a,
                mark_end_ns=stages[-1][0] - a,
                post_gc_ns=c - a,
                returned_ns=d - a,
                before=counts[0],
                during=counts[1],
                in_mark=in_mark,
                after=counts[2],
                raw_to_resume_offset_count=" ".join(
                    f"{k}>{k + 1}:{v}" for k, v in sorted(sum(hits, Counter()).items())
                ),
            )
        )
    assert not expected

with (out / "windows.csv").open("w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
for mode in ("default", "off", "checkmark", "clobber"):
    for kind in ("dynamic", "static"):
        for name in names:
            trials = [
                r for r in rows if r["mode"] == mode and r["id"].startswith(kind + "_" + name + "_")
            ]
            windows = [r for r in trials if r["window"]]
            print(
                mode,
                kind,
                name,
                "windows",
                len(windows),
                "/",
                len(trials),
                "live_in_windows",
                sum(r["live"] == "true" for r in windows),
                "preempt_before,during,after",
                *[sum(r[k] for r in trials) for k in ("before", "during", "after")],
                "in_mark",
                sum(r["in_mark"] for r in trials),
                "max_release_rounds",
                max(int(r["release"]) for r in trials),
            )
