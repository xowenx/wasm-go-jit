// Command smoke runs one backend and one experiment per process. External
// commands and timeouts live in run.py. Only trusted local fixtures are used.
package main

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"runtime/debug"

	"wasmgc/smoke/bridge"
)

type fields map[string]any

func emit(event string, row fields) {
	row["event"] = event
	if err := json.NewEncoder(os.Stdout).Encode(row); err != nil {
		panic(err)
	}
}

func check(ok bool, format string, args ...any) {
	if !ok {
		panic(fmt.Errorf(format, args...))
	}
}

func must(err error) {
	if err != nil {
		panic(err)
	}
}

func read(path string) []byte {
	b, err := os.ReadFile(path)
	must(err)
	return b
}

type run struct {
	mode, task, file, aux string
	pages                 uint
	ctx                   context.Context
	cfg                   bridge.RuntimeConfig
	r                     bridge.Runtime
	cm                    bridge.CompiledModule
	stage                 string
	sampled               bool
	instance              string
	seq                   int
}

func (s *run) stack() {
	if s.sampled {
		return
	}
	s.sampled = true
	stack, err := bridge.CallbackStack(s.mode)
	emit("stack", fields{"mode": s.mode, "stack": stack, "error": fmt.Sprint(err)})
	must(err)
}

func (s *run) instantiate(name string) bridge.Module {
	s.stage, s.instance = "link/start", name
	m, err := s.r.InstantiateModule(s.ctx, s.cm, bridge.NewModuleConfig().WithName(name))
	must(err)
	check(m.Name() == name && !m.IsClosed(), "invalid instance %s", name)
	emit("instantiate", fields{"instance": name, "module": fmt.Sprintf("%T", m)})
	return m
}

func (s *run) closeInstance(m bridge.Module) {
	s.stage, s.instance = "close", m.Name()
	must(m.Close(s.ctx))
	check(m.IsClosed() && s.r.Module(m.Name()) == nil, "instance %s still open or named", m.Name())
	emit("close", fields{"instance": m.Name()})
}

func (s *run) function(m bridge.Module, name string) bridge.Function {
	f := m.ExportedFunction(name)
	check(f != nil, "%s missing %q", m.Name(), name)
	must(bridge.CheckFunction(s.mode, f))
	emit("dispatcher", fields{"instance": m.Name(), "export": name, "index": f.Definition().Index(), "type": fmt.Sprintf("%T", f)})
	return f
}

func (s *run) execute() {
	s.ctx = context.Background()
	s.seq = -1
	defer func() {
		if e := recover(); e != nil {
			emit("failure", fields{"stage": s.stage, "instance": s.instance, "case": s.seq, "error": fmt.Sprint(e), "input": filepath.Base(s.file), "stack": string(debug.Stack())})
			os.Exit(1)
		}
	}()
	s.stage = "input"
	b := read(s.file)
	var err error
	s.cfg, err = bridge.Config(s.mode)
	must(err)
	if s.pages != 0 {
		check(s.mode == "W-C" && s.pages == 256, "invalid memory configuration")
		s.cfg = s.cfg.WithMemoryLimitPages(uint32(s.pages))
	}
	emit("input", fields{"mode": s.mode, "task": s.task, "file": filepath.Base(s.file), "bytes": len(b), "sha256": fmt.Sprintf("%x", sha256.Sum256(b)), "limit_pages": s.pages})
	s.stage = "runtime"
	s.r = bridge.NewRuntimeWithConfig(s.ctx, s.cfg)
	if s.task == "dispatch" {
		s.ctx = diagnosticContext(s)
	}
	s.stage = "decode/validate/compile"
	s.cm, err = s.r.CompileModule(s.ctx, b)
	if s.task == "raw" {
		check(s.mode == "L-Q", "raw control is specific to jit/wasm")
		if err != nil {
			emit("rejection", fields{"stage": "decode", "error": err.Error(), "type": fmt.Sprintf("%T", err)})
			check(err.Error() == "malformed module: offset 0xb: malformed function type", "unexpected raw rejection %v", err)
		} else {
			must(s.cm.Close(s.ctx))
			panic("raw control was unexpectedly accepted")
		}
	} else {
		must(err)
		emit("compile", fields{"imports": len(s.cm.ImportedFunctions()), "exports": len(s.cm.ExportedFunctions())})
		switch s.task {
		case "probe", "wrong-hash":
			s.probe()
		case "bindings":
			s.bindings()
		case "wrap":
			s.wrap()
		case "roundtrip", "strict", "wrong-low":
			s.roundtrip()
		case "business", "dispatch":
			s.business()
		case "memory":
			s.memory()
		default:
			panic("unknown task " + s.task)
		}
		s.stage = "compiled close"
		must(s.cm.Close(s.ctx))
	}
	s.stage = "runtime close"
	must(s.r.Close(s.ctx))
	emit("closed", fields{"runtime": true, "compiled": s.cm != nil})
}

func main() {
	var s run
	flag.StringVar(&s.mode, "mode", "", "W-C, L-I, L-C or L-Q")
	flag.StringVar(&s.task, "task", "", "business, dispatch, memory, probe, wrong-hash, bindings, roundtrip, strict, wrong-low, wrap or raw")
	flag.StringVar(&s.file, "input", "", "trusted Wasm file")
	flag.StringVar(&s.aux, "aux", "", "cases or manifest")
	flag.UintVar(&s.pages, "pages", 0, "0 for default, 256 for W-C limit")
	flag.Parse()
	s.execute()
}
