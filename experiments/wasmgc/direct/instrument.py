"""Generate an isolated Go overlay for a locked go-quickjs source tree."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
MOD = "github.com/go-quickjs/go-quickjs"
REV = "2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454"
VERSION = "v0.49.4-0.20261226130247-2bbdfa8fe13f"
ENG = "wasm/internal/engine/"


def prepare(src, out, modfile, roots=False):
    """Use a fresh module copy. No file in GOMODCACHE may be overlaid."""
    out.mkdir()
    dep = out / "quick"
    shutil.copytree(src, dep, ignore=shutil.ignore_patterns(".git"))
    mod = modfile.read_text()
    if f"{MOD} {VERSION}" not in mod:
        raise ValueError(f"missing lock for {MOD} {VERSION}")
    (out / "diag.mod").write_text(mod + f"\nreplace {MOD} => {json.dumps(str(dep))}\n")
    shutil.copyfile(modfile.with_suffix(".sum"), out / "diag.sum")
    mapping = {}

    def write(name, data):
        file = out / Path(name).name
        file.write_text(data)
        subprocess.run(["gofmt", "-w", file], check=True)
        mapping[str(dep / name)] = str(file)

    def patch(name, edits, folder=ENG):
        data = (dep / folder / name).read_text()
        for old, new in edits:
            if data.count(old) != 1:
                raise ValueError(f"{name}: unexpected matches for {old!r}")
            data = data.replace(old, new)
        write(folder + name, data)

    calls = [
        ("if c, ok := x.runNative(fn, code,", "p15Dispatch(fn.Index)\nif c, ok := x.runNative(fn, code,"),
        ("if c, ok := x.runNative(fn, callee,", "p15Dispatch(fn.Index)\nif c, ok := x.runNative(fn, callee,"),
        ("if x.interpret(f, code)", "p15Interpret(fn.Index)\nif x.interpret(f, code)"),
        ("if x.interpret(f, callee)", "p15Interpret(fn.Index)\nif x.interpret(f, callee)"),
    ]
    if roots:
        calls.append(("err := fn.Host(h,", 'p15Watch(x, "callback")\nerr := fn.Host(h,'))
        patch("exec.go", [
            ("execPool.Put(x)", 'p15Watch(x, "put")\nexecPool.Put(x)'),
        ])
        patch("runtime.go", [
            ("r.unregister(mod)", 'if engine.P15Watch != nil { engine.P15Watch("start-error", engine.P15Globals(inst)) }\nr.unregister(mod)'),
        ], "wasm/")
        patch("budget.go", [
            ("if !b.recount(x, n) {", "if !b.recount(x, n) {\np15Mem.Denied = n"),
        ])
        patch("gcpool.go", [
            ("b.chargeGC(x, int64(n)*p.each)", "p15Mem.Batch, p15Mem.Each = n, p.each\nb.chargeGC(x, int64(n)*p.each)"),
        ])
        patch("jit_gc.go", [
            ("x.allocFor(lv, what, length, f, at, false)", "p15Mem.At = at\nx.allocFor(lv, what, length, f, at, false)"),
        ])
        write(ENG + "p15roots.go", (HERE / "diagnostic/roots.go.txt").read_text())
        write("wasm/p15inspect.go", (HERE / "diagnostic/inspect.go.txt").read_text())
    patch("call.go", calls)
    # Carry the caller's path as a scalar. Count the first return from EnterAt
    # before processing an exit (including traps). Later returns are resumes.
    patch("jit_on.go", [
        ("x.enterNative(cj, fn, nat, l, r, nat.goEntry)", "x.enterNative(cj, fn, nat, l, r, nat.goEntry, false)"),
        ("x.enterNative(cj, f.inst.Funcs[idx], nat, f.l, f.r, entry)",
         "x.enterNative(cj, f.inst.Funcs[idx], nat, f.l, f.r, entry, true)"),
        ("r []Ref, entry int) (int32, bool) {\n\tcj.run.RLock()",
         "r []Ref, entry int, p15OSR bool) (int32, bool) {\n\tcj.run.RLock()"),
        ("if nat.place.dropped.Load() {\n\t\tcj.run.RUnlock()\n\t\treturn 0, false",
         "if nat.place.dropped.Load() {\n\t\tcj.run.RUnlock()\n\t\tp15Lost(fn.Index)\n\t\treturn 0, false"),
        ("off := entry\n\tfor {", "off := entry\n\tp15First := true\n\tfor {"),
        ("nat.raw.EnterAt(off, unsafe.Pointer(ctx))",
         "nat.raw.EnterAt(off, unsafe.Pointer(ctx))\n\tp15Hit(fn.Index, p15First, p15OSR, nat.opt, ctx)\n\tp15First = false"),
    ])
    write(ENG + "p15dispatch.go", (HERE / "diagnostic/dispatch.go.txt").read_text())
    (out / "overlay.json").write_text(json.dumps({"Replace": mapping}, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--modfile", type=Path, default=HERE / "go.mod")
    parser.add_argument("--roots", action="store_true")
    args = parser.parse_args()
    prepare(args.src.resolve(), args.out.resolve(), args.modfile.resolve(), args.roots)
