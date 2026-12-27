"""Produce isolated, pinned consumer modules from one set of host source templates."""

import argparse
import json
import os
import shutil
import subprocess as sp
import sys
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent
IMPORT = dict(
    i="github.com/tetratelabs/wazero",
    w="github.com/tetratelabs/wazero",
    q="modernc.org/jit/wasm",
    j="github.com/go-quickjs/go-quickjs/wasm",
)
PINS = {
    "i": {"github.com/achille-roussel/wazero": "v0.0.0-20260609123901-d50c79c09032"},
    "j": {"github.com/go-quickjs/go-quickjs": "v0.49.4-0.20261226130247-2bbdfa8fe13f"},
    "w": {"github.com/tetratelabs/wazero": "v1.12.0"},
    "q": {
        "modernc.org/jit/wasm": "v0.6.0",
        "modernc.org/jit/qbe": "v0.7.0",
        "modernc.org/qbe": "v0.20.5",
    },
}


def build(work, key, logs, refresh=False):
    assert key in ("w", "i", "q", "j", "jd")
    kind = key[0]
    work, logs = work.resolve(), logs.resolve()
    src = ROOT / "host"
    target = work / "src" / key
    target.mkdir(parents=True)
    logs.mkdir(parents=True, exist_ok=True)
    binary = work / "bin" / key
    binary.parent.mkdir(exist_ok=True, parents=True)
    env = dict(
        os.environ,
        CGO_ENABLED="0",
        GOWORK="off",
        GOENV="off",
        GOAMD64="v1",
        GOFLAGS="",
        GOEXPERIMENT="",
        GOTOOLCHAIN="local",
        GOMAXPROCS="4",
    )
    for name in ("go.mod", "go.sum"):
        shutil.copyfile(src / kind / name, target / name)
    extra = list((src / "lower").glob("*.go.txt")) if kind in "wq" else []
    for f in [*src.glob("*.go.txt"), *(src / kind).glob("*.go.txt"), *extra]:
        text = f.read_text().replace("lab.local/backend", IMPORT[kind])
        if key == "jd":
            text = text.replace("// ADD_DISPATCH_OBSERVER", 'row["dispatch"]=engine.P15Trace()')
        (target / f.stem).write_text(text)
    log = logs / (key + ".build.log")

    def run(*cmd):
        p = sp.run(
            [str(s) for s in cmd], cwd=target, env=env, text=True, capture_output=True, timeout=360
        )
        out = "$ " + " ".join(map(str, cmd)) + "\n" + p.stdout + p.stderr
        out = "\n".join(x.rstrip() for x in out.split("\n"))
        with log.open("a") as f:
            f.write(
                out.replace(str(work), "$WORK")
                .replace(str(ROOT), "$LAB")
                .replace(str(ROOT.parent) + "/direct", "$DIRECT")
            )
        if p.returncode:
            raise RuntimeError(out[-2400:])
        return p.stdout.strip()

    assert run("go", "version") == "go version go1.27.5 linux/amd64"
    flags = ["-mod=readonly", "-trimpath"]
    if kind == "j":
        flags += ["-tags=quickjs_jit" if key == "j" else "-tags=quickjs_jit,p15trace"]
    if (src / kind / "go.mod").read_text().find("lab.local/wasmgc ") >= 0:
        run("go", "mod", "edit", "-replace=lab.local/wasmgc=" + str(ROOT))
    if refresh:
        run("go", "mod", "tidy")
        for name in ("go.mod", "go.sum"):
            (src / kind / name).write_text((target / name).read_text().replace(str(ROOT), "../.."))
    run("go", "mod", "verify")
    graph = run("go", "list", "-mod=readonly", "-m", "all")
    for dep, version in PINS[kind].items():
        assert any((dep + " " + version) in line for line in graph.splitlines()), (dep, version)
    if key == "jd":
        quick = run(
            "go", "list", "-mod=readonly", "-m", "-f", "{{.Dir}}", "github.com/go-quickjs/go-quickjs"
        )
        d = work / "dispatch"
        run(
            sys.executable,
            "-B",
            ROOT.parent / "direct/instrument.py",
            quick,
            d,
            "--modfile",
            target / "go.mod",
        )
        # Resolve host and direct call exits separately in the P20/P21 probe.
        # The original P15 diagnostic and all timed binaries are unchanged.
        probe = d / "p15dispatch.go"
        source = probe.read_text()
        assert source.count("Instr, Other") == 1 and source.count("case wjit.ExitReturn:") == 1
        probe.write_text(
            source.replace("Instr, Other", "Instr, Call, Other").replace(
                "case wjit.ExitReturn:", "case wjit.ExitCall:\n\t\tn.Call++\n\tcase wjit.ExitReturn:"
            )
        )
        flags.extend(["-overlay=" + str(d / "overlay.json"), "-modfile=" + str(d / "diag.mod")])
    deps = run("go", "list", *flags, "-deps", ".").splitlines()
    assert not [
        k
        for k in deps
        if k in {"plugin", "runtime/cgo", "cmd/compile", "cmd/link"}
        or k.startswith(("cmd/compile/", "cmd/link/"))
    ]
    run("go", "vet", *flags, "./...")
    run("go", "build", *flags, "-o", binary, ".")
    info = run("go", "version", "-m", binary)
    assert "CGO_ENABLED=0" in info
    for dep, version in PINS[kind].items():
        assert dep + "\t" + version in info, (dep, version)
    record = {
        "binary": key,
        "bytes": binary.stat().st_size,
        "sha256": sha256(binary.read_bytes()).hexdigest(),
        "dependencies": len(deps),
        "pins": PINS[kind],
        "diagnostic": key == "jd",
    }
    (logs / (key + ".json")).write_text(json.dumps(record, indent=2) + "\n")
    print(key, record["bytes"], record["sha256"], flush=True)
    return binary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path)
    p.add_argument("keys", nargs="+")
    opts = p.parse_args()
    for k in opts.keys:
        build(opts.work, k, opts.work / "build")
