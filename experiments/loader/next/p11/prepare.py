"""P10's normal module and overlays, plus a symbol source selector."""

import json
import os
import re
import shutil
import subprocess as sp
from pathlib import Path

src = Path(__file__).resolve().parent
nextdir = Path(os.environ["NEXT"])
ten = nextdir / "work/ten"
w = nextdir / "work/eleven"
w.mkdir(exist_ok=True)
app = w / "app"
shutil.copytree(ten / "app", app, dirs_exist_ok=True)
overlay = json.loads((ten / "overlay.json").read_text())["Replace"]
sdk = Path(os.environ["GOROOT"]) / "src/cmd"
link = sdk / "labloader/link"


def replace(key, data):
    target = w / key.name
    target.write_text(data)
    sp.run(["gofmt", "-w", target], check=True)
    overlay[str(key)] = str(target)


def read(key):
    return Path(overlay[str(key)]).read_text()


# Limit the preflight list to this build's actual Go files.
req = set()
for sub in ["link", "obj"]:
    names = sp.check_output(
        [
            "go",
            "list",
            "-overlay",
            ten / "overlay.json",
            "-f",
            '{{join .GoFiles " "}}',
            "cmd/labloader/" + sub,
        ],
        cwd=app,
        text=True,
    )
    for name in names.split():
        s = read(sdk / "labloader" / sub / name)
        req.update(re.findall(r'get(?:Func|Var)Pointer\(symPtr,\s*"([^"]+)"', s))
assert {"runtime.lock", "runtime.firstmoduledata"} <= req
(w / "required.txt").write_text("\n".join(sorted(req)) + "\n")
s = read(link / "register.go")
s = s[: s.index("func RegSymbol(")] + s[s.index("func regSymbol(") :]
assert s.count("registerTypeAssertInterfaceSwitchCache(symPtr)") == 1
replace(link / "register.go", s.replace("registerTypeAssertInterfaceSwitchCache(symPtr)", ""))
replace(
    link / "p11.go",
    (src / "index.go.txt").read_text()
    + "\nvar requiredSymbols=[]string{"
    + ",".join(json.dumps(x) for x in sorted(req))
    + "}\n",
)
replace(
    sdk / "compile/jitlab/index.go",
    """package jitlab
import "cmd/labloader/link"
func Index(path string)error{return link.EmitIndex(path)}
func Stats(){link.PrintIndexStat()}
func IndexCheck()error{return link.RegSymbol(make(map[string]uintptr))}
""",
)
main = app / "main.go"
s = main.read_text().replace(
    "switch os.Args[1] {",
    'defer jitlab.Stats()\nswitch os.Args[1] {\ncase "index":must(jitlab.Index(os.Args[2]))\ncase "indexcheck":must(jitlab.IndexCheck())',
)
main.write_text(s)
sp.run(["gofmt", "-w", main], check=True)
(w / "overlay.json").write_text(json.dumps({"Replace": overlay}))
