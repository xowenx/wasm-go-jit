"""Recheck the published loader observations offline, without touching the source tree."""

import csv
import hashlib
import itertools
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
DATA = HERE / "artifacts"
REPRO = HERE / "repro"
COMPILER = HERE.parent / "compiler"


def check_inputs():
    for line in (REPRO / "compiler.sha256").read_text().splitlines():
        digest, name = line.split()
        assert hashlib.sha256((COMPILER / name).read_bytes()).hexdigest() == digest, name
    for label in "ABC":
        raw = (COMPILER / f"fixtures/{label}.wasm").read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        for log in (DATA / "p7").glob("p7-*.log"):
            if re.fullmatch(
                r"p7-((mem|plugin)-(noinline|normal)|v8|community-.*-(interpreter|compiler))",
                log.stem,
            ):
                assert digest in log.read_text(), (label, log)


def check_runtime():
    p1 = DATA / "p1"
    text = (p1 / "p1.log").read_text()
    assert text.count("matches=4106 ") == 4 and text.count("old A/B OK") == 6
    with (p1 / "p1-repeat.csv").open() as f:
        assert list(csv.reader(f))[1:] == [
            [str(i), "4106", "4106", "6", "6", "PASS"] for i in range(1, 21)
        ]
    relocations = (p1 / "p1-relocations.txt").read_text()
    assert relocations.count("t=R_PCREL go:string") == 2
    assert all(f"t=R_CALL dyn/v{v}.adjust" in relocations for v in "ab")
    assert (p1 / "p1-mappings.log").read_text().count("PROT_READ|PROT_EXEC) = 0") == 2
    p2 = DATA / "p2"
    assert "static=0x98 dynamic=0x0" in (p2 / "p2-edge-before.log").read_text()
    assert "static=0x98 dynamic=0x98" in (p2 / "p2-edge.log").read_text()
    assert (p2 / "sizeprobe.log").read_text().count("stackBytes=2048->1048576") == 6
    frames = (p2 / "p2.log").read_text()
    assert frames.count("recursion=513 result=65290 recovered=<nil> defers=515") == 4
    assert frames.count("recursion=513 result=0 recovered=8321 defers=515") == 2
    for suffix in ("", "-checkmark", "-noshrink-noasync"):
        roots = (DATA / f"p3/p3{suffix}.log").read_text()
        assert roots.count("pcOffset=48 localIndex=2 bits=1 map=01") == 16
        assert roots.count("targetMatches=true") == 2
    print("PASS P1–P3: entry checks, stack growth, defer recovery and live roots")


def check_scheduling():
    folder = DATA / "p4"
    summary = (folder / "p4-summary.txt").read_text().splitlines()
    loop = (folder / "p4-loop.asm").read_text()
    assert "size=38 " in loop and "CALL" not in loop
    groups = sorted(folder.glob("*.log"))
    assert len(groups) == 7
    for log in groups:
        lines = log.read_text().splitlines()
        assert lines[-1] == "runs complete"
        count = int(re.search(r"rounds (\d+)", lines[1])[1])
        rows = [line.split() for line in lines if line.startswith("result ")]
        values = {}
        for kind in ("dynamic", "static"):
            observations = [r for r in rows if r[1] == kind]
            assert len(observations) == count and all(r[10] == "1" for r in observations)
            values[kind] = {r[2]: r[13] for r in observations}
            stats = [log.stem, kind, str(count)]
            for column, scale in enumerate((1e6, 1e6, 1e6, 1e3, 1), start=5):
                sample = sorted(int(r[column]) / scale for r in observations)
                stats.append(f"{median(sample):.3f}/{sample[math.ceil(0.95 * count) - 1]:.3f}")
            stats.append(str(sum(r[12] == "true" for r in observations)))
            assert " ".join(stats) in summary, (log, kind)
        assert values["dynamic"] == values["static"]
    print("PASS P4: static and dynamic results, timing distributions and GC counts")


