"""Build the exact baseline Go engines, plus the Wago revision used by Starshine."""

import os
import shutil
import subprocess as sp
from pathlib import Path

w = Path(os.environ["NEXT"]) / "work/fourteen"
lab = Path(os.environ["LAB"])
d = Path(__file__).resolve().parent
for name in ("wgc", "quick", "wazero", "wago"):
    p = w / name
    p.mkdir(exist_ok=True)
    s = (d / "probe.go.txt").read_text()
    if name == "wago":
        (p / "go.mod").write_text(
            "module example.org/limitprobe\n\ngo 1.27.0\n\nrequire github.com/wago-org/wago v0.0.0-20261012010521-ef57364b9948\n\nrequire golang.org/x/sys v0.30.0 // indirect\n"
        )
        shutil.copyfile(d / "wago.sum", p / "go.sum")
        s = s.replace("// ENGINE IMPORTS", 'wasm "github.com/wago-org/wago";"errors"').replace(
            "/*ENGINE*/", (d / "wago.go.txt").read_text()
        )
        s = s.replace(
            "/*NATIVE*/",
            """c:=mod.Compiled()
        fmt.Printf("code_bytes=%d roots=%+v\\n",c.CodeSize(),c.GCNativeRootAdmission())
        check(c.CodeSize()>0,"no native code")""",
        )
    else:
        old = lab / "work/community" / name
        (p / "go.mod").write_text(
            (old / "go.mod").read_text().replace("../../../src/", str(lab / "src") + "/")
        )
        shutil.copyfile(old / "go.sum", p / "go.sum")
        imp = (
            "github.com/go-quickjs/go-quickjs/wasm"
            if name == "quick"
            else "github.com/tetratelabs/wazero"
        )
        extra = ""
        s = s.replace("/*ENGINE*/", (d / "wazero.go.txt").read_text())
        if name == "wgc":
            extra = '"MOD/api";"MOD/experimental"'
            s = s.replace(
                "/*FEATURES*/",
                "cfg=cfg.WithCoreFeatures(api.CoreFeaturesV2|experimental.CoreFeaturesGC)",
            )
        if name == "quick":
            extra = '"MOD/internal/engine"'
            s = s.replace(
                "/*STATS*/",
                """st:=engine.ReadJITStats()
            fmt.Printf("jit stage=%s available=%v compiled=%d optimized=%d interpreted=%d instr_exits=%d osr=%d refused=%v\\n",stage,engine.JITAvailable(),st.Compiled,st.Optimized,st.Interpreted,st.InstrExits,st.OSR,st.Refused)""",
            )
        s = s.replace("// ENGINE IMPORTS", 'wasm "MOD"\n' + extra).replace("MOD", imp)
    if name == "wago":
        # See that revision's src/wago/spectest_exec_test.go:2389 and 2457.
        s = s.replace(
            "/*TRAPCHECK*/",
            """var te *wasm.TrapError
                check(errors.As(err,&te) && te.Code==wasm.TrapBuiltin,"unexpected trap class "+reason)
                fmt.Println("typed=TrapBuiltin specific_bounds_message=",strings.Contains(reason,"bound"))""",
        )
    else:
        s = s.replace(
            "/*TRAPCHECK*/",
            'check(strings.Contains(strings.ToLower(reason),"out of bounds"),"unexpected trap "+reason)',
        )
    (p / "main.go").write_text(s)
    sp.run(["gofmt", "-w", "main.go"], cwd=p, check=True)
    args = ["go", "build", "-mod=readonly" if name == "wago" else "-mod=mod"] + (
        ["-tags=quickjs_jit"] if name == "quick" else []
    )
    sp.run(args + ["-o", "probe", "."], cwd=p, check=True, timeout=300)
    print("built", name, flush=True)
    if name == "wago":
        checksum = (p / "go.sum").read_text()
        assert "h1:d+n3BY8vBha6uVRifOOovVcvQKtzISj6AX53s1LvRD8=" in checksum
        (d.parent / "artifacts/p14/wago.sum").write_text(checksum)
