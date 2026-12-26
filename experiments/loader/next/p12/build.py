"""P12 overlays only. The unmodified archive path remains available for comparison."""

import json
import os
import subprocess as sp
from pathlib import Path

d = Path(__file__).resolve().parent
w = Path(os.environ["NEXT"]) / "work/twelve"
w.mkdir(parents=True, exist_ok=True)
base = Path(os.environ["GOROOT"]) / "src/cmd"
files = {}


def put(key, s):
    p = w / key.replace("/", "-")
    p.write_text(s)
    sp.run(["gofmt", "-w", p], check=True)
    files[str(base / key)] = str(p)


def original(key):
    return (base / key).read_text()


def one(s, k, v):
    assert s.count(k) == 1, k
    return s.replace(k, v)


def addimport(s, path):
    return one(s, "import (", 'import (\n"' + path + '"\n')


o = "internal/obj/objfile.go"
s = original(o)
s = one(s, "type writer struct {", "type writer struct {\n lab *LabImage\nlabCurrent *LabSymbol")
s = one(
    s,
    "o.SetName(TrimInlineHash(name), w.Writer)",
    "if w.lab==nil{o.SetName(TrimInlineHash(name), w.Writer)}else{w.labCurrent.Name=TrimInlineHash(name)}",
)
s = one(s, "o.SetAlign(align)", "o.SetAlign(align)\nif w.lab!=nil{w.labCurrent.Sym=*o;return}")
s = one(
    s,
    "o.SetSym(makeSymRef(r.Sym))",
    "o.SetSym(makeSymRef(r.Sym))\nif w.lab!=nil{w.labCurrent.Reloc=append(w.labCurrent.Reloc,*o);return}",
)
s = one(
    s,
    "o.SetSym(makeSymRef(rs))",
    "o.SetSym(makeSymRef(rs))\nif w.lab!=nil{w.labCurrent.Aux=append(w.labCurrent.Aux,*o);return}",
)
s = one(
    s, "o := &w.tmpRefName", "if w.lab!=nil{w.lab.Names[symref]=rs.Name;return}\no := &w.tmpRefName"
)
put(o, s)
put("internal/obj/labimage.go", (d / "image.go.txt").read_text())

o = "labloader/obj/readobj.1.16.go"
s = original(o).replace("*goobj.Reader", "labSource")
i = s.index("\ts := r.Sym(index)")
j = s.index("\n\tif symbol.Kind", i)
s = (
    s[:i]
    + """var name string
var s *goobj.Sym
switch v:=r.(type){
case *goobj.Reader:
    s=v.Sym(index);name=s.Name(v)
case *obj.LabImage:
    s=&v.Symbols[index].Sym;name=v.Symbols[index].Name
default:panic("unsupported object source")
}
"""
    + s[s.index("\tsymbol := ObjSymbol", i) : j].replace("s.Name(r)", "name")
    + s[j:]
)
put(o, s)
put("labloader/obj/labreader.go", (d / "reader.go.txt").read_text())
o = "labloader/link/memory.go"
s = addimport(original(o), "cmd/internal/obj")
s = s.replace('"cmd/internal/obj"', 'compiler "cmd/internal/obj"')
s = one(
    s,
    "l := initLinker()",
    """return ReadPacket(raw,nil,name)
}
func ReadPacket(raw []byte,image *compiler.LabImage,name string)(*Linker,error){
l:=initLinker()""",
)
s = one(
    s,
    "if err := pkg.Memory(raw); err != nil {",
    """var err error
if (raw==nil)==(image==nil){return nil,fmt.Errorf("expected exactly one format")}
if image!=nil {err=pkg.FromImage(image)} else {err=pkg.Memory(raw)}
if err!=nil{""",
)
put(o, s)
o = "labloader/common/load.go"
s = addimport(original(o), "cmd/internal/obj")
s = one(
    s,
    "    serial.Lock()",
    """return LoadPacket(blob,nil,pkg,entry,reserve)
}
var LabParseNS int64
func LoadPacket(blob []byte,img *obj.LabImage,pkg,entry string,reserve func(int,int) error)(m *link.CodeModule,t0 time.Time,err error){
    serial.Lock()""",
)
s = one(
    s,
    "l, err := link.ReadMemory(blob, pkg)",
    "l, err := link.ReadPacket(blob,img,pkg)\nLabParseNS=time.Since(t0).Nanoseconds()",
)
put(o, s)

