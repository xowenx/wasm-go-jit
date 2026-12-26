"""Paired fresh processes, shared warm OS page cache, Linux/amd64 only."""

import itertools
import json
import os
import platform
import re
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
CTRL = BASE / "work/control"
SRC = BASE / "src/target/experiments/compiler"
LOG = BASE / "logs"
MEM = BASE / "work/test7"
GOROOT = BASE / "tools/go"
LINK = GOROOT / "pkg/tool/linux_amd64/link"
N = 60
orders = ["".join(x) for x in itertools.permutations("ABC")]
schedule = [
    (i, orders[i % 6], ("mem", "plugin") if (i + i // 6) % 2 == 0 else ("plugin", "mem"))
    for i in range(N)
]
# Both run exactly four logical CPUs on this machine. No changes to system settings.
cpus = sorted(os.sched_getaffinity(0))[:4]
assert len(cpus) == 4
os.sched_setaffinity(0, set(cpus))


def env(impl, d):
    e = dict(
        GOMAXPROCS="4",
        GOGC="100",
        GOAMD64="v1",
        LANG="C",
        LC_ALL="C",
        HOME=str(d),
        TMPDIR=str(d),
        TZ="UTC",
    )
    if impl == "mem":
        e.update(PATH="/nonexistent", CGO_ENABLED="0")
    else:
        e.update(
            PATH="/usr/bin:/bin",
            CGO_ENABLED="1",
            GOROOT=str(GOROOT),
            GOTOOLCHAIN="local",
            GOENV="off",
        )
    return e


@contextmanager
def temps(impl):
    with tempfile.TemporaryDirectory(dir=BASE / "work/tmp") as name:
        d = Path(name)
        if impl != "mem":
            for f in ["ircompile.so", "ircompile", "guest.go", "deps.cfg"]:
                (d / f).symlink_to(CTRL / f)
        yield d


def command(impl, mode, arg, d):
    if impl == "mem":
        return [MEM, mode, arg]
    if impl == "upstream":
        return [CTRL / "host", d, LINK, d, arg]
    return [CTRL / "perf", mode, arg, d, LINK]


def test(impl, opt, trace=False):
    prefix = "p7-" + impl + "-" + opt + ("-trace" if trace else "")
    with temps(impl) as d:
        cmd = command(impl, "p7check", opt, d)
        if trace:
            cmd = [
                shutil.which("strace"),
                "-f",
                "-e",
                "trace=%process,%file,mmap,mprotect,munmap",
                "-o",
                LOG / f"{prefix}.strace",
            ] + cmd
        res = sp.run(
            cmd,
            cwd=SRC if impl == "upstream" else d,
            env=env(impl, d),
            capture_output=True,
            timeout=65,
        )
        (LOG / f"{prefix}.log").write_bytes(res.stdout)
        (LOG / f"{prefix}.err").write_bytes(res.stderr)
        if res.returncode:
            raise RuntimeError((impl, opt, res.returncode, res.stdout[-600:], res.stderr[:1100]))
        t = res.stdout.decode()
        assert (
            "compiled=3 cache_hits=1 result=42 PASS" in t
            and "publish old_inflight_B=42 new_C=43 old_held=17 new_held=88" in t
        )
        for a, b, c, k in [("A", 42, 0, "false"), ("B", 42, 1, "true"), ("C", 43, 1, "true")]:
            assert (
                f"check label={a} result={b} allocs_per_eval={c} retained={k} isolated=true null_trap=true wrap=true"
                in t
            )
            if impl != "upstream":
                import hashlib

                assert hashlib.sha256((SRC / f"fixtures/{a}.wasm").read_bytes()).hexdigest() in t
        if impl == "upstream" and opt in ["normal", "noinline"]:
            for label in "ABC":
                shutil.copyfile(d / f"{label}.log", LOG / f"p7-upstream-{opt}-{label}.asm")
        if impl == "mem":
            assert not list(d.iterdir()), list(d.iterdir())
        if trace:
            s = (LOG / f"{prefix}.strace").read_text()
            ex = [l for l in s.splitlines() if re.search(r"\b(?:execve|execveat|fork|vfork)\(", l)]
            assert len(ex) == 1 and "test7" in ex[0]
            assert all("CLONE_THREAD" in l for l in s.splitlines() if re.search(r"\bclone3?\(", l))
            assert not re.search(
                r'guest\.go|\.a"|\.so"|\.wasm"|O_WRONLY|O_RDWR|O_CREAT|O_TRUNC|/bin/(go|gcc)|/go/pkg',
                s,
            )
            assert sum("mprotect(" in l and "PROT_READ|PROT_EXEC" in l for l in s.splitlines()) >= 3
        print(prefix, "PASS", flush=True)


def timeout_handler(signum, frame):
    raise TimeoutError("20s per host")


def bench(impl, order, i, logdir):
    runid = f"{i:02d}-{impl}"
    with temps(impl) as d:
        cmd = command(impl, "p7bench", order, d)
        e = env(impl, d)
        with (logdir / f"{runid}.err").open("wb") as err:
            p = None
            try:
                signal.signal(signal.SIGALRM, timeout_handler)
                signal.alarm(20)
                before = time.perf_counter_ns()
                p = sp.Popen(
                    cmd,
                    env=e,
                    cwd=d,
                    stdout=sp.PIPE,
                    stderr=err,
                    stdin=sp.DEVNULL,
                    start_new_session=True,
                )
                first = p.stdout.readline()
                cold = time.perf_counter_ns() - before
                text = (first + p.stdout.read()).decode()
                status = p.wait()
            except BaseException:
                if p and p.poll() is None:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
                raise
            finally:
                signal.alarm(0)
        (logdir / f"{runid}.log").write_text(f"PROBE {impl} {order} {i} {cold} {status}\n" + text)
        if status != 0 or not text.endswith("PASS\n"):
            raise RuntimeError("failed " + runid)
        assert first.decode().strip() == f"FIRST {order[0]} {43 if order[0] == 'C' else 42}"
        assert "".join(l.split()[1] for l in text.splitlines() if l.startswith("MISS ")) == order
        if impl == "mem":
            assert not list(d.iterdir())
        return cold


def check():
    for opt in ["normal", "noinline", "inproc"]:
        test("upstream", opt)
    for opt in ["normal", "noinline"]:
        for impl in ["plugin", "mem"]:
            test(impl, opt)
    test("mem", "normal", True)
    test("mem", "noinline", True)


def run():
    trials = LOG / "p7-pairs"
    trials.mkdir(exist_ok=False)
    quota_file = Path("/sys/fs/cgroup/cpu.max")
    facts = dict(
        cpus=cpus,
        quota=quota_file.read_text().strip() if quota_file.exists() else None,
        date_utc=time.strftime("%FT%TZ", time.gmtime()),
        go="go1.27.5",
        GOMAXPROCS=4,
        GOGC=100,
        system=platform.uname().system,
        release=platform.uname().release,
        cpu=next(l for l in Path("/proc/cpuinfo").read_text().splitlines() if "model name" in l),
        schedule=schedule,
    )
    (trials / "plan.json").write_text(json.dumps(facts, indent=2))
    outcomes = []
    for i, order, pair in schedule:
        for impl in pair:
            try:
                ns = bench(impl, order, i, trials)
                print(i, order, impl, "PASS", ns, flush=True)
            except Exception as ex:
                outcomes.append((i, order, impl, str(ex)))
                print(i, order, impl, "FAIL", str(ex), flush=True)
    (trials / "failures.json").write_text(json.dumps(outcomes))
    if outcomes:
        raise RuntimeError(outcomes)


if __name__ == "__main__":
    if sys.argv[1] == "check":
        check()
    elif sys.argv[1] == "bench":
        run()
    elif sys.argv[1] == "smoke":
        for impl in ("mem", "plugin"):
            print(impl, bench(impl, "ABC", 0, LOG))
