#!/usr/bin/env python3
"""WasmGC research entry point. Run in a checkout on Linux/amd64, Go 1.27.5."""

import argparse
import os
import subprocess as sp
import sys
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
LAB = HERE / "lab"
sys.path.insert(0, str(LAB))


def call(*cmd, cwd=REPO, output=None):
    if output is None:
        sp.run(cmd, cwd=cwd, check=True)
    else:
        with output.open("xb") as stream:
            sp.run(cmd, cwd=cwd, check=True, stdout=stream, stderr=sp.STDOUT)


def py(file, *args, output=None):
    call(sys.executable, "-B", HERE / file, *args, output=output)


def offline():
    with TemporaryDirectory(prefix="wasmgc-check-") as temp:
        check = Path(temp) / "check"
        py("direct/test_results.py")
        py("direct/results.py", HERE / "direct/records", "--out", check)
        for key in ("details", "dispatch", "runs", "stages"):
            file = key + ".csv"
            assert (check / file).read_bytes() == (HERE / "direct/records" / file).read_bytes(), file
        py("smoke/summarize.py", HERE / "smoke/records")
        py("lab/early_audit.py")
        py("residency/test_records.py")
        call("go", "test", "-count=1", "./...", cwd=LAB)
        py("lab/fixtures/build.py")
        py("lab/recheck.py")
        py("lab/verify_replication.py")
        py("lab/recount.py")
        py("lab/recount.py", LAB / "records/replication/p21")
        py("lab/scale.py")
        py("lab/series.py", "--check")


def replay(mode, out):
    import bench
    import build
    import compare
    import lifetime
    import parse
    import products
    import schedule
    from control import ALL, dump, fixtures, write_rows
    from provenance import metadata, now

    out.mkdir(parents=True)
    full = mode == "full"
    direct = mode in ("p15j", "full")
    smoke = mode in ("p16", "full")
    data = out / "lab"
    data.mkdir()
    desc = {"mode": mode, "start": now(), "steps": {}}

    def step(name, fn, *args, **kwargs):
        print("Running", name, flush=True)
        try:
            fn(*args, **kwargs)
        except (Exception, SystemExit):
            (out / (name + ".failure.log")).write_text(traceback.format_exc())
            desc["steps"][name] = "FAILED"
            print("FAILED", name, flush=True)
        else:
            desc["steps"][name] = "completed"
        dump(out / "progress.json", desc)
        return desc["steps"][name] == "completed"

    metadata(data, [mode])
    for label, flags in [("i-default", []), ("i-stress", ["--trace", "--v8", "--stress"])]:
        step(label, py, "interpreter/run.py", *flags, output=out / (label + ".log"))
    for enabled, label in [(direct, "direct"), (smoke, "smoke")]:
        if enabled:
            step(label, py, label + "/run.py", "--out", out / label)
            step("audit-" + label, py, "lab/early_audit.py", "--" + label, out / label)
    modes = ALL if full else (("J-I", "J-C") if direct else ("W-C", "L-I", "L-C", "L-Q"))
    args = [] if full else ["--suite", "basic", "--modes", *modes]
    step("residency", py, "residency/run.py", "--out", out / "residency", *args)
    step("check-residency", py, "residency/summary.py", "--check", out / "residency")

    with TemporaryDirectory(prefix="wasmgc-run-") as temp:
        work = Path(temp)
        step("unit", call, "go", "test", "-count=1", "./...", cwd=LAB, output=data / "go-test.log")
        step("inputs", fixtures, work)
        for k in ["i", "j", "jd", "w", "q"] if full else (["j"] if direct else ["w"]):
            step("build-" + k, build.build, work, k, data / "build")
        if full:
            step("P18-emit", products.emit, work, data / "p18")
            step("P17", parse.measure, work, data / "p17")
            step("P18", products.measure, work, data / "p18")
            step("P19", lifetime.measure, work, data / "p19", data / "p18")
            step("oracle", compare.oracle, work, data / "p20")
            step("archive-oracle", compare.record, work, data / "p20")
            step(
                "oracle-controls",
                py,
                "lab/oracle/test_oracle.py",
                work / "inputs",
                output=data / "p20/controls.log",
            )
            step("P20", compare.collect, work, data / "p20")
            step("P20-table", compare.report, data / "p20", data / "p17", data / "p18")
            step("P20-address", compare.memory_control, work, data / "p20")
            step("P20-short", schedule.cutoff, work, data / "short")
        sched = ALL if full else (("J-I", "J-C") if direct else ("W-C",))
        if step("schedule", schedule.measure, work, data / "schedule", sched):
            step(
                "schedule-table",
                write_rows,
                data / "schedule/summary.csv",
                schedule.summarize(data / "schedule", sched),
            )
        if full:

            def timed():
                e = bench.Evidence(data, out / "direct", out / "smoke")
                table, ok = bench.diagnose(work, data / "p21", e)
                if (
                    desc["steps"]["audit-direct"] != "completed"
                    or desc["steps"]["audit-smoke"] != "completed"
                ):
                    raise RuntimeError("review independent P15-J or P16 evidence before ranking")
                bench.measure(work, data / "p21", e, ok)

            step("P21", timed)
            step(
                "offline-replay",
                py,
                "lab/recheck.py",
                "--data",
                data,
                "--direct",
                out / "direct",
                "--smoke",
                out / "smoke",
            )
    desc["end"] = now()
    desc["scope"] = "Driver completion only. FAIL and REJECT trials remain in the per-suite tables."
    dump(out / "progress.json", desc)
    if "FAILED" in desc["steps"].values():
        raise SystemExit("Incomplete replay, see " + str(out / "progress.json"))
    print("Driver completed. See per-suite evidence and failure rows in", out, flush=True)


def main():
    if not __debug__:
        raise SystemExit("Python checks require assertions enabled")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("p15j", "p16", "full", "check"))
    p.add_argument("--out", type=Path, help="new absolute output directory, required except for check")
    args = p.parse_args()
    os.environ.update(
        CGO_ENABLED="0",
        GOAMD64="v1",
        GOMAXPROCS="4",
        GOWORK="off",
        GOENV="off",
        GOFLAGS="",
        GOTOOLCHAIN="local",
        GOEXPERIMENT="",
        PYTHONDONTWRITEBYTECODE="1",
    )
    for key in list(os.environ):
        if key.startswith(("WASM_", "QUICKJS_")) or key in ("GODEBUG", "GOGC"):
            del os.environ[key]
    if args.mode == "check":
        if args.out:
            p.error("check is read-only")
        offline()
        return
    if not args.out or not args.out.is_absolute() or args.out.exists():
        p.error("please choose a new absolute --out directory")
    replay(args.mode, args.out)


if __name__ == "__main__":
    main()
