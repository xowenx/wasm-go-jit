"""Build-only Go 1.27.5 tree for a single, serialized, trusted-fixture host."""

import shutil
from pathlib import Path

base = Path(__file__).resolve().parents[1]
sdk = base / "tools/go"
root = base / "tools/go-lab"
if root.exists():
    assert (root / "VERSION").read_text().startswith("go1.27.5")
else:
    shutil.copytree(sdk, root, symlinks=True)
assert root.resolve() != sdk.resolve()
src = root / "src/cmd"
cc = src / "compile"
proj = base / "src/target/experiments/compiler"
overlay = base / "work/platform"
for d in ["constants", "libdl", "link", "mmap", "obj", "objabi", "stackobject", "common"]:
    origin = (base / "work/lab" if d == "common" else base / "src/p1loader") / d
    dest = src / "labloader" / d
    shutil.copytree(origin, dest, dirs_exist_ok=True)
    for f in dest.rglob("*.go"):
        f.write_text(
            f.read_text()
            .replace("//go:inline", "// go:inline")
            .replace("github.com/pkujhd/goloader", "cmd/labloader")
            .replace("cmd/objfile/", "cmd/internal/")
        )


def original(file):
    return (sdk / "src/cmd" / file).read_text()


def put(file, s):
    (src / file).write_text(s)


def one(s, a, b):
    assert s.count(a) == 1, (a, s.count(a))
    return s.replace(a, b)


for target, fn in [("reflectdata/reflect.go", "reflect.go"), ("staticinit/sched.go", "sched.go")]:
    put("compile/internal/" + target, (overlay / fn).read_text())
# Serialize into a seekable buffer. Compiler archive headers are back-patched.
f = "internal/bio/buf.go"
s = original(f)
s = one(
    s,
    "type Writer struct {\n\tf *os.File",
    "type Writer struct {\n\tf interface{io.WriteSeeker; io.Closer}",
)
s = one(
    s,
    "func (w *Writer) File() *os.File {\n\treturn w.f",
    "func (w *Writer) File() *os.File {\n\treturn w.f.(*os.File)",
)
s = one(
    s,
    "f, err := os.Create(name)",
    """if LabOutput!=nil {
    if name!="guest.a" { panic("unexpected lab archive path") }
    return &Writer{f:LabOutput, Writer:bufio.NewWriter(LabOutput)},nil
 }
 f, err := os.Create(name)""",
)
s += "\nvar LabOutput interface{io.WriteSeeker;io.Closer}\n"
put(f, s)
# Supply our byte slice after Unified IR package initialization, as in the upstream adapter.
s = (overlay / "noder_for_plugin.go").read_text()
s = one(s, 'if p := WasmLabPath; p != "" {\n\t\twasmIR(p)\n\t}', "wasmIR(LabRaw)")
s = one(s, "var WasmLabPath string", "var LabRaw, LabStub []byte\ntype LabInputError string")
s = one(
    s,
    "func wasmIR(path string) {\n\traw, err := os.ReadFile(path)\n\tif err != nil {\n\t\tpanic(err)\n\t}",
    "func wasmIR(raw []byte) {",
)
s = one(s, '\t"os"', "")
s = one(s, 'fmt.Fprintf(os.Stderr, "WASM-IR %s %x\\n", name, body)', "")
# Recover only an explicit list of input rejections. Never swallow compiler failures.
for message in [
    "truncated fixture",
    "unsupported Wasm fixture",
    "fixture lengths must be single-byte",
    "trailing Wasm bytes",
    "unsupported call",
    "unsupported i32.const",
    "unsupported GC instruction",
    "invalid fixture result",
    "unsupported opcode",
]:
    s = one(s, 'panic("' + message + '")', 'panic(LabInputError("' + message + '"))')
put("compile/internal/noder/unified.go", s)
f = "compile/internal/noder/noder.go"
s = one(original(f), '"os"', '"bytes"')
s = (
    s[: s.index("f, err := os.Open(filename)")]
    + """if filename!="guest.go" || len(LabStub)==0 {panic("unexpected guest source")}
                f:=bytes.NewReader(LabStub)
                """
    + s[s.index("p.file, _ = syntax.Parse") :]
)
put(f, s)
f = "compile/internal/gc/main.go"
s = one(
    original(f),
    'if err == "-h" {',
    'if _,ok:=err.(noder.LabInputError);ok { panic(err) }\n        if err == "-h" {',
)
s = one(s, "counter.Open()", "// test host: do not open tool telemetry files")
s = one(s, "noder.LoadPackage(flag.Args())", "noder.LoadPackage(objabi.LabFlags.Args())")
s = one(s, '"flag"', "")
put(f, s)
# Keep host os.Args, flag.CommandLine and flag.Usage untouched, including DWARF flag recording.
f = "internal/objabi/flag.go"
s = (
    original(f)
    .replace("flag.Var(", "LabFlags.Var(")
    .replace("flag.CommandLine.SetOutput(", "LabFlags.SetOutput(")
    .replace("flag.PrintDefaults()", "LabFlags.PrintDefaults()")
)
s = one(
    s,
    "flag.Usage = usage\n\tos.Args = expandArgs(os.Args)\n\tflag.Parse()",
    "LabFlags.Usage=usage\n if err:=LabFlags.Parse(LabArgs);err!=nil {panic(err)}",
)
s += "\nvar LabFlags *flag.FlagSet\nvar LabArgs []string\n"
put(f, s)
f = "compile/internal/base/flag.go"
s = original(f)
for method in ["NArg", "Arg", "BoolVar", "IntVar", "StringVar", "Var"]:
    s = s.replace("flag." + method + "(", "objabi.LabFlags." + method + "(")
