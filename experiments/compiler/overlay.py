"""Use the installed toolchain's sources, leaving GOROOT untouched."""
import json
import pathlib
import subprocess
import sys

here = pathlib.Path(__file__).resolve().parent
frontend = pathlib.Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else here / "frontend.go.txt"
out = pathlib.Path(sys.argv[1]).resolve()
out.mkdir(exist_ok=True, parents=True)
root = pathlib.Path(subprocess.check_output(["go", "env", "GOROOT"], text=True).strip())
src = root / "src/cmd/compile/internal/noder/unified.go"
text = src.read_text()
old = "\tr.pkgInit(types.LocalPkg, target)\n"
if text.count(old) != 1:
    raise RuntimeError("Unexpected Go compiler source layout")
hook = """
	if p := os.Getenv("WASM_IR_PATH"); p != "" {
		wasmIR(p)
	}
"""
tmp = out / "unified.go"
text = text.replace("import (", 'import (\n\t"bytes"\n\t"os"', 1)
tmp.write_text(text.replace(old, old + hook) + "\n" + (here / "cursor.go.txt").read_text() + "\n" + frontend.read_text())
(out / "overlay.json").write_text(json.dumps({"Replace": {str(src): str(tmp)}}))
# These additional changes apply only when building the in-process compiler.
# Reset the mutable state touched by these fixtures, including type queues.
reflect_src = root / "src/cmd/compile/internal/reflectdata/reflect.go"
reflect_tmp = out / "reflect.go"
reflect_tmp.write_text(reflect_src.read_text() + """
func ResetForLab() {
	clear(signatset)
	signatslice = nil
	clear(gcsymset)
	dnameCount = 0
	ZeroSize = 0
}
""")
entrypoint = root / "src/cmd/compile/main.go"
static_src = root / "src/cmd/compile/internal/staticinit/sched.go"
static_tmp = out / "sched.go"
static_tmp.write_text(static_src.read_text() + """
func ResetForLab() {
	statuniqgen = 0
	mapinitgen = 0
	clear(varToMapInit)
	clear(MapInitToVar)
}
""")
noder_tmp = out / "noder_for_plugin.go"
noder_tmp.write_text(tmp.read_text().replace('os.Getenv("WASM_IR_PATH")', 'WasmLabPath') + """
var WasmLabPath string

func ResetForLab() {
	clear(objReader)
	clear(bodyReader)
	clear(importBodyReader)
	localPkgReader = nil
	todoDicts, todoBodies = nil, nil
	needWrapperTypes, haveWrapperTypes = nil, nil
	needMethodValueWrappers, haveMethodValueWrappers = nil, nil
	inlgen, renameinitgen = 0, 0
}
""")
(out / "compiler-plugin.json").write_text(json.dumps({"Replace": {
    str(src): str(noder_tmp), str(reflect_src): str(reflect_tmp),
    str(static_src): str(static_tmp),
    str(entrypoint): str(here / "compiler_plugin.go.txt")
}}))
