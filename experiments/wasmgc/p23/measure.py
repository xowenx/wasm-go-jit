"""P23 measurements. Run each cell in a new process and keep failures."""

import argparse
import hashlib
import json
import os
import subprocess as sp
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = HERE / "rules/documents.json"
PROGRAMS = ("fft", "fib", "loop", "quicksort", "soli", "takc", "taku")
MODES = ("J-I", "J-C", "L-C", "W-C")
LOCK = {
    name: sha
    for sha, name in (line.split() for line in (HERE / "corpus.sha256").read_text().splitlines())
}
assert len(LOCK) == 28


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def source(root, build, program, mode, scale):
    target = "wasm" if mode == "W-C" else "wasm-gc"
    if program == "rules":
        path = build / "rules" / target / "rules.wasm"
    else:
        name = ("smoke/" if scale == "smoke" else "") + target + "/" + program + ".wasm"
        path = root / name
        if digest(path) != LOCK[name]:
            raise ValueError("corpus digest " + name)
    return path


def job(opts, program, mode, scale, task, repeat=0, diag=False, **details):
    raw = source(opts.inputs, opts.build, program, mode, scale)
    binary = ("jd" if diag else "j") if mode[0] == "J" else "w"
    exe = opts.build / "bin" / binary
    row = dict(
        program=program,
        mode=mode,
        scale=scale,
        task=task,
        repeat=repeat,
        diag=diag,
        sha256=digest(raw),
        binary=binary,
        exe_sha256=digest(exe),
        **details,
    )
    args = [exe, mode, "p23", raw, task, program, str(repeat)]
    if program == "rules":
        args.append(CASES)
        row["documents_sha256"] = digest(CASES)
    env = dict(os.environ, GOMAXPROCS="4", LAB_DIAGNOSTIC=str(int(diag)))
    for key in ("PRODUCTS", "WASM_JIT", "WASM_JIT_EXITS", "GODEBUG", "GOGC", "GOMEMLIMIT"):
        env.pop(key, None)
    t = time.monotonic()
    try:
        p = sp.run(args, env=env, text=True, capture_output=True, timeout=opts.timeout)
        row["exit"] = p.returncode
        if p.stderr:
            row["stderr"] = p.stderr[:10000].replace(str(opts.build), "$BUILD")
        try:
            row["row"] = json.loads(p.stdout)
        except json.JSONDecodeError:
            row["stdout"] = p.stdout[:10000]
    except sp.TimeoutExpired:
        row["timeout"] = opts.timeout
    row["wall_s"] = round(time.monotonic() - t, 5)
    return row


def collect(opts):
    if opts.part in ("smoke", "full", "dispatch"):
        scale = "smoke" if opts.part == "dispatch" else opts.part
        for name in PROGRAMS:
            for mode in ("L-C", "J-C", "W-C", "J-I"):
                yield job(opts, name, mode, scale, "call", diag=opts.part == "dispatch")
    elif opts.part == "full-jit":
        for name in PROGRAMS:
            yield job(opts, name, "J-C", "full", "call", diag=True)
    elif opts.part == "soli-repeat":
        for mode in ("J-I", "J-C", "W-C"):
            for n in (0, 1, 0):
                yield job(opts, "soli", mode, "full", "profile", repeat=n)
    elif opts.part == "rules":
        for diag in (False, True):
            for mode in MODES:
                yield job(opts, "rules", mode, "custom", "call", diag=diag)
    elif opts.part == "profile":
        for name in (*PROGRAMS, "rules"):
            for mode in MODES:
                yield job(
                    opts, name, mode, "custom" if name == "rules" else "smoke", "profile", repeat=4
                )
    elif opts.part in ("cancel", "cancel-check"):
        for trial in range(1 if opts.part == "cancel" else 4):
            for name in ("loop", "rules"):
                for mode in MODES:
                    for task in ("pre", "during"):
                        yield job(
                            opts,
                            name,
                            mode,
                            "custom" if name == "rules" else "full",
                            task,
                            **({"trial": trial + 1} if opts.part == "cancel-check" else {}),
                        )
    else:
        raise ValueError(opts.part)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("inputs", type=Path)
    ap.add_argument("build", type=Path)
    ap.add_argument("part")
    ap.add_argument("dest", type=Path)
    ap.add_argument("--timeout", type=int, default=900)
    a = ap.parse_args()
    with a.dest.open("x") as out:
        for row in collect(a):
            print(json.dumps(row, ensure_ascii=False, separators=(",", ":")), file=out, flush=True)
            r = row.get("row", {})
            print(
                row["program"],
                row["mode"],
                r.get("status", "missing"),
                row["wall_s"],
                str(r.get("error", row.get("stderr", "")))[:94],
                flush=True,
            )
