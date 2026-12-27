"""Compile a separate P1-style error probe against the fully integrated loader."""

import json
import os
import pathlib
import subprocess as sp

D = pathlib.Path(__file__).resolve().parents[1]
w = D / "work/rollback"
w.mkdir(exist_ok=True)
real = pathlib.Path(os.environ["GOROOT"]) / "src/cmd/compile/host.go"
s = real.read_text()
marker = 'case "p6":'
assert s.count(marker) == 1
body = """case "bad-link":
        data,err:=os.ReadFile(os.Args[2]);Must(err)
        Must(Init())
        e:=newEngine(false)
        good:=e.load("A",fixture("A"))
        f,_:=good.newGuest(noOp)
        e.publish(f)
        check(e.call(17)==42,"old code")
        for n:=0;n<16;n++ {
            m,_,x:=Load(data,"dyn/missing","dyn/missing.Eval")
            check(m==nil&&x!=nil&&bytes.Contains([]byte(x.Error()),[]byte("dyn/missing.Absent")),"wrong rejection")
            runtime.GC()
            check(e.call(17)==42,"old code lost on failure")
        }
        fmt.Println("PASS 16 explicit errors, old entry callable")
    """
(w / "host.go").write_text(s.replace(marker, body + marker))
(w / "overlay.json").write_text(json.dumps({"Replace": {str(real): str(w / "host.go")}}))
sp.run(
    ["go", "build", "-pgo=off", "-overlay", w / "overlay.json", "-o", w / "probe", "cmd/compile"],
    check=True,
    timeout=180,
)
p = sp.run(
    ["timeout", "-k", "2s", "20s", w / "probe", "bad-link", D / "work/lab/p1/missing.a"],
    cwd=w,
    timeout=24,
)
raise SystemExit(p.returncode)
