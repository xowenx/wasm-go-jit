#!/usr/bin/env python3
"""P15-J / P16 and P21 residency experiments. Run hosts in fresh bounded Linux processes."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import traceback

import build
from build import ENGINES, REPO
import supervise
import pressure

INPUTS = {
    "J": (
        "loader/next/artifacts/p14/original.wasm",
        442,
        "62654fabed8da8f73e235c2c20891a5f02e74ac496ebfb21a1988b5c7da30b7a",
    ),
    "W": (
        "syscall/wasm/limit.wasm",
        2086,
        "d237829c15962b74120af91574acd11593d41507dd11e3f12b29fcd4cdecfe2d",
    ),
    "L": (
        "shadow-stack/lowered.wasm",
        322,
        "bcb7ade29260de9b3b72438a9bf5c8bcd08faea76c901d8b4b9304ed1cbcccb9",
    ),
}
MODES = [m for _, _, _, modes in ENGINES.values() for m in modes]


def jobs(mode, suite):
    if suite == "plain":
        yield "distinct", 12, 1, 0, 1
        if mode == "J-C":
            yield "same", 12, 1, 0, 1
            yield "cached", 12, 1, 0, 1
        if mode in ("L-C", "W-C"):
            for rep in range(1, 4):
                for order in ("cached-distinct", "cached-reverse"):
                    yield order, 16, 1, 0, rep
        if mode == "L-Q":
            for rep in range(1, 4):
                yield "concurrent", 8, 1, 0, rep
                yield "coalesced", 8, 1, 0, rep
    if suite in ("basic", "all"):
        for scenario in ("reuse", "same", "distinct", "cached", "cached-distinct", "cycle"):
            yield scenario, 12, 1, 0, 1
    if suite in ("extended", "all"):
        yield "distinct", 64, 1, 0, 1
        yield "cached-cycle", 12, 1, 0, 1
        for topology in ("shared", "private"):
            yield topology + "-serial", 8, 1, 0, 1
        for scenario in (
            "default-concurrent",
            "concurrent",
            "shared-concurrent",
            "private-concurrent",
            "coalesced",
        ):
            for rep in range(1, 4):
                yield scenario, 8, 1, 0, rep
        if mode.startswith("L-"):
            yield "hosts", 16, 1, 0, 1
        if mode in ("W-C", "L-C"):
            for order in ("cached-distinct", "cached-reverse"):
                for rep in range(1, 4):
                    yield order, 16, 1, 0, rep
        if mode == "J-C":
            yield "rotate", 2, 1, 11000, 1
            yield "budget", 36, 1, 32768, 1
            yield "tables", 64, 1, 32768, 1
        if mode == "L-Q":
            yield "distinct", 12, 4, 0, 1
            for count in (1, 4):
                yield "large", 1, count, 0, 1
            for rep in range(1, 4):
                yield "concurrent", 8, 4, 0, rep


def plan(mode, scenario, n, workers, budget):
    rel, expected, sha = INPUTS[mode[0]]
    f = REPO / "experiments" / rel
    if f.stat().st_size != expected or build.sha(f) != sha:
        raise ValueError("invalid input " + str(f))
    return dict(Mode=mode, Scenario=scenario, N=n, Workers=workers, Budget=budget, Input=str(f), SHA=sha)


def matrix(mode, suite, exe, work, out, tracer):
    failures = []
    for job in jobs(mode, suite):
        scenario, n, workers, budget, rep = job
        name = f"{mode}.{scenario}.{n}.w{workers}.{rep}"
        spec = plan(mode, *job[:-1])
        if scenario == "large":
            expanded = work / "extended.wasm"
            expanded.write_bytes(pressure.extend(Path(spec["Input"]).read_bytes()))
            spec.update(
                Control=spec["Input"],
                Input=str(expanded),
                SHA=build.sha(expanded),
                ExtraAdds=pressure.FUNCTIONS * pressure.ADDS,
            )
        result = supervise.run(exe, spec, tracer, work)
        result["rep"] = rep
        supervise.store(result, out / "raw" / (name + ".json.gz"))
        reason = result["reason"]
        if reason != "count" or result.get("trace_error"):
            failures.append(name)
            print(name, reason, result.get("trace_error", ""), result["stderr"][:1500], flush=True)
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="new absolute path")
    parser.add_argument("--suite", choices=["basic", "extended", "plain", "all"], default="all")
    parser.add_argument("--modes", choices=MODES, nargs="+", default=MODES)
    parser.add_argument("--no-trace", action="store_true", help="omit Linux process evidence")
    args = parser.parse_args()
    out = args.out
    if not out.is_absolute() or out.exists():
        parser.error("--out must be a new absolute path")
    if len(set(args.modes)) != len(args.modes):
        parser.error("duplicate mode")
    if (
        platform.system() != "Linux"
        or platform.machine() != "x86_64"
        or os.sysconf("SC_PAGE_SIZE") != 4096
    ):
        parser.error("requires Linux/amd64 with 4096-byte pages")
    env = dict(
        os.environ,
        GOENV="off",
        GOWORK="off",
        GOTOOLCHAIN="local",
        GOAMD64="v1",
        GOOS="linux",
        GOARCH="amd64",
        CGO_ENABLED="0",
        GOMAXPROCS="2",
        GOFLAGS="",
    )
    for key in ("GOEXPERIMENT", "GODEBUG", "GOFIPS140"):
        env.pop(key, None)

    def command(*a):
        return subprocess.check_output(a, text=True, env=env, cwd=REPO).strip()

    version = command("go", "version")
    if version != "go version go1.27.5 linux/amd64":
        parser.error("expected Go 1.27.5, got " + version)
    tracer = None if args.no_trace else shutil.which("strace")
    failures = []
    if not args.no_trace and tracer is None:
        failures.append("missing strace")
    metadata = dict(
        utc=datetime.now(timezone.utc).isoformat(),
        git=command("git", "rev-parse", "HEAD"),
        start="f5fe28dd422008bf2a535fdd05d874750181c35a51c9414bbe202f2c4a8a5e29",
        go=version,
        python=platform.python_version(),
        linux=platform.release(),
        env=supervise.ENV,
        limits=supervise.LIMITS,
        strace=command(tracer, "-V").splitlines()[0] if tracer else None,
        suite=args.suite,
        modes=args.modes,
        argv=sys.argv,
        cpu=next(
            x.split(":", 1)[1].strip()
            for x in Path("/proc/cpuinfo").read_text().splitlines()
            if x.startswith("model name")
        ),
    )
    failures.extend(execute(out, args.suite, metadata, env, tracer))
    if args.suite == "all":
        failures.extend(execute(out / "plain", "plain", metadata, env, tracer))
    import summary

    failures.extend(summary.summarize(out))
    if failures:
        raise SystemExit(f"failed: {failures}")


def execute(out, suite, meta, env, tracer):
    failures = []
    metadata = dict(meta, suite=suite, utc=datetime.now(timezone.utc).isoformat())
    out.mkdir(parents=True)
    (out / "raw").mkdir()
    (out / "environment.json").write_text(json.dumps(metadata, indent=2) + "\n")
    with tempfile.TemporaryDirectory(prefix="wasmgc-residency-") as tmp:
        for key, (_, _, _, modes) in ENGINES.items():
            chosen = [m for m in modes if m in metadata["modes"]]
            if not chosen:
                continue
            print("build", key, flush=True)
            work = Path(tmp) / key
            try:
                exe = build.compile_host(
                    work,
                    out / key,
                    key,
                    env,
                    minimal=suite in ("all", "extended"),
                    tracer=tracer,
                    plain=suite == "plain",
                )
                if (out / key / "minimal-error.log").exists():
                    failures.append(key + " minimal build")
            except Exception:
                (out / f"{key}-error.log").write_text(traceback.format_exc())
                traceback.print_exc()
                failures.append(f"build {key}")
                continue
            if "L-Q" in chosen and suite in ("all", "extended"):
                wrong = plan("L-Q", "wrong-type", 1, 1, 0)
                bad = work / "wrong-type.wasm"
                bad.write_bytes(pressure.extend(Path(wrong["Input"]).read_bytes(), wrong_type=True))
                wrong.update(Control=wrong["Input"], Input=str(bad), SHA=build.sha(bad))
                result = supervise.run(exe, wrong, tracer, work)
                supervise.store(result, out / "wrong-type.json.gz")
                if not result["returncode"] or "unknown local 0" not in result["stderr"]:
                    failures.append("expected invalid type rejection")
            for mode in chosen:
                print(mode, suite, flush=True)
                failures.extend(matrix(mode, suite, exe, work, out, tracer))
    return failures


if __name__ == "__main__":
    main()
