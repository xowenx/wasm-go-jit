"""Replay the direct WasmGC experiments. All output goes to a fresh directory."""

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import subprocess as sp
import sys
from tempfile import TemporaryDirectory

from instrument import HERE, MOD, REV, VERSION, prepare

BASE = "f5fe28dd422008bf2a535fdd05d874750181c35a51c9414bbe202f2c4a8a5e29"
I = HERE.parent / "interpreter"
P14 = HERE.parents[1] / "loader/next/p14"
SUM = "h1:RNbb899iLfuu00X60jqvuaUW8KXEW5FH0KqkuzAIRgY="
TESTS = ["TestJITReferences", "TestJITSameWorkWhileMarking", "TestJITReferencesUnderCollection"]
PKG = "./wasm/internal/engine"
HOST = {"GOMAXPROCS": "4", "PATH": "/nonexistent"}
BUILD = dict(os.environ, CGO_ENABLED="0", GOENV="off", GOWORK="off", GOAMD64="v1",
             GOFLAGS="", GOTOOLCHAIN="local", GOMAXPROCS="4")
for key in list(BUILD):
    if key.startswith(("WASM_", "QUICKJS_")) or key in {"GODEBUG", "GOEXPERIMENT", "GOGC"}:
        del BUILD[key]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


class Run:
    def __init__(self, out, tmp):
        self.out, self.tmp, self.failures = out, tmp, {}
        self.tracer = shutil.which("strace")
        for name in ("build", "raw", "trace", "v8", "upstream"):
            (out / name).mkdir()

    def check(self, label, fn, *args):
        try:
            fn(*args)
        except (Exception, SystemExit) as exc:
            self.failures[label] = str(exc)
            print("FAIL", label, exc, file=sys.stderr, flush=True)
        else:
            print("OK", label, flush=True)

    def cmd(self, *argv, cwd=HERE, env=BUILD, log=None, expected=0, timeout=300):
        args = list(map(str, argv))
        detail = {"cwd": str(cwd), "argv": args, "log": log, "timeout": timeout,
                  "env": "build" if env is BUILD else env, "expected": expected}
        try:
            p = sp.run(args, cwd=cwd, env=env, timeout=timeout, stdin=sp.DEVNULL,
                       stdout=sp.PIPE, stderr=sp.PIPE)
            data, error, rc = p.stdout, p.stderr, p.returncode
        except sp.TimeoutExpired as exc:
            data, error, rc = exc.output or b"", exc.stderr or b"", "timeout"
        with (self.out / "commands.jsonl").open("a") as f:
            print(json.dumps(dict(detail, rc=rc)), file=f)
        if log:
            path = self.out / log
            path.write_bytes(gzip.compress(data, mtime=0) if log.endswith(".gz") else data)
            if error:
                path.with_name(path.name + ".stderr").write_bytes(error)
        elif error:
            with (self.out / "build/stderr.log").open("ab") as f:
                f.write(error)
        require(rc == expected, f"{log or args}: status {rc}, {(error or data)[-500:]!r}")
        return data.decode()

    def setup(self):
        version = self.cmd("go", "version").strip()
        require(version == "go version go1.27.5 linux/amd64", version)
        head = self.cmd("git", "rev-parse", "HEAD").strip()
        source_hashes = {
            str(p.relative_to(HERE)): digest(p)
            for pattern in ("*.go", "*.py", "*.mjs", "go.mod", "go.sum", "cmd/*/*.go", "diagnostic/*.txt")
            for p in sorted(HERE.glob(pattern))
        }
        save(self.out / "build/source.json", source_hashes)
        if self.tracer:
            self.cmd(self.tracer, "-V", log="build/strace.version")
        info = dict(baseline=BASE, head=head, time=datetime.now(timezone.utc).isoformat(),
                    go=version, python=platform.python_version(), system=platform.platform(),
                    guest=HOST, revision=REV, go_module=MOD, version=VERSION)
        save(self.out / "environment.json", info)
        self.cmd("go", "env", "-json", "GOOS", "GOARCH", "GOTOOLCHAIN", "CGO_ENABLED",
                 "GOAMD64", "GOVERSION", "GOFLAGS", "GOWORK", log="build/go-env.json")
        self.cmd("go", "mod", "download", MOD, "golang.org/x/sys")
        d = json.loads(self.cmd("go", "mod", "download", "-json", MOD, log="build/go-module.json"))
        meta = json.loads(Path(d["Info"]).read_bytes())
        save(self.out / "build/module.info", meta)
        require(d["Version"] == VERSION and d["Sum"] == SUM,
                "unexpected module version or sum")
        if "Origin" in meta:
            require(meta["Origin"]["Hash"] == REV, "module VCS hash mismatch")
        self.cmd("go", "mod", "verify", log="build/verify.log")
        self.cmd("go", "mod", "tidy", "-diff")
        self.cmd("go", "list", "-mod=readonly", "-m", "all", log="build/modules.log")
        self.source = Path(d["Dir"])
        self.diag = self.tmp / "diag"
        prepare(self.source, self.diag, HERE / "go.mod", roots=True)
        save(self.out / "build/overlay.json", {
            str(Path(k).relative_to(self.diag / "quick")): digest(Path(v))
            for k, v in json.loads((self.diag / "overlay.json").read_text())["Replace"].items()
        })
        self.inputs()

    def inputs(self):
        # Reuse all input hash, generation and summary checks from P15-I.
        model, orig, trap, nodes, rec = runpy.run_path(str(I / "run.py"))["fixtures"](self.tmp)
        self.files = {"original": orig, "trap": trap, "nodes": nodes, "explicit": rec,
                      "dense": HERE.parent / "lab/fixtures/dense.wasm"}
        require(digest(self.files["dense"]) == "54722a06c282f91f2cad53890b2a4acd2eca24397f65fa2e7b023ca7debdeffe",
                "unexpected dense input")
        self.cmd("go", "run", "-mod=readonly", "./cmd/fixtures", self.tmp)
        for name in ("cold", "objects", "small", "startfail"):
            src = HERE / "fixtures" / (name + ".wasm")
            require(src.read_bytes() == (self.tmp / src.name).read_bytes(), f"WAT mismatch {name}")
            self.files[name] = src
        save(self.out / "inputs.json", {k: {"sha256": digest(p), "bytes": p.stat().st_size}
                                        for k, p in dict(self.files, cases=model).items()})
        require(digest(model) == "e55e3a3408c019a559b8ca3f1d40c2e3a3f192d5c0058814f917008e399ff0d8",
                "P14 case bytes changed")
        self.model = model
        self.wrong = self.tmp / "wrong.json"
        plan = json.loads(model.read_bytes())
        plan["cases"][0]["want"] += 1
        save(self.wrong, plan)
        for file in (orig, trap, model):
            shutil.copyfile(file, self.tmp / file.name)

    def build(self, name):
        tags = "quickjs_jit"
        flags = ["-mod=readonly"]
        if name == "diag":
            tags += ",p15trace"
            flags += [f"-overlay={self.diag}/overlay.json", f"-modfile={self.diag}/diag.mod"]
        flags += ["-tags=" + tags]
        pkgs = self.cmd("go", "list", *flags, "-deps", ".", log=f"build/{name}.deps").splitlines()
        unwanted = [p for p in pkgs if p in ("plugin", "runtime/cgo") or
                    p.startswith(("cmd/link", "cmd/compile"))]
        require(not unwanted and MOD + "/wasm" in pkgs, f"unexpected dependencies: {unwanted}")
        self.cmd("go", "vet", *flags, "./...")
        host = self.tmp / name if name == "plain" else self.tmp / "diagnostic"
        self.cmd("go", "build", "-trimpath", *flags, "-o", host, ".")
        desc = json.loads(self.cmd("go", "version", "-m", "-json", host, log=f"build/{name}.version.json"))
        settings = {item["Key"]: item["Value"] for item in desc["Settings"]}
        dep, = (d for d in desc["Deps"] if d["Path"] == MOD)
        require(desc["GoVersion"] == "go1.27.5" and settings["CGO_ENABLED"] == "0" and
                settings["-tags"] == tags and settings["GOOS"] == "linux" and
                settings["GOARCH"] == "amd64" and dep["Version"] == VERSION, desc)
        if name == "diag":
            require(dep["Replace"]["Path"] == str(self.diag / "quick"), dep)
        else:
            require(dep["Sum"] == SUM and "Replace" not in dep, dep)
        save(self.out / f"build/{name}.json", {"bytes": host.stat().st_size, "sha256": digest(host)})
        self.hosts[name] = host

    def upstream(self):
        # This copy has no build overlay. A second test binary run confirms the
        # child process and its gccheckmark environment, separately from the host.
        cwd = self.diag / "quick"
        log = self.cmd("go", "test", "-count=1", "-v", "-tags=quickjs_jit", PKG, "-run",
                       "^(" + "|".join(TESTS) + ")$", cwd=cwd, log="upstream/tests.log")
        for name in TESTS:
            require(f"--- PASS: {name} (" in log, f"{name} failed or skipped")
        require("--- SKIP:" not in log and log.count("--- PASS: TestJITSameWorkWhileMarking/") == 8,
                "missing or skipped marking paths")
        require(self.tracer, "strace unavailable for gccheckmark child")
        testbin = self.tmp / "engine.test"
        self.cmd("go", "test", "-c", "-o", testbin, "-tags=quickjs_jit", PKG, cwd=cwd)
        trace = self.out / "upstream/child.strace"
        self.cmd(self.tracer, "-v", "-s", "512", "-f", "-qq", "-e", "trace=execve,execveat",
                 "-o", trace, testbin, "-test.run=^TestJITReferencesUnderCollection$", "-test.v",
                 "-test.count=1", env=HOST, cwd=cwd, log="upstream/child.log")
        require(any("QUICKJS_WASM_GCCHECK_CHILD=1" in s and "GODEBUG=gccheckmark=1" in s
                    for s in trace.read_text().splitlines()), "missing gccheckmark child")

    def v8(self):
        for name in ("original", "trap"):
            self.check("v8-" + name, self.cmd_v8, name, "node", "--expose-gc",
                       P14 / "v8.mjs", name, "check")
        self.check("v8-nodes", self.cmd_v8, "nodes", "node", I / "reference.mjs",
                   self.files["nodes"], self.files["explicit"])
        self.check("v8-extra", self.cmd_v8, "extra", "node", HERE / "reference.mjs",
                   *(self.files[k] for k in ("dense", "objects", "cold", "small", "startfail")))

    def cmd_v8(self, name, *args):
        self.cmd(*args, cwd=self.tmp, log=f"v8/{name}.log", timeout=45)

    def cases(self, mode):
        yield "original", "business", "original", ["-cases", self.model]
        yield "trap", "business", "trap", ["-cases", self.model, "-bounds"]
        for key in ("nodes", "explicit"):
            yield key, "nodes", key, []
        yield "dense", "dense", "dense", []
        yield "pressure", "dense", "dense", []
        yield "startfail", "start", "startfail", []
        yield "objects", "objects", "objects", []
        yield "objects-limit", "objects", "objects", ["-object-bytes", "65536"]
        yield "small", "small", "small", []
        for n in ("383", "384"):
            yield "small-" + n, "small", "small", ["-object-bytes", n]
        yield "small-jit", "small", "small", ["-code-bytes", "256"]
        yield "cold", "code", "cold", []
        for n in ("4096", "256"):
            yield "cold-" + n, "code", "cold", ["-code-bytes", n]
        if mode == "J-C":
            yield "exits", "exits", "original", ["-cases", self.model]
            yield "osr", "osr", "original", []
            yield "tiers", "tiers", "original", []
            yield "tiers-limit", "tiers", "original", ["-code-bytes", "4096"]
        yield "wrong", "business", "original", ["-cases", self.wrong]

    def guest(self, label, binary, mode, case, suite, src, args):
        argv = [self.hosts[binary], "-mode", mode, "-suite", suite, "-wasm", self.files[src], *args]
        env = HOST.copy()
        if case == "exits":
            env["WASM_JIT_EXITS"] = "all"
        if case == "osr":
            env["WASM_JIT"] = "osr"
        if case == "pressure":
            env["GOGC"] = "10"
        if suite == "tiers":
            env["GOMAXPROCS"] = "1"
        traced = case in {"original", "trap", "nodes", "explicit"}
        path = self.out / "trace" / (label + ".strace")
        if traced and self.tracer:
            argv = [self.tracer, "-f", "-qq", "-s", "512", "-e", "trace=%process",
                    "-o", path, *argv]
        log = self.cmd(*argv, env=env, cwd=self.tmp, expected=int(case == "wrong"),
                       log=f"raw/{label}.jsonl.gz", timeout=45)
        end = json.loads(log.splitlines()[-1])
        if case == "wrong":
            require(end["event"] == "failure" and end["stage"] == "case 0 instance 0 used", end)
        else:
            require(end["event"] == "end", end)
        if traced and self.tracer:
            runpy.run_path(str(I / "run.py"))["check_trace"](path)

    def summary_tests(self):
        self.cmd(sys.executable, "-B", "test_results.py", log="build/summary-tests.log")

    def execute(self):
        self.setup()
        self.hosts = {}
        for name in ("plain", "diag"):
            self.check("build-" + name, self.build, name)
        self.check("upstream", self.upstream)
        self.v8()
        self.check("summary-tests", self.summary_tests)
        if not self.tracer:
            self.failures["trace"] = "strace unavailable"
        for binary in self.hosts:
            for mode in ("J-I", "J-C"):
                for case, suite, src, args in self.cases(mode):
                    label = f"{binary}-{mode}-{case}"
                    self.check(label, self.guest, label, binary, mode, case, suite, src, args)
        save(self.out / "failures.json", self.failures)
        from results import summarize
        summarize(self.out)
        if self.failures:
            raise SystemExit(f"{len(self.failures)} failures, see {self.out}/failures.json")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    if not args.out.is_absolute() or args.out.exists():
        p.error("--out must be a fresh absolute path")
    args.out.mkdir(parents=True)
    with TemporaryDirectory(prefix="p15-j-") as tmp:
        Run(args.out, Path(tmp).resolve()).execute()


if __name__ == "__main__":
    main()
