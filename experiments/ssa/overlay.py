"""Build an isolated Go compiler overlay without editing GOROOT."""
import json,pathlib,subprocess,sys
dst=pathlib.Path(sys.argv[1]).resolve()
dst.mkdir(exist_ok=True,parents=True)
root=pathlib.Path(subprocess.check_output(["go","env","GOROOT"],text=True).strip())
src=root/"src/cmd/compile/internal/ssagen/ssa.go"
s=src.read_text()
old='\ts.paramsToHeap()\n\ts.stmtList(fn.Body)\n'
if s.count(old)!=1:raise RuntimeError('This lab targets the Go 1.27.5 ssagen implementation')
new="""\ts.paramsToHeap()
\tif path := os.Getenv("SSA_WASM_INPUT"); path != "" && (name == "Probe" || name == "Burn") {
\t\ts.wasmBody(path, name)
\t} else {
\t\ts.stmtList(fn.Body)
\t}
"""
out=dst/"ssa.go"
out.write_text(s.replace(old,new)+'\n'+pathlib.Path("frontend.go.txt").read_text())
(dst/"overlay.json").write_text(json.dumps({"Replace":{str(src):str(out)}}))
