"""Bounded subprocess harness. Observe stopped-at-checkpoint hosts from outside."""

import gzip
import json
import os
from pathlib import Path
import re
import resource
import select
import signal
import subprocess
import time

ENV = {"PATH": "/nonexistent", "GOMAXPROCS": "4", "GOMEMLIMIT": "384MiB"}
AS = 2 << 30
CPU = 45
WALL = 60
RSS_STOP = 512 << 20
LIMITS = dict(as_bytes=AS, cpu_seconds=CPU, wall_seconds=WALL, rss_stop_bytes=RSS_STOP)
HEADER = re.compile(rb"^[0-9a-f]+-[0-9a-f]+ ")


def cap():
    for key, n in [(resource.RLIMIT_CORE, 0), (resource.RLIMIT_AS, AS), (resource.RLIMIT_CPU, CPU)]:
        resource.setrlimit(key, (n, n))


def proc(pid):
    """Summarize every executable VMA. A merged VMA is not a compile count."""
    path = Path("/proc") / str(pid)
    stats = {
        k.decode(): int(n) * 1024
        for k, n in re.findall(
            rb"^(Vm(?:HWM|RSS|Size|Peak)):\s+(\d+) kB", (path / "status").read_bytes(), re.M
        )
    }
    maps = []
    total = anon = ex = ex_anon = ex_rss = 0
    current = None
    for line in (path / "smaps").read_bytes().splitlines():
        if HEADER.match(line):
            fields = line.split(maxsplit=5)
            current = None
            if b"x" in fields[1]:
                start, end = map(lambda n: int(n, 16), fields[0].split(b"-"))
                label = fields[5].decode() if len(fields) == 6 else ""
                is_anon = not label or label.startswith("[anon:")
                ex += end - start
                if is_anon:
                    ex_anon += end - start
                current = [fields[0].decode(), fields[1].decode(), label, 0]
                maps.append(current)
        elif line.startswith(b"Rss:"):
            size = int(line.split()[1]) * 1024
            total += size
            if current is not None:
                current[-1] = size
                if is_anon:
                    ex_rss += size
        elif line.startswith(b"Anonymous:"):
            anon += int(line.split()[1]) * 1024
    if not total or not ex or "VmHWM" not in stats:
        raise RuntimeError("incomplete procfs view")
    return dict(
        **stats, RSS=total, Anonymous=anon, Exec=ex, ExecAnon=ex_anon, ExecAnonRSS=ex_rss, ExecMaps=maps
    )


def validate_trace(trace):
    starts = threads = 0
    for line in trace.splitlines():
        m = re.match(r"^\s*\d+\s+(execveat|execve|clone3?|vfork|fork)\(", line)
        if not m:
            continue
        if m[1] == "execve":
            starts += 1
        elif m[1] in ("clone", "clone3") and "CLONE_THREAD" in line:
            threads += 1
        else:
            raise RuntimeError("unexpected process event " + line)
    if starts != 1:
        raise RuntimeError(f"execve count {starts}")
    return dict(execve=starts, thread_calls=threads)


def run(exe, plan, tracer, work):
    trace = work / "trace"
    stderr = work / "stderr"
    cmd = [str(exe), json.dumps(plan, separators=(",", ":"))]
    if tracer:
        cmd = [tracer, "-f", "-qq", "-e", "trace=%process", "-o", str(trace), *cmd]
    result = dict(command=cmd, plan=plan, reason="count", stages=[])
    deadline = time.monotonic() + WALL
    with stderr.open("wb") as err:
        p = subprocess.Popen(
            cmd,
            cwd=work,
            env=ENV,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=err,
            preexec_fn=cap,
            start_new_session=True,
        )
        try:
            while True:
                if not select.select([p.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
                    raise TimeoutError("wall deadline")
                raw = p.stdout.readline()
                if not raw:
                    break
                row = json.loads(raw)
                row["Proc"] = proc(row["PID"])
                result["stages"].append(row)
                if max(row["Proc"]["VmHWM"], row["Proc"]["RSS"]) > RSS_STOP:
                    raise RuntimeError("RSS watchdog checkpoint")
                p.stdin.write(b"\n")
                p.stdin.flush()
            p.wait(timeout=max(0.1, deadline - time.monotonic()))
            if p.returncode:
                result["reason"] = f"host exit {p.returncode}"
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            result["reason"] = str(exc)
        finally:
            if p.poll() is None:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                p.wait()
            p.stdin.close()
            p.stdout.close()
    result["returncode"] = p.returncode
    result["stderr"] = stderr.read_text(errors="replace")
    if tracer:
        result["trace"] = trace.read_text(errors="replace") if trace.exists() else ""
        try:
            result["trace_check"] = validate_trace(result["trace"])
        except RuntimeError as e:
            result["trace_error"] = str(e)
    return result


def store(result, path):
    path.write_bytes(
        gzip.compress(
            (json.dumps(result, ensure_ascii=False, separators=(",", ":")) + "\n").encode(), mtime=0
        )
    )
