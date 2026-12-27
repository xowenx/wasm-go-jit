"""Isolated consumer modules and pinned temporary diagnostic builds."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import traceback

import probes

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
ENGINES = {
    "quick": (
        "github.com/go-quickjs/go-quickjs",
        "v0.49.4-0.20261226130247-2bbdfa8fe13f",
        "2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454",
        ("J-I", "J-C"),
    ),
    "wazero": (
        "github.com/tetratelabs/wazero",
        "v1.12.0",
        "2ab480b55fa408d6b35df97fe32a60d08bd6e201",
        ("W-C", "L-I", "L-C"),
    ),
    "qbe": ("modernc.org/jit/wasm", "v0.6.0", "ba35f51739f5b12e462ed8e5950e118d1fa30435", ("L-Q",)),
}
HEAP = REPO / "experiments/shadow-stack/heap.go"
BASE = ["-trimpath", "-buildvcs=false", "-pgo=off", "-tags=quickjs_jit"]


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def prepare(work, key):
    mod, version, _, modes = ENGINES[key]
    shutil.copytree(HERE / "host", work)
    g = work / "adapter.go.in"
    adapter = (
        g.read_text()
        .replace("@ENGINE@", mod + ("/wasm" if key == "quick" else ""))
        .replace("@MODES@", ",".join(map(json.dumps, modes)))
        .replace("@EXTRA@", '"modernc.org/jit/wasm/experimental"' if key == "qbe" else "")
        .replace(
            "@BUDGET@",
            "cfg=cfg.WithJITMemoryLimit(budget)" if key == "quick" else 'panic("unexpected JIT budget")',
        )
        .replace(
            "@WORKERS@",
            "return experimental.WithCompilationWorkers(ctx,n)"
            if key == "qbe"
            else 'panic("unexpected workers")',
        )
    )
    (work / "adapter.go").write_text(adapter)
    if sha(HEAP) != "f28606f0656e11ce79b77b8745f617cc015679c848a7102027dfa1d29d5f0705":
        raise ValueError("changed shadow-stack/heap.go")
    heap = (
        HEAP.read_text()
        .split("// Ordinary Go heap nodes.", 1)[1]
        .split("func (f *frame) register(", 1)[0]
    )
    (work / "heap.go").write_text(
        'package main\nimport ("fmt"; "weak")\n// Ordinary Go heap nodes.' + heap
    )


def compile_host(work, log, key, env, minimal=False, tracer=None, plain=False):
    mod, version, revision, modes = ENGINES[key]
    log.mkdir()
    prepare(work, key)
    for ext in ("mod", "sum"):
        shutil.copy2(HERE / f"locks/{key}.{ext}", work / f"go.{ext}")

    def run(name, *cmd):
        with (log / "commands.jsonl").open("a") as f:
            print(json.dumps(cmd), file=f)
        p = subprocess.run(cmd, cwd=work, env=env, capture_output=True, text=True, timeout=400)
        if name and p.stdout:
            (log / name).write_text(p.stdout)
        if p.stderr:
            (log / f"{name}.stderr").write_text(p.stderr)
        if p.returncode:
            raise RuntimeError(f"{cmd!r}: {p.stderr or p.stdout}")
        return p.stdout

    run(None, "gofmt", "-w", "heap.go", "adapter.go")
    run("download.json", "go", "mod", "download", "-json", mod + "@" + version)
    run("verified.log", "go", "mod", "verify")
    run("tidy.diff", "go", "mod", "tidy", "-diff")
    graph = run("modules.log", "go", "list", "-m", "-mod=readonly", "all")
    locked = {mod: version}
    if key == "qbe":
        locked.update({"modernc.org/jit/qbe": "v0.7.0", "modernc.org/qbe": "v0.20.5"})
    if "=>" in graph or any(f"{m} {v}" not in graph.splitlines() for m, v in locked.items()):
        raise ValueError(f"consumer version mismatch: {graph}")
    origin = json.loads((log / "download.json").read_text()).get("Origin", {})
    if origin and origin.get("Hash") != revision:
        raise ValueError(f"unexpected module origin {origin}")
    if not plain:
        run("vendor.log", "go", "mod", "vendor")
        edits = probes.apply(work / "vendor", key)
        (log / "instrumented.json").write_text(json.dumps(edits, indent=2) + "\n")
    selector = "-mod=readonly" if plain else "-mod=vendor"
    deps = run("deps.log", "go", "list", "-deps", selector, "-tags=quickjs_jit", ".")
    bad = [
        p
        for p in deps.splitlines()
        if p in ("plugin", "runtime/cgo") or p.startswith(("cmd/compile", "cmd/link"))
    ]
    if bad:
        raise ValueError(f"forbidden dependencies {bad}")
    run("test.log", "go", "test", "-count=1", "-v", selector, *BASE, ".")
    run("vet.log", "go", "vet", selector, *BASE, ".")
    run("build.log", "go", "build", selector, *BASE, "-o", "resident", ".")
    info = run("version.log", "go", "version", "-m", "resident")
    if "CGO_ENABLED=0" not in info:
        raise ValueError(info)
    exe = work / "resident"
    (log / "sha256.txt").write_text(sha(exe) + "  resident\n")
    if minimal:
        try:
            build_minimal(work, log, key, run, tracer)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError):
            (log / "minimal-error.log").write_text(traceback.format_exc())
    return exe


def build_minimal(work, log, key, run, tracer):
    """Same source, input, invocation and flags. No vendor or probes here."""
    import supervise

    # minimal/add.wat. Section order: type, import, function, export, code.
    src = bytes.fromhex(
        "0061736d01000000 01060160017f017f 020b0103656e76036164640000 "
        "03020100 07050101660001 0a08010600200010000b"
    )
    (work / "add.wasm").write_bytes(src)
    srcdir = HERE / "minimal"
    folder = work / "minimal"
    folder.mkdir()
    shutil.copyfile(srcdir / "main.go", folder / "main.go")
    module = ENGINES[key][0] + ("/wasm" if key == "quick" else "")
    records = []
    for family in [key, "bare"] + (["I"] if key == "wazero" else []):
        template = srcdir / ("bare.go.in" if family == "bare" else "engine.go.in")
        (folder / "engine.go").write_text(template.read_text().replace("@ENGINE@", module))
        extra = []
        if family == "I":
            # Keep I's dependency versions. Normalize only the consumer's
            # module path and Go directive, so the build defaults also match.
            old = (HERE.parent / "interpreter/go.mod").read_text()
            (work / "interpreter.mod").write_text(
                "module example.org/wasmgc/residency\n\ngo 1.27.5\n\nrequire "
                + old.split("require ", 1)[1]
            )
            shutil.copy2(HERE.parent / "interpreter/go.sum", work / "interpreter.sum")
            run("fork-verified.log", "go", "mod", "verify", "-modfile=interpreter.mod")
            extra = ["-modfile=interpreter.mod"]
        for kind, flags in (("normal", []), ("stripped", ["-ldflags=-s -w"])):
            target = family + "-" + kind
            exe = work / target
            run(
                target + ".build",
                "go",
                "build",
                "-mod=readonly",
                *BASE,
                *extra,
                *flags,
                "-o",
                target,
                "./minimal",
            )
            info = run(target + ".version", "go", "version", "-m", target)
            if "CGO_ENABLED=0" not in info:
                raise ValueError(target)
            deps = run(
                target + ".deps",
                "go",
                "list",
                "-deps",
                "-mod=readonly",
                *extra,
                "-tags=quickjs_jit",
                "./minimal",
            )
            if any(
                p in ("runtime/cgo", "plugin") or p.startswith(("cmd/compile", "cmd/link"))
                for p in deps.splitlines()
            ):
                raise ValueError("unexpected dependency in " + target)
            checks = {}
            modes = {"quick": "ic", "wazero": "ic", "qbe": "c", "bare": "c", "I": "i"}[family]
            for mode in modes:
                cmd = [str(exe), "add.wasm", "4294967294", mode]
                trace = work / (target + "-" + mode + ".trace")
                if tracer:
                    cmd = [tracer, "-qq", "-f", "-o", str(trace), "-e", "trace=%process", *cmd]
                p = subprocess.run(
                    cmd,
                    cwd=work,
                    env=supervise.ENV,
                    timeout=supervise.WALL,
                    capture_output=True,
                    text=True,
                    preexec_fn=supervise.cap,
                )
                item = dict(argv=cmd, code=p.returncode, stdout=p.stdout, stderr=p.stderr)
                if tracer:
                    item["trace"] = trace.read_text()
                    item["processes"] = supervise.validate_trace(item["trace"])
                checks[mode] = item
                if p.returncode or p.stdout != "4294967295\n":
                    raise RuntimeError(item)
            records.append(
                dict(
                    family=family,
                    flags=kind,
                    bytes=exe.stat().st_size,
                    checks=checks,
                    sha=sha(exe),
                    input=sha(work / "add.wasm"),
                )
            )
    (log / "minimal.json").write_text(json.dumps(records, indent=2) + "\n")
