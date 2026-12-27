import os
import subprocess as sp
from pathlib import Path

D = Path(__file__).resolve().parent
B = D.parent
src = B / "src"
fixtures = src / "target/experiments/compiler/fixtures"
dest = B / "work/community"
dest.mkdir(exist_ok=True)
print("CGO_ENABLED", os.getenv("CGO_ENABLED"), flush=True)
for key in ["wazero", "wgc", "quick"]:
    path = dest / key
    path.mkdir(exist_ok=True)
    quick = key == "quick"
    mod = "github.com/go-quickjs/go-quickjs" if quick else "github.com/tetratelabs/wazero"
    imp = mod + "/wasm" if quick else mod
    # External test module. The quickjs package prefix permits observation of its own JIT counters.
    (path / "go.mod").write_text(
        f"module {imp}/loaderprobe\n\ngo 1.27.0\nrequire {mod} v0.0.0\nreplace {mod} => ../../../src/{key}\n"
    )
    s = (D / "community.txt").read_text()
    if quick:
        s = (
            s.replace("/*SPECIAL*/", '"MOD/internal/engine"')
            .replace("/*PRE*/", "prev:=engine.ReadJITStats()")
            .replace(
                "/*POST*/",
                """stats:=engine.ReadJITStats()
        fmt.Printf("JIT enabledBuild=%v compiledDelta=%d interpretedDelta=%d instructionExitsDelta=%d refusedCumulative=%v\\n",engine.JITAvailable(),stats.Compiled-prev.Compiled,stats.Interpreted-prev.Interpreted,stats.InstrExits-prev.InstrExits,stats.Refused)""",
            )
        )
    elif key == "wgc":
        s = s.replace("/*SPECIAL*/", '"MOD/experimental"').replace(
            "/*FEATURES*/",
            "cfg=cfg.WithCoreFeatures(api.CoreFeaturesV2|experimental.CoreFeaturesGC)",
        )
    (path / "main.go").write_text(s.replace("MOD", imp))
    sp.run(["gofmt", "-w", "main.go"], cwd=path, check=True)
    print("BUILD", key, flush=True)
    cmd = (
        ["go", "build", "-mod=mod"]
        + (["-tags=quickjs_jit"] if quick else [])
        + ["-o", "probe", "."]
    )
    r = sp.run(cmd, cwd=path, timeout=240)
    r.check_returncode()
    for mode in ["interpreter", "compiler"]:
        print("RUN", key, mode, flush=True)
        res = sp.run(
            ["timeout", "-k", "2s", "30s", "./probe", mode, fixtures], capture_output=True, cwd=path
        )
        (B / f"logs/p7-community-{key}-{mode}.log").write_bytes(res.stdout + res.stderr)
        print(
            "exit",
            res.returncode,
            "passes",
            res.stdout.count(b"PASS "),
            "rejects",
            res.stdout.count(b"reject="),
            res.stderr[:200],
            flush=True,
        )
        res.check_returncode()