s = one(s, "*flag.CommandLine", "*objabi.LabFlags")
put(f, s)
f = "compile/internal/dwarfgen/dwarf.go"
put(f, one(original(f), "flag.Lookup(name)", "objabi.LabFlags.Lookup(name)"))
# Reuse the repository's reset code, keep a strict entry and exit boundary.
ad = (proj / "compiler_plugin.go.txt").read_text()
prefix = ad[ad.index("package main") : ad.index("// Compile calls")]
prefix = one(
    prefix,
    '\t"os"',
    '\t"cmd/internal/bio"\n\t"cmd/internal/objabi"\n\t"fmt"\n\t"io"\n\t"runtime"\n\t_ "embed"',
)
reset = ad[ad.index("if !first {") : ad.index("first = false")]
reset = one(reset, "if !first {", "{")
prefix = one(
    prefix,
    '"cmd/compile/internal/gc"',
    '"cmd/compile/internal/gc"\n "cmd/compile/internal/typecheck"',
)
prefix = one(prefix, "first           = true", "")
put(
    "compile/main.go",
    prefix + (base / "compiler/adapter.go.txt").read_text().replace("/*RESET*/", reset),
)
for k in ["A", "B", "C"]:
    shutil.copyfile(proj / ("fixtures/" + k + ".wasm"), cc / (k + ".wasm"))
shutil.copyfile(proj / "guest.go.txt", cc / "labstub.txt")
for f in sorted((base / "compiler").glob("host*.go.txt")):
    shutil.copyfile(f, cc / f.name[:-4])
# The lab compiler never owns an output path, even on an unrecoverable failure.
f = "compile/internal/base/print.go"
s = original(f)
assert s.count("os.Remove(Flag.LowerO)") == 2
put(f, s.replace("os.Remove(Flag.LowerO)", "// In-memory mode: no output file to remove."))
f = "compile/internal/noder/unified.go"
s = (src / f).read_text()
s = one(
    s,
    "i := len(stack) - 1",
    'if len(stack)==0 {panic(LabInputError("stack underflow"))}\n i := len(stack) - 1',
)
s = one(
    s,
    "var stack []ir.Node",
    """local:=func() ir.Node {
    i:=int(r.byte())
    if i>=len(locals) {panic(LabInputError("bad local index"))}
    return locals[i]
 }
 var stack []ir.Node""",
)
assert s.count("locals[r.byte()]") == 2
put(f, s.replace("locals[r.byte()]", "local()"))
# Extra accounting for P6/P7. The P5-only build can be recreated by omitting host6/7.
if (base / "compiler/host6.go.txt").exists():
    f = "labloader/link/ld.go"
    s = (src / f).read_text()
    s = one(
        s,
        "addModule(codeModule.module)",
        """// The runtime does not root heap-backed moduledata for us.
    // Retain before making it visible, even on an error after registration.
    labPermanent=append(labPermanent,codeModule)
    codeModule.labPinned=true
    addModule(codeModule.module)""",
    )
    # Save the allocation before an error can nil the named result. Once
    # the runtime can see this module, failure still consumes a slot.
    s = one(s, "LinkUntil time.Time", "LinkUntil time.Time\n labPinned bool")
    s = one(s, "registered := false", "retained := codeModule\n registered := false")
    s = one(s, "if !registered {", "if !registered && !retained.labPinned {")
    s += (base / "compiler/lifetime.txt").read_text()
    put(f, s)
    f = "labloader/common/load.go"
    s = (src / f).read_text()
    s = one(
        s,
        "serial.Lock()",
        """return LoadReserved(blob,pkg,entry,nil)
}
func LoadReserved(blob []byte,pkg,entry string,reserve func(int,int) error)(m *link.CodeModule,t0 time.Time,err error){
    serial.Lock()""",
    )
    s = one(
        s,
        "m, err = link.Load(l, table)",
        """if reserve!=nil {
      code,data,e:=l.LabPlan()
      if e!=nil{return nil,t0,e}
      if e=reserve(code,data);e!=nil{return nil,t0,e}
    }
    m,err=link.Load(l,table)""",
    )
    put(f, s)
    f = "labloader/link/itablink.1.27.go"
    put(
        f,
        one(
            (src / f).read_text(),
            "func additabs(module *moduledata) {",
            "func additabs(module *moduledata) {\n if module.itabsize==0 {return}",
        ),
    )
    f = "compile/host.go"
    put(
        f,
        one(
            (src / f).read_text(),
            'case "sweep", "smoke":',
            'case "p6":runP6()\n case "sweep", "smoke":',
        ),
    )
