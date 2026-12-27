"""Build-only overlays for stock go. No copy or mutation of the SDK."""

import hashlib
import json
import os
import shutil
import subprocess as sp
from collections import Counter
from pathlib import Path

src = Path(__file__).resolve().parent
lab = Path(os.environ["LAB"])
out = Path(os.environ["NEXT"]) / "work/ten"
app = out / "app"
app.mkdir(parents=True, exist_ok=True)
sdk = lab / "tools/go/src/cmd"
patched = lab / "tools/go-lab/src/cmd"
cc = patched / "compile"
assert Path(os.environ["GOROOT"]) / "src/cmd" == sdk


def write_go(path, data):
    path.write_text(data)
    sp.run(["gofmt", "-w", path], check=True)


def write_lib(k, data):
    target = out / k
    write_go(
        target,
        data.replace("package main\n", "package jitlab\n", 1).replace("Compile(", "compileGuest("),
    )
    files["compile/jitlab/" + k] = target


files = {}
(app / "go.mod").write_text("module example.org/normalapp\n\ngo 1.27.5\n")
write_go(app / "main.go", (src / "app.go.txt").read_text())
for label in "ABC":
    shutil.copyfile(cc / (label + ".wasm"), app / (label + ".wasm"))
for sub in ("compile/internal", "internal/bio", "internal/objabi", "labloader"):
    for p in sorted((patched / sub).rglob("*")):
        if p.suffix not in {".go", ".s"} or p.name.endswith("_test.go"):
            continue
        if p.name == "empty_asm.s" and p.stat().st_size == 0:
            continue
        k = str(p.relative_to(patched))
        orig = sdk / k
        if not orig.exists() or orig.read_bytes() != p.read_bytes():
            files[k] = p
# Overlay-only virtual files cannot depend on an on-disk GOROOT fixture directory.
adapter = (cc / "main.go").read_text().replace('_ "embed"', "")
for key, k in zip(
    ["labStub", "aBytes", "bBytes", "cBytes"], ["labstub.txt", "A.wasm", "B.wasm", "C.wasm"]
):
    raw = (cc / k).read_bytes()
    old = f"//go:embed {k}\nvar {key} []byte"
    assert adapter.count(old) == 1
    adapter = adapter.replace(old, "var " + key + "=[]byte{" + ",".join(map(str, raw)) + "}")
write_lib("adapter.go", adapter)
write_lib("sweep.go", (cc / "host.go").read_text().split("func main()")[0])
# The P10 engine uses the P7 fail-stop path. It has no publisher or P6 harness.
six = (cc / "host6.go").read_text()
quota = six[six.index("const maxVersions") : six.index("type dispatch")]
rss = six[six.index("func rss()") : six.index("func (p *publisher) snap")]
write_lib(
    "accounting.go",
    'package jitlab\nimport("errors";"fmt";"os";"strings";. "cmd/labloader/common")\n'
    + quota
    + rss,
)
write_lib("host.go", (cc / "host7.go").read_text())
write_lib("api.go", (src / "api.go.txt").read_text())
overlay = {str(sdk / k): str(v) for k, v in files.items()}
(out / "overlay.json").write_text(json.dumps({"Replace": overlay}))
classes = Counter()
with (out / "inventory.txt").open("w") as f:
    for k, v in sorted(files.items()):
        group = (
            "modified"
            if (sdk / k).exists()
            else ("facade" if k.startswith("compile/jitlab") else "loader")
        )
        classes[group] += 1
        print(group, "cmd/" + k, hashlib.sha256(v.read_bytes()).hexdigest(), file=f)
print("overlay", dict(classes))
