"""Rebuild the isolated P16 hosts, then run one bounded process per experiment."""

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import fixtures
import summarize

HERE = Path(__file__).resolve().parent
EXPERIMENTS = HERE.parents[1]
HISTORY = EXPERIMENTS / "loader/next/artifacts/p14"
INTERPRETER = HERE.parent / "interpreter"
START = "f5fe28dd422008bf2a535fdd05d874750181c35a51c9414bbe202f2c4a8a5e29"
PINS = {
    "github.com/tetratelabs/wazero": ("v1.12.0", "2ab480b55fa408d6b35df97fe32a60d08bd6e201"),
    "modernc.org/jit/wasm": ("v0.6.0", "ba35f51739f5b12e462ed8e5950e118d1fa30435"),
    "modernc.org/jit/qbe": ("v0.7.0", "da6d29e9650fbd3ea67deb444059d5118811a8bc"),
    "modernc.org/qbe": ("v0.20.5", "d0ba2b1d3cc1e5d23fdba446b39f2c8b8860d26f"),
}
GO_ENV = dict(CGO_ENABLED="0", GOENV="off", GOWORK="off", GOTOOLCHAIN="local",
              GOAMD64="v1", GOFLAGS="", GOEXPERIMENT="", GODEBUG="", GOMAXPROCS="4")
GUEST_ENV = {"PATH": "/nonexistent", "GOMAXPROCS": "4"}


def check(value, message):
    if not value:
        raise ValueError(message)


def metadata(path):
    data = path.read_bytes()
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")


def inputs(out, tmp):
    # Reuse P15-I's verified file reads and temporary P14 generator unmodified.
    spec = importlib.util.spec_from_file_location("p15_fixtures", INTERPRETER / "run.py")
    reference = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reference)
    cases, original, trap, nodes, explicit = reference.fixtures(tmp)
    reference.check_file(cases, "e55e3a3408c019a559b8ca3f1d40c2e3a3f192d5c0058814f917008e399ff0d8")
    lowered = EXPERIMENTS / "shadow-stack/lowered.wasm"
    reference.check_file(lowered, "bcb7ade29260de9b3b72438a9bf5c8bcd08faea76c901d8b4b9304ed1cbcccb9")
    linear = EXPERIMENTS / "syscall/wasm/limit.wasm"
    history = HISTORY / "linear.log"
    reference.check_file(history, "158f23724d93ed8992331ff557154818d97f36d1de80ce48d12e375c2b9437b4")
    header, *groups = history.read_text().split("\n== ")
    check(header.startswith("cmp repo=limit.wasm target=wasm bytes= 2086 sha256= "), "linear header")
    reference.check_file(linear, header.split()[-1])
    check(len(groups) == len({g.splitlines()[0] for g in groups}) == 8, "historical group count")
    for group in groups:
        check(header.split()[-1] in group and "PASS cases=1602 independent_instances=true" in group,
              f"P14 historical record changed: {group}")
    write_json(out / "history.json", {"linear": header, "groups": [g.splitlines()[0] for g in groups],
                                      "cases": (HISTORY / "cases.txt").read_text().strip(),
                                      "limit.wasm": fixtures.inspect_memory(linear.read_bytes()),
                                      "memory.wasm": fixtures.inspect_memory(fixtures.memory())})
    paths = [linear, original, trap, lowered, cases, nodes, explicit, HERE / "abi.json", history]
    for build in (fixtures.memory, fixtures.exchange, fixtures.wrap):
        path = out / "fixtures" / (build.__name__ + ".wasm")
        path.write_bytes(build())
        paths.append(path)
    write_json(out / "inputs.json", {p.name: metadata(p) for p in paths})
    return {p.name: p for p in paths}


