"""Check runtime and community observations for a replay or the saved evidence."""

import re
import sys
from pathlib import Path

if not __debug__:
    raise SystemExit("Run without Python -O to enable assertions.")

d = Path(sys.argv[1]) if len(sys.argv) == 2 else Path(__file__).resolve().parent / "logs"


def read(name):
    return (d / name).read_text()


for baseline, reason in (("pk", "libdl"), ("eh", "symkind")):
    assert re.search(
        "build constraints exclude all Go files.*" + reason, read(f"p0-{baseline}-build.log")
    )
for mode in ("baseline", "nocgo"):
    assert read(f"p0-{mode}.log").splitlines().count("exit=0") == 3
assert read("p0-hg.log").count("--- PASS: TestApply/") == 17
assert "--- PASS: TestDeferReturn " in read("p0-hg.log")
assert "--- PASS: TestLoad " in read("p0-sonic.log")
assert "PASS" in read("p1.log") and read("p1.log").count("reject ") == 6
assert "PASS chain" in read("p2.log") and "PASS LoopRecover" in read("p2-edge.log")
for s in ["", "-checkmark", "-noshrink-noasync"]:
    rows = read("p3" + s + ".log")
    assert "PASS P3" in rows
    for symbol, expected in (("Drop", "false"), ("Hold", "true")):
        lines = [
            line for line in rows.splitlines() if line.startswith(f"stack dyn/roots.{symbol} ")
        ]
        assert len(lines) == 16 and all(
            f"parkedLive={expected} identityChecked={expected}" in line for line in lines
        )
    # A missed mark window is logged and retried by barrier() up to 32 times.
    for kind in ("static", "dynamic"):
        pattern = rf"^barrier {kind} round=(\d+) phase=mark enabled=1 identity=ok gcUntilNil=[1-8]$"
        rounds = [int(i) for i in re.findall(pattern, rows, re.MULTILINE)]
        assert len(rounds) == len(set(rounds)) == 8 and min(rounds) >= 1 and max(rounds) <= 32

p4 = read("p4-cross-650000000-default.log")
for kind in ["dynamic", "static"]:
    assert len(re.findall(r"inside " + kind + r" \d+ pre=true post=true", p4)) == 5, kind
long_loop = read("p4-summary.txt").split("p4-cross-650000000-default dynamic")
assert len(long_loop) == 2 and re.search(r"'dynamicAfterGC': [1-9]\d*", long_loop[1])
assert "runs complete" in read("p4-cross-180000000-off.log")
assert "nonthread 0" in read("p5-verify.log")
assert read("p5-verify.log").count("byte_identical=256 rejected=24 loaded=256") == 2
assert read("p6-summary.log").count("denied=1024 retained=128 published=127") == 4
assert "PASS 16 explicit errors, old entry callable" in read("p7-guard.log")
assert read("p7-check.log").count(" PASS") == 9
assert read("p7-v8.log").count("PASS") == 6
for m in ["normal", "noinline"]:
    for impl in ("mem", "plugin"):
        t = read(f"p7-{impl}-{m}.log")
        for label, result, allocs in (("A", 42, 0), ("B", 42, 1), ("C", 43, 1)):
            assert f"check label={label} result={result} allocs_per_eval={allocs}" in t
        assert "old_inflight_B=42 new_C=43 old_held=17 new_held=88" in t
        assert "compiled=3 cache_hits=1 result=42 PASS" in t
    t = read("p7-mem-" + m + ".log")
    assert t.count("openDeferSlot=0xffffffff") == 3 and "old_inflight_B=42 new_C=43" in t
for key in ["quick", "wgc", "wazero"]:
    for engine in ["interpreter", "compiler"]:
        s = read(f"p7-community-{key}-{engine}.log")
        passes = key == "quick" or (key == "wgc" and engine == "interpreter")
        if passes:
            assert s.count("PASS ") == 3 and s.count("pause_count=3") == 3
        else:
            assert s.count("reject=") == 3
            reason = (
                "invalid byte: 0x5f"
                if key == "wazero"
                else "not supported by the optimizing compiler"
            )
            assert s.count(reason) == 3
        if key == "quick" and engine == "compiler":
            assert (
                s.count(
                    "compiledDelta=3 interpretedDelta=0 instructionExitsDelta=0 refusedCumulative=map[]"
                )
                == 3
            )
assert read("p7-pairs/failures.json").strip() == "[]"
print("Validated P0–P7 records and independent controls.")
