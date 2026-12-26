"""Verify saved logs and summarize separate compilation, linking and loading times."""
import hashlib
from pathlib import Path
import re
import statistics
import sys

root = Path(sys.argv[1] if len(sys.argv) > 1 else "artifacts")
base = Path(__file__).resolve().parent

def log(name):
    return (root / name).read_text()

def check(ok, message):
    if not ok:
        raise SystemExit("FAILED " + message)

def inspect_run(name, count, embedded=False):
    text = log(name)
    groups = text.split("ready pid=")[1:]
    check(len(groups) == count, name + " run count")
    rows = []
    for group in groups:
        pid = group.split()[0]
        check(f"done pid={pid} compiled=3 cache_hits=1 result=42 PASS" in group, name + " host PID")
        if embedded:
            check(f"inproc compiler_loaded pid={pid} " in group, name + " compiler plugin")
            check(group.count("WASM-IR Eval ") == 3, name + " IR pipeline")
        check("publish old_inflight_B=42 new_C=43 old_held=17 new_held=88" in group, name + " publication")
        check(group.index("paused=B") < group.index("load label=C") < group.index("publish old"), "bad publication order")
        for label, result, n, keep in [("A",42,0,"false"),("B",42,1,"true"),("C",43,1,"true")]:
            key = hashlib.sha256((base/"fixtures"/f"{label}.wasm").read_bytes()).hexdigest()[:12]
            check(f"load label={label} module={key} " in group, name + " module ID")
            check(f"check label={label} result={result} allocs_per_eval={n} retained={keep} "
                  "isolated=true null_trap=true wrap=true" in group, name + " results")
        times = re.findall(r"compile_us=(\d+) link_us=(\d+) open_lookup_us=(\d+) file_bytes=(\d+)", group)
        check(len(times) == 3, name + " timings")
        rows.extend(tuple(map(int, row[:3])) for row in times)
    if count > 1:
        print(f"{name} n={len(rows)}")
        for title, values in zip(["compile","link","open_lookup","sum"],[*zip(*rows),list(map(sum,rows))]):
            print(f"  {title:12s} median={statistics.median(values)/1000:.3f} ms   "
                  f"range={min(values)/1000:.3f}..{max(values)/1000:.3f} ms")
        print(f"  link fraction={sum(x[1] for x in rows)/sum(map(sum,rows)):.1%}")
    if embedded:
        opens = list(map(int,re.findall(r"compiler_loaded pid=\d+ open_us=(\d+)",text)))
        print(f"  one-time compiler plugin open median={statistics.median(opens)/1000:.3f} ms")

check("cmd/compile/internal/ssa.Compile not defined" in log("linkname.log"), "missing-symbol control")
check("host\n(no matches)\ncompiler" in log("symbols.log"), "symbol table control")
inspect_run("run.log",1)
inspect_run("noinline-run.log",1)
inspect_run("timing.log",7)
inspect_run("inproc.log",7,True)
for prefix in ("", "noinline/"):
    for label in "ABC":
        t = log(prefix+label+".log")
        check(t.count("WASM-IR ") == 3, "Wasm bodies")
        local = label == "A"
        esc = "does not escape" if local else "escapes to heap"
        check(f"new(Cell) {esc}" in t, "escape decision " + label)
        check(("inlining call to Consume" in t) == (prefix==""), "inlining")
        asm = t.split(".Eval STEXT",1)[1].split(".Read STEXT",1)[0]
        check(("runtime.gcWriteBarrier" in asm) != local, "Eval write barrier")
        check(("runtime.mallocgc" in asm) != local, "Eval heap allocation")
        check(("ADDL\t$26," if label=="C" else "ADDL\t$25,") in asm, "Wasm constant")
        check(("Consume(SB)" in asm) == bool(prefix), "call site")
        check("FUNCDATA" in asm and "PCDATA" in asm, "function metadata")
        if prefix and local:
            check(re.search(r"LEAQ[^\n]*\(SP\)",asm), "stack address passed to Consume")
check(log("compare.log").count("byte-identical label=")==3,"three object files")
check("byte_identical=256" in log("sweep.log"), "state reset comparison")
if (root/"v8.log").exists():
    check(log("v8.log").count("V8 PASS")==3, "V8 reference")
print(log("sweep.log").strip().splitlines()[-1])
print("PASS")
