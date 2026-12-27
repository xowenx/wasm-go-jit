"""Independent processes for the mode, semantics, scheduling and performance probes."""

import csv
import hashlib
import importlib.util
import json
import os
import re
import resource
import shutil
import subprocess as sp
import sys
import time
from functools import partial
from pathlib import Path

from build import ROOT

if not __debug__:
    sys.exit("Checks require an ordinary Python interpreter without -O.")
EXP = ROOT.parents[1]
P14 = EXP / "loader/next/artifacts/p14"
MODE = {"I": "i", "J-I": "j", "J-C": "j", "W-C": "w", "L-I": "w", "L-C": "w", "L-Q": "q"}
GC = ("I", "J-I", "J-C", "L-I", "L-C", "L-Q")
ALL = tuple(MODE)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(file, obj):
    file.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def rows(file):
    with file.open() as stream:
        return list(csv.DictReader(stream))


def write_rows(file, data):
    with file.open("w", newline="") as f:
        out = csv.DictWriter(f, fieldnames=list(data[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(data)


def fixtures(work):
    out = work / "inputs"
    out.mkdir(parents=True)
    spec = importlib.util.spec_from_file_location("baseline", ROOT.parent / "interpreter/run.py")
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    cases, original, trap, nodes, explicit = baseline.fixtures(out)
    linear = EXP / "syscall/wasm/limit.wasm"
    assert len(linear.read_bytes()) == 2086
    assert (
        sha(linear.read_bytes()) == "d237829c15962b74120af91574acd11593d41507dd11e3f12b29fcd4cdecfe2d"
    )
    assert sha(linear.read_bytes()) in (P14 / "linear.log").read_text()
    paths = {"original": original, "trap": trap, "nodes": nodes, "explicit": explicit, "linear": linear}
    for name, file in paths.items():
        shutil.copyfile(file, out / (name + ".wasm"))
    shutil.copyfile(cases, out / "cases.json")
    for path in [
        *(ROOT / "fixtures").glob("*.wasm"),
        *(ROOT.parent / "direct/fixtures").glob("*.wasm"),
    ]:
        assert not (out / path.name).exists()
        shutil.copyfile(path, out / path.name)
    return out


def limits(as_gib):
    # Separate hard virtual-address limit. QBE may reserve 8 GiB + one page of address
    # range for each Wasm memory. The RSS ceiling is checked by the parent.
    resource.setrlimit(resource.RLIMIT_AS, (as_gib << 30, as_gib << 30))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def run(
    work,
    mode,
    action,
    case,
    *args,
    procs=4,
    diagnostic=False,
    trace=None,
    timeout=12,
    bench=False,
    mem_mb=512,
    as_gib=24,
    memory_trace=False,
):
    binary = MODE[mode]
    if diagnostic and binary == "j":
        binary = "jd"
    guest = work / "inputs" / (case + ".wasm")
    command = [str(work / "bin" / binary), mode, action, guest.name, *map(str, args)]
    env = {"PATH": "/nonexistent", "GOMAXPROCS": str(procs), "GOGC": "100", "LANG": "C"}
    if mode.startswith("L-") and action not in ("timed", "warm", "cache", "batch", "budget"):
        env["PRODUCTS"] = str((work / "products").resolve())
    if diagnostic:
        env["LAB_DIAGNOSTIC"] = "1"
    if trace:
        assert not bench
        command = [
            shutil.which("strace"),
            "-f",
            "-qq",
            "-e",
            "trace=%process,mmap,munmap" if memory_trace else "trace=%process",
            "-o",
            str(trace),
            *command,
        ]
    entry = {
        "mode": mode,
        "action": action,
        "case": case,
        "args": list(args),
        "binary": binary,
        "P": procs,
        "input_sha256": sha(guest.read_bytes()),
        "diagnostic": diagnostic,
        "address_gib": None if bench else as_gib,
        "rss_mib": None if bench or trace else mem_mb,
        "timeout_s": timeout,
    }
    start = time.monotonic()
    wall = time.time_ns()
    child = sp.Popen(
        command,
        cwd=guest.parent,
        env=env,
        stdout=sp.PIPE,
        stderr=sp.PIPE,
        preexec_fn=None if bench else partial(limits, as_gib),
        start_new_session=True,
    )
    stop = None
    try:
        while True:
            try:
                stdout, stderr = child.communicate(timeout=timeout if bench else 0.04)
                break
            except sp.TimeoutExpired:
                if time.monotonic() - start >= timeout:
                    stop = "TIMEOUT"
                elif not bench:
                    try:
                        status = Path("/proc", str(child.pid), "status").read_text()
                        rss = re.search(r"VmRSS:\s+(\d+) kB", status)
                        if rss and int(rss[1]) > mem_mb * 1024:
                            stop = "RSS_LIMIT"
                    except (FileNotFoundError, ProcessLookupError):
                        pass
                if stop:
                    os.killpg(child.pid, 9)
                    stdout, stderr = child.communicate()
                    break
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
    entry["exit"] = child.returncode
    if stderr:
        entry["stderr"] = stderr.decode(errors="replace")
    try:
        row = json.loads(stdout)
    except (UnicodeDecodeError, json.JSONDecodeError):
        row = {"status": "NO_REPORT", "stdout": stdout.decode(errors="replace")}
    entry["raw"] = row
    if "first_wall" in row:
        entry["launch_wall"] = wall
        entry["cold_ns"] = row["first_wall"] - wall
    if stop:
        entry["stop"] = stop
    if row.get("status") == "PASS":
        assert (row["mode"], row["P"], row["action"], row["source_sha256"]) == (
            mode,
            procs,
            action,
            entry["input_sha256"],
        )
        assert child.returncode == 0
    return entry


def append(file, item):
    with file.open("a") as f:
        f.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")


def read(file):
    with file.open() as f:
        for line in f:
            yield json.loads(line)


def trace_check(path):
    lines = path.read_text().splitlines()
    calls = [s for s in lines if re.match(r"^\s*\d+\s+(execveat|execve|clone3?|vfork|fork)\(", s)]
    assert calls and "execve(" in calls[0]
    for s in calls[1:]:
        assert re.search(r"\bclone3?\(", s) and "CLONE_THREAD" in s, s
    return {"exec": 1, "thread_calls": len(calls) - 1, "child_processes": 0}
