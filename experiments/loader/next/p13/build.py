"""Identical noinline functions. Reuse each exact same archive across modules."""

import hashlib
import json
import os
import subprocess as sp
import sys
from pathlib import Path

src = Path(__file__).resolve().parent
w = Path(os.environ["NEXT"]) / "work/thirteen"
w.mkdir(parents=True, exist_ok=True)
sdk = Path(os.environ["GOROOT"]) / "src"
changes = {}


def add(k, s):
    p = w / k.replace("/", "-")
    p.write_text(s)
    sp.run(["gofmt", "-w", p], check=True)
    changes[str(sdk / k)] = str(p)


add(
    "runtime/lab13.go",
    """package runtime
//go:nosplit
func LabStack13()uintptr {g:=getg();return g.stack.hi-g.stack.lo}
""",
)
add(
    "cmd/labloader/link/lab13.go",
    """package link
import "unsafe"
func (m *CodeModule) LabBacking13()(int,int,bool){
    b:=m.module.pclntable
    base:=uintptr(unsafe.Pointer(&b[0]))
    start:=uintptr(m.dataBase)
    return len(b),m.pclntabLen,base>=start && base+uintptr(len(b))<=start+uintptr(len(m.dataByte))
}
""",
)
add("cmd/labscale/main.go", (src / "main.go.txt").read_text())
tag = sys.argv[1]
if tag == "bound":
    k = "cmd/labloader/link/ld.go"
    s = (sdk / k).read_text()
    marker = "b := entry / pcbucketsize"
    assert s.count(marker) == 1
    s = s.replace(marker, "if k==len(linker.Funcs)-1 {entry--} // exclusive maxpc\n" + marker)
    add(k, s)
else:
    assert tag == "original"
file = w / (tag + ".json")
file.write_text(json.dumps({"Replace": changes}))
sp.run(
    ["go", "build", "-pgo=off", "-overlay", file, "-o", w / tag, "cmd/labscale"],
    check=True,
    timeout=300,
)
if tag == "original":
    with (w / "archives.txt").open("w") as f:
        for width in [1, 16, 128, 512, 2048, 10000]:
            source = w / f"unit{width}.go"
            code = "package scale\n"
            for j in range(width):
                fn = f"F{j:04d}"
                code += f"//go:noinline\nfunc {fn}(n int,f func() int)int{{if n==0{{return f()}}; return {fn}(n-1,f)+1}}\n"
            source.write_text(code)
            target = w / f"unit{width}.a"
            sp.run(
                ["go", "tool", "compile", "-p", "dyn/scale", "-o", target, source],
                check=True,
                timeout=90,
            )
            raw = target.read_bytes()
            print(width, len(raw), hashlib.sha256(raw).hexdigest(), file=f)
