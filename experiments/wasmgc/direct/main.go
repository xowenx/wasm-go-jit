// Independent host for trusted test fixtures. All guest calls use public APIs.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"os"
	"runtime"

	"github.com/go-quickjs/go-quickjs/wasm"
	"github.com/go-quickjs/go-quickjs/wasm/api"
	"github.com/go-quickjs/go-quickjs/wasm/internal/engine"
)

type row map[string]any

var (
	mode      = flag.String("mode", "", "J-I or J-C")
	suite     = flag.String("suite", "", "business, nodes, dense, objects, code, small, start, exits, osr, tiers")
	input     = flag.String("wasm", "", "trusted module")
	cases     = flag.String("cases", "", "P14 model")
	bounds    = flag.Bool("bounds", false, "require trap_access")
	objBudget = flag.Int64("object-bytes", 0, "WithMemoryLimit, 0 leaves default")
	jitBudget = flag.Int64("code-bytes", 0, "WithJITMemoryLimit, 0 leaves default")
	ctx       = context.Background()
	out       = json.NewEncoder(os.Stdout)
	raw       []byte
	stage     string
	diag      *observer // populated only by the diagnostic build
)

func emit(kind string, r row) {
	r["event"] = kind
	if err := out.Encode(r); err != nil {
		panic(err)
	}
}

func check(ok bool, msg string, args ...any) {
	if !ok {
		panic(fmt.Sprintf(msg, args...))
	}
}

func must(err error) {
	if err != nil {
		panic(err)
	}
}

func snapshot(name string, m api.Module) {
	stage = name
	r := row{"stage": name, "jit_available": engine.JITAvailable(), "stats": engine.ReadJITStats()}
	if diag != nil {
		r["entries"] = diag.trace()
		if m != nil {
			r["meter"] = diag.meter(m)
		}
	}
	emit("sample", r)
}

func open(r wasm.Runtime, mod wasm.CompiledModule, name string) api.Module {
	stage = "instantiate " + name
	m, err := r.InstantiateModule(ctx, mod, wasm.NewModuleConfig().WithName(name))
	must(err)
	check(!m.IsClosed() && r.Module(name) == m, "instance %s not published", name)
	return m
}

func closeInstance(r wasm.Runtime, m api.Module) {
	stage = "close " + m.Name()
	must(m.Close(ctx))
	check(m.IsClosed() && r.Module(m.Name()) == nil, "instance %s still registered", m.Name())
}

func invoke(m api.Module, name string, args ...int32) ([]uint64, error) {
	f := m.ExportedFunction(name)
	check(f != nil, "missing export %s", name)
	in := make([]uint64, len(args))
	for i, v := range args {
		in[i] = uint64(uint32(v))
	}
	return f.Call(ctx, in...)
}

func value(m api.Module, name string, args ...int32) int32 {
	v, err := invoke(m, name, args...)
	must(err)
	check(len(v) == 1, "%s expected one result, got %v", name, v)
	return int32(v[0])
}

func action(m api.Module, name string, args ...int32) error {
	v, err := invoke(m, name, args...)
	check(len(v) == 0, "%s unexpected results %v", name, v)
	return err
}

func trap(err error, want string, opcode ...byte) row {
	var e *wasm.RuntimeError
	check(errors.As(err, &e) && e.Error() == want, "want RuntimeError(%q), got %T %v", want, err, err)
	frames := e.Frames()
	check(len(frames) > 0, "trap without source location: %v", e)
	at := frames[0].Offset
	check(int(at) < len(raw) && bytes.HasPrefix(raw[at:], opcode), "unexpected trap location %s, opcode %x", e.Stack(), opcode)
	return row{"error": e.Error(), "type": fmt.Sprintf("%T", e), "stack": e.Stack(), "offset": at, "func": frames[0].FunctionIndex}
}

