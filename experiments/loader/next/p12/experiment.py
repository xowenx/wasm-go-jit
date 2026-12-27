"""Four treatments. No verifier, printing, or ReadMemStats inside timed samples."""

import csv
import itertools
import os
import re
import subprocess as sp
from collections import Counter
from pathlib import Path

n = Path(os.environ["NEXT"])
host = n / "work/twelve/host"
oracle = n / "work/ten/expected.bin"
cwd = oracle.parent / "rundir"
out = Path(__file__).resolve().parents[1] / "artifacts/p12"
out.mkdir(exist_ok=True, parents=True)
modes = ("00", "01", "10", "11")


def run(key, action, inline=None):
    env = dict(GOMAXPROCS="4", PATH="/nonexistent", GOGC="100", DIRECT=key[0], REUSE=key[1])
    p = sp.run(
        [host, action] + ([inline] if inline else []),
        env=env,
        cwd=cwd,
        stdout=sp.PIPE,
        stderr=sp.STDOUT,
        input=oracle.read_bytes() if action == "verify12" else b"",
        timeout=60,
    )
    raw = p.stdout.decode()
    if p.returncode or "PASS" not in raw:
        raise RuntimeError((key, action, raw[-1600:]))
    assert not list(cwd.iterdir())
    return raw


for key in modes:
    log = run(key, "verify12")
    assert sorted(Counter(re.findall(r"reject \d Wasm IR: (.*)", log)).values()) == [4] * 6
    assert "activated=256" in log and "rejected=24" in log
    assert ("archives=256 images=0" if key[0] == "0" else "archives=0 images=256") in log
    (out / f"verify-{key}.log").write_text(log)
    print(key, *log.splitlines()[-2:], flush=True)
    for inline in ("normal", "noinline"):
        trace = run(key, "p7check", inline)
        assert (
            "old_inflight_B=42 new_C=43" in trace
            and "compiled=3 cache_hits=1 result=42 PASS" in trace
        )
        assert "allocs_per_eval=0" in trace and trace.count("allocs_per_eval=1") == 2
        (out / f"abc-{key}-{inline}.log").write_text(trace)

with (
    (out / "processes.csv").open("w", newline="") as groups,
    (out / "samples.csv").open("w", newline="") as samples,
):
    g, t = csv.writer(groups, lineterminator="\n"), csv.writer(samples, lineterminator="\n")
    prefix = "run pair position mode ".split()
    g.writerow(prefix + "reused activated bytes allocs gc_count pause_ns heap_end".split())
    t.writerow(
        prefix
        + "idx compile_ns emit_ns parse_ns finalize_ns instantiate_ns compile_bytes compile_allocs loader_bytes loader_allocs".split()
    )
    # All 24 permutations for timing. For allocation accounting, rotate 8
    # new sets of processes, avoiding ReadMemStats in the timing population.
    for label, orders in [
        ("bench12", itertools.permutations(modes)),
        ("allocation12", [modes[i:] + modes[:i] for i in range(4)] * 2),
    ]:
        for i, order in enumerate(orders):
            for j, key in enumerate(order):
                text = run(key, label)
                stats = dict(x.split("=") for x in text.splitlines()[-1].split()[1:])
                assert (
                    stats["mode"] == label
                    and stats["activated"] == "32"
                    and int(stats["reused"]) == 32 * int(key[1])
                )
                assert (
                    stats["direct"] == str(bool(int(key[0]))).lower()
                    and stats["reuse"] == str(bool(int(key[1]))).lower()
                )
                g.writerow(
                    [label, i, j, key]
                    + [
                        stats[k]
                        for k in "reused activated bytes allocs gc_count pause_ns heap_end".split()
                    ]
                )
                records = [
                    list(map(int, x.split()[1:])) for x in text.splitlines() if x.startswith("row ")
                ]
                assert len(records) == 32
                for idx, row in enumerate(records):
                    assert idx == row[0] and len(row) == 10
                    assert 0 < row[2] < row[1] and min(row[3:6]) > 0
                    assert all(v == 0 for v in row[6:]) if label == "bench12" else min(row[6:]) > 0
                    t.writerow([label, i, j, key] + row)
            groups.flush()
            samples.flush()
            if i % 6 == 5:
                print(label, "groups", i + 1, flush=True)
