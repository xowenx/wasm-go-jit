"""Patch only temporary vendored Go files. Every anchor must occur exactly once."""

from hashlib import sha256
from pathlib import Path

OBS = '"example.org/wasmgc/residency/observe"'


def apply(vendor: Path, engine: str):
    log = []

    def edit(filename, *edits, appendix=""):
        f = vendor / filename
        src = f.read_text()
        original = sha256(src.encode()).hexdigest()
        if "import (" in src:
            src = src.replace("import (", "import (\n\t" + OBS, 1)
        elif 'import "golang.org/x/sys/unix"' in src:
            src = src.replace(
                'import "golang.org/x/sys/unix"', 'import "golang.org/x/sys/unix"\nimport ' + OBS
            )
        else:
            raise ValueError(f"no imports in {filename}")
        for before, after in edits:
            if src.count(before) != 1:
                raise ValueError(f"{filename}: ambiguous anchor {before!r}")
            src = src.replace(before, after)
        src += appendix
        f.write_text(src)
        log.append(dict(file=str(filename), before=original, after=sha256(src.encode()).hexdigest()))

    if engine == "quick":
        d = Path("github.com/go-quickjs/go-quickjs")
        edit(
            d / "wasm/runtime.go",
            (
                "cc := &compiledCode{m: &run",
                "observe.Guest.Compile.Add(1)\n\tcc := &compiledCode{m: &run",
            ),
            appendix="""
func init() {
    observe.Target = func(r any) int64 {
        b:=r.(*runtime).jitBudget
        if b==nil {return 0}
        return b.Held()
    }
    observe.Quick = func() any {
        return struct { Available bool; Stats engine.JITStats }{engine.JITAvailable(),engine.ReadJITStats()}
    }
}
""",
        )
        edit(
            d / "wasm/config.go",
            ("c.entries[k] = cc", "c.entries[k] = cc\n\tobserve.Guest.Store.Add(1)"),
        )
        edit(
            d / "wasm/internal/engine/jitbudget.go",
            (
                "if b.held.CompareAndSwap(h, h+n) {",
                "if b.held.CompareAndSwap(h, h+n) {\n\t\t\tobserve.Held.Add(n)",
            ),
            ("{ b.held.Add(n) }", "{ b.held.Add(n); observe.Held.Add(n) }"),
            ("{ b.held.Add(-n) }", "{ b.held.Add(-n); observe.Held.Add(-n) }"),
        )
        edit(
            d / "wasm/internal/engine/jit_mem.go",
            ("b.release(cj.held())", "b.release(cj.held())\n\tobserve.Returned.Add(1)"),
        )
        edit(
            d / "internal/jit/arena.go",
            ("c, start = ch, s.off", "c, start = ch, s.off\n\t\t\tobserve.Reused.Add(int64(n))"),
        )
        edit(
            d / "internal/jit/memory_unix.go",
            (
                "return unix.Munmap(mem)",
                "err:=unix.Munmap(mem); if err==nil {observe.Unmapped.Add(int64(len(mem)))};return err",
            ),
            (
                "if fault.at(sysDiscard, mem) == nil {",
                "observe.Decommit.Add(int64(len(mem)))\n\tif fault.at(sysDiscard, mem) == nil {",
            ),
        )
    elif engine == "wazero":
        d = Path("github.com/tetratelabs/wazero/internal")
        edit(
            d / "engine/interpreter/interpreter.go",
            (
                "funcs := make([]compiledFunction, len(module.FunctionSection))",
                "observe.For(module.IsHostModule).Compile.Add(1)\n\tfuncs := make([]compiledFunction, len(module.FunctionSection))",
            ),
            (
                "e.compiledFunctions[module.ID] = &compiledFunctionWithCount",
                "observe.For(module.IsHostModule).Store.Add(1)\n\te.compiledFunctions[module.ID] = &compiledFunctionWithCount",
            ),
        )
        edit(
            d / "engine/wazevo/engine.go",
            (
                "cm, err := e.compileModule(ctx, module, listeners, ensureTermination)",
                "observe.For(module.IsHostModule).Compile.Add(1)\n\tcm, err := e.compileModule(ctx, module, listeners, ensureTermination)",
            ),
            (
                "e.sortedCompiledModules = e.sortedCompiledModules[:len(e.sortedCompiledModules)-1]",
                """e.sortedCompiledModules = e.sortedCompiledModules[:len(e.sortedCompiledModules)-1]
    // Under e.mux, read but never clear the backing array. At logical
    // length zero, count distinct non-nil objects in its unused capacity.
    if len(e.sortedCompiledModules)==0 {
        var guest, host int64
        backing:=e.sortedCompiledModules[:cap(e.sortedCompiledModules)]
        for i,c:=range backing {
            if c==nil {continue}
            seen:=false
            for j:=0;j<i;j++ { if backing[j]==c {seen=true;break} }
            if !seen {
                if c.module.IsHostModule {host++} else {guest++}
            }
        }
        observe.LastTailHost.Store(host)
        observe.LastTailGuest.Store(guest)
        observe.EmptySorted.Add(1)
    }""",
            ),
        )
        edit(
            d / "engine/wazevo/engine_cache.go",
            (
                "e.compiledModules[m.ID] = &compiledModuleWithCount",
                "observe.For(m.IsHostModule).Store.Add(1)\n\te.compiledModules[m.ID] = &compiledModuleWithCount",
            ),
        )
        edit(
            d / "platform/platform.go",
            (
                "return munmapCodeSegment(code)",
                "err:=munmapCodeSegment(code);if err==nil { observe.Unmapped.Add(int64((len(code)+4095)&^4095)) };return err",
            ),
        )
    elif engine == "qbe":
        d = Path("modernc.org/jit/wasm")
        edit(
            d / "internal/compiler/compiler.go",
            (
                "host := opts.Host",
                """host := opts.Host
    obs:=observe.For(host)
    obs.Compile.Add(1)
    observe.Max(&obs.Workers,int64(max(opts.Workers,1)))""",
            ),
            (
                "compile := func(u *unit, n int) {",
                "compile := func(u *unit, n int) {\n\t\tdefer obs.Unit(len(u.il))()",
            ),
            (
                "if c.Module, err = qbe.Link(objs,",
                "obs.Link.Add(1)\n\tif c.Module, err = qbe.Link(objs,",
            ),
            ("for fn := range entries {", "obs.Linked.Add(1)\n\tfor fn := range entries {"),
        )
        edit(
            d / "runtime.go",
            ("cache.modules[key] = c", "cache.modules[key] = c\n\t\tobserve.Guest.Store.Add(1)"),
        )
        # Observe instruction-buffer ownership only. No access to guest
        # pointers, no change to the loader, bridge, maps, allocator or policy.
        edit(
            "modernc.org/qbe/internal/c9x/insb_mapped.go",
            ("return make([]Ins, NIns)", "observe.BufferFallback.Add(1)\n\t\treturn make([]Ins, NIns)"),
            (
                "return r\n}",
                "observe.Max(&observe.BufferPeak,observe.BufferActive.Add(int64(insbSize)))\n\tobserve.BufferAlloc.Add(int64(insbSize))\n\treturn r\n}",
            ),
            (
                "delete(insbMapped, p)",
                "delete(insbMapped, p)\n\tobserve.BufferActive.Add(-int64(insbSize))",
            ),
        )
    else:
        raise ValueError(engine)
    return log