o = "compile/internal/gc/obj.go"
s = addimport(original(o), "time")
s = one(
    s,
    "func dumpobj() {",
    """var LabDirect bool
var LabImage *obj.LabImage
var LabEmitNS int64
func dumpobj() {
    t:=time.Now()
    defer func(){LabEmitNS=time.Since(t).Nanoseconds()}()
    if LabDirect{
        if base.Flag.LinkObj!="" || len(typecheck.Target.CgoPragmas)!=0 {panic("unsupported mode")}
        LabImage=obj.LabCapture(base.Ctxt)
        return
    }
""",
)
put(o, s)
o = "compile/internal/ssagen/ssa.go"
s = original(o)
s = one(
    s,
    "var ssaCaches []ssa.Cache",
    """var ssaCaches []ssa.Cache
var LabReuse bool
var LabHits int
func LabDiscard(){ssaCaches=nil}
""",
)
s = one(
    s,
    "ssaCaches = make([]ssa.Cache, base.Flag.LowerC)",
    """if LabReuse && len(ssaCaches)==int(base.Flag.LowerC) {
    LabHits++
} else { ssaCaches = make([]ssa.Cache, base.Flag.LowerC) }""",
)
assert "cache.Reset()" in s
put(o, s)

o = "compile/main.go"
s = addimport(addimport(original(o), "cmd/compile/internal/ssagen"), "cmd/internal/obj")
s = one(
    s,
    "func Compile(pkg string, raw []byte, noInline bool) (archive []byte, err error) {",
    """func Compile(pkg string,raw []byte,noInline bool)([]byte,error){
    a,x,_,err:=packet(pkg,raw,noInline,false)
    if x!=nil{panic("wrong format")}
    return a,err
}
func packet(pkg string, raw []byte, noInline,direct bool)(archive []byte,img *obj.LabImage,emit int64,err error){""",
)
s = one(
    s,
    "p := recover()",
    """p := recover()
    gc.LabImage=nil
    gc.LabDirect=false
    gc.LabEmitNS=0
    if p!=nil{ssagen.LabDiscard();img=nil}
""",
)
s = one(
    s,
    "gc.Main(amd64.Init)",
    """gc.LabDirect=direct
gc.Main(amd64.Init)
if direct{
    if out.closed || len(out.b)!=0 || gc.LabImage==nil || gc.LabImage.Path!=pkg {panic("direct packet missing or also serialized")}
    return nil,gc.LabImage,gc.LabEmitNS,nil
}""",
)
s = one(s, "return out.b, nil", "return out.b,nil,gc.LabEmitNS,nil")
s = one(
    s,
    "func checkClean() {",
    'func checkClean(){if gc.LabImage!=nil||gc.LabDirect||gc.LabEmitNS!=0 {panic("dirty output")}',
)
put(o, s)
o = "compile/host7.go"
s = one(
    original(o),
    "data, err := Compile(pkg, raw, e.noinline)",
    "data,img,_,err:=packet(pkg,raw,e.noinline,labDirect)",
)
s = one(
    s, "LoadReserved(data, pkg, entry, e.q.charge)", "LoadPacket(data,img,pkg,entry,e.q.charge)"
)
put(o, s)
o = "compile/host.go"
s = addimport(original(o), "cmd/compile/internal/ssagen")
s = one(
    s,
    "switch os.Args[1] {",
    """labDirect=os.Getenv("DIRECT")=="1"
ssagen.LabReuse=os.Getenv("REUSE")=="1"
switch os.Args[1] {
case "verify12","bench12","allocation12": runP12(os.Args[1])
""",
)
put(o, s)
put("compile/p12.go", (d / "check.go.txt").read_text())
file = w / "overlay.json"
file.write_text(json.dumps({"Replace": files}))
sp.run(
    ["go", "build", "-overlay", file, "-pgo=off", "-o", w / "host", "cmd/compile"],
    check=True,
    timeout=300,
)
