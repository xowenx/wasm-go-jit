import shutil
from pathlib import Path

D = Path(__file__).resolve().parent
B = D.parent
C = B / "src/target/experiments/compiler"
H = (C / "host/main.go").read_text()
LAB = B / "tools/go-lab/src/cmd"
CTRL = B / "work/control"


def cut(s, start, end):
    return s[s.index(start) : s.index(end, s.index(start))]


def one(s, a, b):
    assert s.count(a) == 1, (a, s.count(a))
    return s.replace(a, b)


def gen(mem):
    common = [
        "crypto/sha256",
        "encoding/hex",
        "fmt",
        "os",
        "runtime",
        "runtime/debug",
        "sync/atomic",
        "testing",
        "time",
    ]
    if not mem:
        common += ["os/exec", "plugin", "path/filepath", "strings"]
    text = "package main\nimport (\n" + "".join('"' + i + '"\n' for i in common)
    text += ('. "cmd/labloader/common"\n' if mem else '_ "embed"\n') + ")\n"
    if not mem:
        text += cut(H, "type factory", "type code") + cut(H, "func noOp()", "func nullTrap")
        text += cut((B / "compiler/adapter.go.txt").read_text(), "//go:embed A.wasm", "type sink")
        text += cut(
            (B / "compiler/host6.go.txt").read_text(), "func rss()", "func (p *publisher) snap"
        ).replace("Must(", "must(")
    text += (
        cut(H, "var allowed", "type factory")
        + cut(H, "func must", "func read(p")
        + cut(H, "func nullTrap", "func runTool")
        + cut(H, "func inspect", "func main()")
    )
    engine = (D / "engine.txt").read_text()
    engine = one(engine, "/*MAIN-CHECK*/", H[H.index('a := get("A")') :].rstrip()[:-1])
    engine = one(engine, "/*QUOTA*/", "q quota" if mem else "")
    return text + engine + (D / ("memory.txt" if mem else "plugin.txt")).read_text()


def plugin():
    CTRL.mkdir(exist_ok=True, parents=True)
    for k in "ABC":
        shutil.copyfile(C / f"fixtures/{k}.wasm", CTRL / f"{k}.wasm")
    (CTRL / "perf.go").write_text(gen(False))


def memory():
    (LAB / "compile/host7.go").write_text(gen(True))
    f = LAB / "compile/host.go"
    s = one(
        f.read_text(),
        'case "p6":runP6()',
        'case "p6":runP6()\n case "p7check":checkP7(os.Args[2]=="noinline")\n case "p7bench":benchP7(os.Args[2])',
    )
    f.write_text(s)


if __name__ == "__main__":
    import sys

    if sys.argv[1] == "plugin":
        plugin()
    elif sys.argv[1] == "memory":
        memory()
    else:
        raise SystemExit(2)