def check_archives():
    folder = DATA / "p5"
    refs = [line.split() for line in (folder / "p5-oracle.log").read_text().splitlines()]
    assert len(refs) == len({r[3] for r in refs}) == 256
    for run in ("sweep", "traced"):
        text = (folder / f"p5-{run}.log").read_text()
        rows = re.findall(
            r"archive idx=(\d+) k=(\d+) layout=(\d+) sha=([a-f0-9]{64}) bytes=(\d+)", text
        )
        assert len(rows) == len(refs)
        errors = Counter(re.findall(r"err=Wasm IR: (.*)", text))
        assert sorted(errors.values()) == [4] * 6
        for index, (row, ref) in enumerate(zip(rows, refs)):
            _, value, layout, pkg, size, digest, _ = ref
            assert (int(value), int(layout)) == divmod(index, 2)
            raw = bytearray((COMPILER / f"fixtures/{'AB'[int(layout)]}.wasm").read_bytes())
            raw[raw.index(b"\x41\x19\x6a") + 1] = int(value)
            assert pkg == "example.org/wasmjitlab/s" + hashlib.sha256(raw).hexdigest()
            assert row == (str(index + 1), value, layout, digest, size), (run, index)
    print("PASS P5: 256 reference digests, two sweeps, 24 explicit errors per sweep")


def check_lifetime():
    folder = DATA / "p6"
    summary = (folder / "p6-summary.log").read_text()
    totals = Counter()
    for run in ("main", "repeat", "single", "checkmark"):
        text = (folder / f"p6-{run}.log").read_text()
        offset = int(re.search(r"saved_func_offset_in_old_rw=(\d+)", text)[1])
        assert 0 <= offset < 4096
        slots = []
        for line in text.splitlines():
            if line.startswith("resident "):
                row = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", line)}
                assert row["rx"] == row["rw"] == 4096 * row["slots"]
                assert row["pcln_in_rw"] + row["type_in_rw"] <= row["rw"]
                slots.append(row["slots"])
        assert slots == [0, 1, 2, 8, 32, 64, 96, 128, 128], run
        end = text.splitlines()[-1]
        assert end.startswith("PASS old_result=42 new_result=43 escaped_77=102 ") and end in summary
        totals.update({k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", end)})
    for field in ("calls", "concurrent_gc", "allstacks", "denied"):
        assert f"'{field}': {totals[field]}" in summary.splitlines()[-1]
    print(f"PASS P6: {totals['calls']:,} calls, {totals['denied']:,} rejections, mappings retained")


def check_pairs(run, tmp):
    """Replay the same summarizer against the concatenated per-process output."""
    source = DATA / "p7" / run
    pairs = tmp / "p7-pairs"
    pairs.mkdir()
    for name in ("plan.json", "failures.json"):
        shutil.copyfile(source / name, pairs / name)
    plan = json.loads((pairs / "plan.json").read_text())
    orders = ["".join(order) for order in itertools.permutations("ABC")]
    hosts = (source / "hosts.log").read_text().splitlines(keepends=True)
    assert len(hosts) == 120 * 11
    index = 0
    for i, (number, order, engines) in enumerate(plan["schedule"]):
        assert number == i and order == orders[i % 6]
        assert engines == (["plugin", "mem"] if (i + i // 6) % 2 else ["mem", "plugin"])
        for engine in engines:
            block = hosts[index : index + 11]
            assert block[0].startswith(f"PROBE {engine} {order} {i} ")
            (pairs / f"{i:02d}-{engine}.log").write_text("".join(block))
            index += 11
    assert index == len(hosts)
    summary = subprocess.check_output(
        [sys.executable, REPRO / "comparison/summarize.py", pairs],
        text=True,
    )
    assert summary == (source / "summary.txt").read_text(), run
    samples = tmp / "p7-samples.csv"
    assert samples.read_text() == (source / "samples.csv").read_text(), run
    with samples.open() as f:
        rows = list(csv.DictReader(f))
    warm = [r for r in rows if r["type"] == "warm" and r["engine"] == "mem"]
    medians = [
        median(int(r["ready_ns"]) for r in warm if r["input"] == label) / 1e6 for label in "ABC"
    ]
    print(
        f"PASS P7 {run}: 60 pairs, 360 loads, warm A/B/C ready ms", *(f"{v:.2f}" for v in medians)
    )


def main():
    if not __debug__:
        raise SystemExit("Run without Python -O to enable assertions.")
    check_inputs()
    check_runtime()
    check_scheduling()
    check_archives()
    check_lifetime()
    for run in ("primary", "repeat", "guard", "validation"):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            check_pairs(run, tmp)
            if run == "primary":
                # A live replay puts all logs in one folder.
                for log in DATA.glob("p?/*"):
                    if log.is_file():
                        shutil.copyfile(log, tmp / log.name)
                subprocess.run([sys.executable, REPRO / "verify.py", tmp], check=True)


if __name__ == "__main__":
    main()
