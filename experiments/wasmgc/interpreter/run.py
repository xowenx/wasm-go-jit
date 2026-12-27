"""Build one host and run the P15 interpreter and root-lifetime probes."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
EXPERIMENTS = HERE.parents[1]
NEXT = EXPERIMENTS / "loader/next"
INPUT = NEXT / "artifacts/p14"
NODES = EXPERIMENTS / "shadow-stack/nodes.wasm"


def check_file(path, digest):
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise SystemExit(f"unexpected bytes in {path}")


def fixtures(tmp):
    sums = dict(reversed(row.split()) for row in (INPUT / "inputs.sha256").read_text().splitlines())
    for name in ("original.wasm", "trap.wasm"):
        check_file(INPUT / name, sums[name])
    check_file(NODES, "5fd12ef16ba1f58ec2498ddd6934e4e7c036c71a4ab4cfbbf7b3efdbf9c0e7fa")
    # Only this fixture has this layout. Keep the implicit form unmodified and
    # independently encode the single recursive type as rec [type0].
    raw = NODES.read_bytes()
    if raw[8:12] != bytes.fromhex("01 12 03 5f"):
        raise SystemExit("unexpected nodes type section")
    explicit = tmp / "explicit-rec.wasm"
    explicit.write_bytes(raw[:9] + bytes.fromhex("14 03 4e 01") + raw[11:])
    check_file(explicit, "145ec5c0a30f2f7187caa01c9e68ee7f6b7138decf85ab790bc35d17b16cae00")

    # P14 writes cases.txt relative to its script. Run an unchanged copy in
    # the temporary tree to leave archived measurements untouched.
    for directory in ("work/fourteen", "artifacts/p14", "p14"):
        (tmp / directory).mkdir(parents=True)
    generator = shutil.copyfile(NEXT / "p14/cases.py", tmp / "p14/cases.py")
    subprocess.run([sys.executable, "-B", generator], env=dict(os.environ, NEXT=str(tmp)),
                   cwd=tmp, check=True, timeout=30)
    if (tmp / "artifacts/p14/cases.txt").read_bytes() != (INPUT / "cases.txt").read_bytes():
        raise SystemExit("P14 case summary mismatch")
    return [tmp / "work/fourteen/cases.json", INPUT / "original.wasm", INPUT / "trap.wasm", NODES, explicit]


def build(tmp):
    env = dict(os.environ, CGO_ENABLED="0", GOWORK="off", GOENV="off", GOTOOLCHAIN="local", GOFLAGS="")

    def go(*args):
        return subprocess.check_output(["go", *args], cwd=HERE, env=env, text=True, timeout=300)

    print(go("version").strip(), flush=True)
    deps = set(go("list", "-mod=readonly", "-deps", ".").splitlines())
    unwanted = {p for p in deps if p in {"plugin", "runtime/cgo", "cmd/compile"} or p.startswith("cmd/compile/")}
    if unwanted:
        raise SystemExit(f"unexpected host dependencies: {sorted(unwanted)}")
    host = tmp / "probe"
    go("build", "-trimpath", "-mod=readonly", "-o", host, ".")
    metadata = go("version", "-m", host)
    if "CGO_ENABLED=0" not in metadata or "github.com/achille-roussel/wazero" not in metadata:
        raise SystemExit(f"unexpected host build metadata\n{metadata}")
    print("PASS build CGO_ENABLED=0 deps_without=plugin,runtime/cgo,cmd/compile", flush=True)
    return host


def check_trace(path):
    starts = 0
    for line in path.read_text().splitlines():
        match = re.match(r"^\s*\d+\s+(execveat|execve|clone3?|vfork|fork)\(", line)
        if not match:
            continue
        call = match[1]
        if call == "execve":
            starts += 1
        elif call not in {"clone", "clone3"} or "CLONE_THREAD" not in line:
            raise SystemExit(f"unexpected process event: {line}")
    if starts != 1:
        raise SystemExit(f"expected only the initial host execve, got {starts}")
    print("PASS trace host_execve=1 other_exec=0 child_processes=0", flush=True)


def stress(host, inputs, tmp, env):
    # Separate runs, outside the process trace. Never edit the shared P14 oracle.
    gc_env = dict(env, GOGC="10", GODEBUG="gccheckmark=1")
    results = set()
    for _ in range(10):
        results.add(subprocess.check_output([host, *inputs], env=gc_env, cwd=tmp, timeout=30))
    print(f"PASS stress rounds=10 distinct_outputs={len(results)}", flush=True)
    plan = json.loads(inputs[0].read_bytes())
    plan["cases"][0]["want"] += 1
    wrong = tmp / "wrong.json"
    wrong.write_text(json.dumps(plan))
    bad = subprocess.run([host, wrong, *inputs[1:]], cwd=tmp, env=gc_env,
                         stderr=subprocess.PIPE, text=True, timeout=30)
    if not bad.returncode or "case 0 instance 0" not in bad.stderr:
        raise SystemExit(f"incorrect result was not detected at case 0: {bad.stderr}")
    print("PASS negative_control rejected_wrong_expected_value_at_case=0", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true", help="require Linux strace for the host process tree")
    parser.add_argument("--v8", action="store_true", help="require Node.js with WasmGC for the two nodes inputs")
    parser.add_argument("--stress", action="store_true", help="repeat with GC checks and a negative control")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="p15-interpreter-") as directory:
        tmp = Path(directory).resolve()
        inputs = fixtures(tmp)
        if args.v8:
            subprocess.run(["node", HERE / "reference.mjs", *inputs[-2:]], check=True, cwd=tmp, timeout=30)
        host = build(tmp)
        cmd = [host, *inputs]
        trace = tmp / "process.log"
        if args.trace:
            tracer = shutil.which("strace")
            if not tracer:
                raise SystemExit("--trace requires strace")
            cmd = [str(Path(tracer).resolve()), "-f", "-qq", "-e", "trace=%process", "-o", trace, *cmd]
        # Only the executable and its inputs run here. No Go environment or SDK on PATH.
        env = {"PATH": "/nonexistent", "GOMAXPROCS": "4"}
        subprocess.run(cmd, env=env, cwd=tmp, check=True, timeout=30)
        if args.trace:
            check_trace(trace)
        if args.stress:
            stress(host, inputs, tmp, env)


if __name__ == "__main__":
    main()
