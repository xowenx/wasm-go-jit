"""Check the published observations offline with the Python standard library."""
from pathlib import Path
import subprocess
import sys

base = Path(__file__).resolve().parents[1] / "experiments"


def require(value, why):
    if not value:
        raise SystemExit("FAIL " + why)


if not __debug__:
    raise SystemExit("Please run without -O. Some legacy reports use assertions.")

for lab, script, args, ref in [
    ("compiler", "report.py", ["artifacts"], "artifacts/summary.txt"),
    ("compare", "report.py", [], "results/summary.txt"),
    ("ssa", "report.py", ["artifacts"], "artifacts/summary.txt"),
    ("syscall", "summary.py", [], "results/summary.txt"),
]:
    cwd = base / lab
    out = subprocess.check_output([sys.executable, script, *args], cwd=cwd, text=True)
    require(out.strip() == (cwd / ref).read_text().strip(), lab + " saved summary")
    print("PASS", lab, "saved report")

shadow = base / "shadow-stack"
for name in ["go.txt", "checkmark.txt"]:
    records = (shadow / "results" / name).read_text().splitlines()
    for i in range(1, 6):
        prefix = f"round={i} "
        require(prefix + "trap=clean" in records, "trap cleanup")
        require(prefix + "sum=42 hash=1588070907" in records, "deterministic loop")
        for root, status in [("A", "true"), ("B", "true"), ("none", "false"), ("int-only", "false")]:
            expected = prefix + f"root={root} live=[{status} {status}] "
            require(sum(row.startswith(expected) for row in records) == 1, name + " " + root)
for name in ["race.txt", "stress.txt"]:
    text = (shadow / "results" / name).read_text()
    require("5000 calls" in text and "--- PASS: TestConcurrentMarking" in text, name)
require((shadow / "nodes.wasm").read_bytes() == (base / "ssa/nodes.wasm").read_bytes(),
        "different nodes.wasm between experiments")
print("PASS shadow-stack, GC and shared fixture")