func main() {
	flag.Parse()
	defer func() {
		if e := recover(); e != nil {
			msg := row{"stage": stage, "error": fmt.Sprint(e), "type": fmt.Sprintf("%T", e)}
			if ce, ok := e.(*wasm.CompileError); ok {
				msg["offset"] = ce.Offset
			}
			if re, ok := e.(*wasm.RuntimeError); ok {
				msg["stack"] = re.Stack()
			}
			emit("failure", msg)
			os.Exit(1)
		}
	}()
	stage = "input"
	var err error
	raw, err = os.ReadFile(*input)
	must(err)
	cfg := wasm.NewRuntimeConfigInterpreter()
	switch *mode {
	case "J-C":
		cfg = wasm.NewRuntimeConfigCompiler()
	case "J-I":
	default:
		panic("select J-I or J-C")
	}
	check((*suite == "osr" && *mode == "J-C" && os.Getenv("WASM_JIT") == "osr") ||
		(*suite != "osr" && os.Getenv("WASM_JIT") == ""), "unexpected WASM_JIT")
	check((*suite == "exits" && *mode == "J-C" && os.Getenv("WASM_JIT_EXITS") == "all") ||
		(*suite != "exits" && os.Getenv("WASM_JIT_EXITS") == ""), "unexpected WASM_JIT_EXITS")
	if *objBudget > 0 {
		cfg = cfg.WithMemoryLimit(*objBudget)
	}
	if *jitBudget > 0 {
		cfg = cfg.WithJITMemoryLimit(*jitBudget)
	}
	check(*objBudget >= 0 && *jitBudget >= 0 && (*objBudget == 0 || *jitBudget == 0), "change one budget at a time")
	emit("begin", row{"mode": *mode, "suite": *suite, "diagnostic": diag != nil, "bytes": len(raw),
		"sha256": fmt.Sprintf("%x", sha256.Sum256(raw)), "object_limit": *objBudget, "code_limit": *jitBudget,
		"go": runtime.Version(), "procs": runtime.GOMAXPROCS(0), "wasm_jit": os.Getenv("WASM_JIT"), "exits": os.Getenv("WASM_JIT_EXITS")})
	check(engine.JITAvailable(), "unsupported JIT build")
	r := wasm.NewRuntimeWithConfig(ctx, cfg)
	snapshot("runtime", nil)
	stage = "compile"
	mod, err := r.CompileModule(ctx, raw)
	must(err)
	snapshot("compiled", nil)
	exports := map[string]uint32{}
	for k, f := range mod.ExportedFunctions() {
		exports[k] = f.Index()
	}
	layout := row{"functions": exports}
	if diag != nil {
		layout["body_offsets"] = diag.bodies(mod)
	}
	emit("exports", layout)
	switch *suite {
	case "business", "exits":
		business(r, mod)
	case "nodes":
		nodes(r, mod)
	case "dense":
		dense(r, mod)
	case "tiers":
		tiers(r, mod)
	case "small":
		small(r, mod)
	case "objects":
		objects(r, mod)
	case "code":
		code(r, mod)
	case "start":
		startFailure(r, mod)
	case "osr":
		forceOSR(r, mod)
	default:
		panic("unknown suite")
	}
	stage = "close"
	must(mod.Close(ctx))
	must(r.Close(ctx))
	snapshot("closed", nil)
	st := engine.ReadJITStats()
	if *mode == "J-I" {
		check(st.Compiled == 0 && st.Optimized == 0 && st.OSR == 0 && st.Interpreted > 0, "J-I counters %+v", st)
	} else if *suite == "exits" {
		check(st.Compiled > 0 && st.Interpreted == 0 && st.OSR == 0 && len(st.Refused) == 0 && st.InstrExits > 0, "instruction exits missing %+v", st)
	} else if *suite != "code" && *suite != "osr" && *jitBudget == 0 {
		check(st.Compiled > 0 && st.Interpreted == 0 && st.OSR == 0 && len(st.Refused) == 0 && st.InstrExits == 0, "unexpected fallback %+v", st)
	}
	emit("end", row{"status": "checked"})
}