class Lab:
    def __init__(self, out, tmp):
        self.out, self.tmp = out, tmp
        self.build_env = dict(os.environ, **GO_ENV)
        self.problems = []
        for sub in ("build", "logs", "trace", "fixtures"):
            (out / sub).mkdir()
        self.files = inputs(out, tmp)

    def command(self, name, args, *, guest=False, timeout=300):
        args = list(map(str, args))
        cwd = self.tmp if guest else HERE
        try:
            p = subprocess.run(args, cwd=cwd, env=GUEST_ENV if guest else self.build_env,
                               capture_output=True, timeout=timeout)
            stdout, stderr, status = p.stdout, p.stderr, p.returncode
        except subprocess.TimeoutExpired as err:
            stdout, stderr, status = err.stdout or b"", err.stderr or b"", "timeout"
        except OSError as err:
            stdout, stderr, status = b"", str(err).encode(), "unavailable"
        log = ("logs/" + name + ".jsonl") if guest else ("build/" + name + ".log")
        if len(stdout) > 64000 or name.endswith("-binary"):
            log += ".gz"
            (self.out / log).write_bytes(gzip.compress(stdout, mtime=0))
        elif stdout or guest:
            (self.out / log).write_bytes(stdout)
        if stderr:
            (self.out / (log + ".stderr")).write_bytes(stderr)
        row = dict(name=name, argv=args, cwd=str(cwd), limit_seconds=timeout, status=status,
                   stdout=log if stdout or guest else None, stderr=log + ".stderr" if stderr else None)
        with (self.out / "commands.jsonl").open("a") as fp:
            print(json.dumps(row), file=fp)
        if not guest:
            check(status == 0, f"{name} exited {status}: {stderr.decode(errors='replace')[:400]}")
            return stdout.decode()
        return row

    def prepare(self):
        version = self.command("go", ["go", "version"]).strip()
        check(version == "go version go1.27.5 linux/amd64", version)
        src = [*HERE.glob("*.go"), *HERE.glob("*.py"), *HERE.glob("bridge/*.go"),
               HERE / "go.mod", HERE / "go.sum", HERE / "abi.json"]
        write_json(self.out / "environment.json", {
            "start": START, "head": self.command("head", ["git", "rev-parse", "HEAD"]).strip(),
            "utc": datetime.now(timezone.utc).isoformat(), "kernel": platform.platform(),
            "python": sys.version, "go": version, "build_overrides": GO_ENV, "guest": GUEST_ENV,
            "offline": self.build_env.get("GOPROXY") == "off",
            "p14_generator": [sys.executable, "-B", str(self.tmp / "p14/cases.py")],
            "NEXT": str(self.tmp), "source": {str(p.relative_to(HERE)): metadata(p) for p in src},
        })
        self.command("go-env", ["go", "env", "GOOS", "GOARCH", "GOAMD64", "CGO_ENABLED",
                                "GOTOOLCHAIN", "GOWORK", "GOENV", "GOMOD"])
        check(not self.command("gofmt", ["gofmt", "-l", *sorted(p for p in src if p.suffix == ".go")]),
              "gofmt mismatch")

    def build(self, variant):
        qbe = variant == "qbe"
        options = ["-mod=readonly", *(["-tags=qbe"] if qbe else [])]
        pins = {}
        for path, (version, commit) in PINS.items():
            if path.startswith("modernc.") != qbe:
                continue
            info = json.loads(self.command("origin-" + path.replace("/", "-"),
                                           ["go", "mod", "download", "-json", path + "@" + version]))
            check(info["Version"] == version and info["Origin"]["Hash"] == commit, f"origin {path}")
            pins[path] = "dep\t" + path + "\t" + version + "\t" + info["Sum"]
        deps = set(self.command(variant + "-deps", ["go", "list", *options, "-deps", "."]).splitlines())
        blocked = {p for p in deps if p in {"plugin", "runtime/cgo", "cmd/compile", "cmd/link"}
                   or p.startswith(("cmd/compile/", "cmd/link/"))}
        check(not blocked, f"forbidden host dependencies {blocked}")
        check(("modernc.org/jit/wasm" in deps) == qbe and
              ("github.com/tetratelabs/wazero" in deps) != qbe, "unexpected engine dependency")
        self.command(variant + "-vet", ["go", "vet", *options, "./..."])
        self.command(variant + "-test", ["go", "test", *options, "-count=1", "-v", "./..."])
        host = self.tmp / variant
        self.command(variant + "-build", ["go", "build", "-trimpath", *options, "-o", host, "."])
        info = self.command(variant + "-binary", ["go", "version", "-m", host])
        for part in (*pins.values(), "go1.27.5", "GOARCH=amd64", "GOOS=linux", "GOAMD64=v1", "CGO_ENABLED=0"):
            check(part in info, f"{variant} missing {part}")
        check("=>" not in info, "replacement dependency in executable")
        write_json(self.out / "build" / (variant + "-sha.json"), metadata(host))
        return host

    def run_guest(self, host, mode, task, file, pages=0):
        name = f"{mode}-{task}-{Path(file).stem}" + (f"-{pages}" if pages else "")
        args = [host, "-mode", mode, "-task", task, "-input", self.files[file]]
        if pages:
            args += ["-pages", pages]
        if task in ("business", "dispatch"):
            args += ["-aux", self.files["cases.json"]]
        if task in ("bindings", "probe", "wrong-hash"):
            args += ["-aux", self.files["abi.json"]]
        trace = None
        if self.tracer:
            trace = "trace/" + name + ".log"
            args = [self.tracer, "-f", "-qq", "-s", "1024", "-e", "trace=%process",
                    "-o", self.out / trace, *args]
        cmd = self.command(name, args, guest=True, timeout=30)
        trial = dict(mode=mode, task=task, file=file, pages=pages, trace=trace, **cmd)
        with (self.out / "trials.jsonl").open("a") as fp:
            print(json.dumps(trial), file=fp)

    def attempt(self, label, operation):
        try:
            return operation()
        except (OSError, ValueError, RuntimeError, KeyError) as err:
            self.problems.append(f"{label}: {err}")
            print(self.problems[-1], file=sys.stderr, flush=True)

    def check_tracer(self):
        self.command("strace", ["strace", "--version"])
        tracer = Path(shutil.which("strace")).resolve()
        self.command("ptrace", [tracer, "-f", "-qq", "-e", "trace=%process", "/usr/bin/true"])
        return tracer

    def run(self):
        self.prepare()
        self.attempt("V8", lambda: self.command("v8", ["node", INTERPRETER / "reference.mjs",
                     self.files["nodes.wasm"], self.files["explicit-rec.wasm"]], timeout=30))
        self.tracer = self.attempt("strace", self.check_tracer)
        self.attempt("modules", lambda: self.command("modules", ["go", "list", "-mod=readonly", "-m", "all"]))
        self.attempt("graph", lambda: self.command("graph", ["go", "mod", "graph"]))
        self.attempt("tidy", lambda: self.command("tidy", ["go", "mod", "tidy", "-diff"]))
        for variant in ("official", "qbe"):
            host = self.attempt(variant, lambda: self.build(variant))
            if not host:
                continue
            if variant == "official":
                for pages in (0, 256):
                    self.run_guest(host, "W-C", "business", "limit.wasm", pages)
                    self.run_guest(host, "W-C", "memory", "memory.wasm", pages)
                self.run_guest(host, "W-C", "dispatch", "limit.wasm")
            else:
                for file in ("original.wasm", "trap.wasm"):
                    self.run_guest(host, "L-Q", "raw", file)
            for mode in (["L-Q"] if variant == "qbe" else ["L-I", "L-C"]):
                for task in ("probe", "bindings", "wrong-hash"):
                    self.run_guest(host, mode, task, "lowered.wasm")
                for task in ("roundtrip", "strict", "wrong-low"):
                    self.run_guest(host, mode, task, "exchange.wasm")
                self.run_guest(host, mode, "wrap", "wrap.wasm")
        self.attempt("verify", lambda: self.command("verify", ["go", "mod", "verify"]))
        write_json(self.out / "problems.json", self.problems)
        return summarize.report(self.out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new absolute records directory")
    out = parser.parse_args().out
    if not out.is_absolute() or out.exists():
        parser.error("--out must be an absolute path that does not exist")
    out.mkdir(parents=True)
    with TemporaryDirectory(prefix="p16-") as directory:
        return Lab(out, Path(directory).resolve()).run()


if __name__ == "__main__":
    sys.exit(main())
