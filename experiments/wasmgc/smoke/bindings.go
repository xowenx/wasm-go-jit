package main

import (
	"context"
	"encoding/json"
	"fmt"
	"slices"
	"strings"

	"wasmgc/smoke/bridge"
)

type entry struct {
	Module, Name    string
	Params, Results []string
	Operation       string
}
type manifest struct {
	Version string
	Imports []entry
}
type binding struct {
	entry
	fn func(*frame, context.Context, []uint64)
}
type host struct {
	version   string
	imports   []binding
	callbacks int
}

func newHost() *host {
	i, ii, none := []string{"i32"}, []string{"i32", "i32"}, []string{}
	return &host{version: "shadow-stack/1", imports: []binding{
		{entry{"env", "phase", i, none, "observe"}, (*frame).phase},
		{entry{"heap", "new", ii, i, "allocate"}, (*frame).allocate},
		{entry{"heap", "link", ii, none, "store-next"}, (*frame).link},
		{entry{"heap", "value", i, i, "load-value"}, (*frame).value},
		{entry{"heap", "next", i, i, "load-next"}, (*frame).next},
		{entry{"heap", "put", ii, i, "assign-local"}, (*frame).put},
	}}
}

func types(names []string) []byte {
	var out []byte
	for _, v := range names {
		switch v {
		case "i32":
			out = append(out, bridge.I32)
		case "i64":
			out = append(out, bridge.I64)
		default:
			panic("unknown fixture type " + v)
		}
	}
	return out
}

// Compare three independent sources before publishing any host module:
// public runtime import metadata, the ABI sidecar and the host implementations.
func (h *host) validate(m manifest, imports []bridge.FunctionDefinition) error {
	if m.Version != h.version {
		return fmt.Errorf("ABI %q, host %q", m.Version, h.version)
	}
	if len(imports) != len(m.Imports) || len(imports) != len(h.imports) {
		return fmt.Errorf("imports guest=%d manifest=%d host=%d", len(imports), len(m.Imports), len(h.imports))
	}
	for i, d := range imports {
		mod, name, ok := d.Import()
		sp, b := m.Imports[i], h.imports[i]
		if !ok || sp.Module != mod || sp.Name != name || b.Module != mod || b.Name != name {
			return fmt.Errorf("import[%d] guest=%s.%s manifest=%s.%s host=%s.%s", i, mod, name, sp.Module, sp.Name, b.Module, b.Name)
		}
		if !slices.Equal(sp.Params, b.Params) || !slices.Equal(d.ParamTypes(), types(b.Params)) {
			return fmt.Errorf("import[%d] %s.%s params guest=%x manifest=%v host=%v", i, mod, name, d.ParamTypes(), sp.Params, b.Params)
		}
		if !slices.Equal(sp.Results, b.Results) || !slices.Equal(d.ResultTypes(), types(b.Results)) {
			return fmt.Errorf("import[%d] %s.%s results guest=%x manifest=%v host=%v", i, mod, name, d.ResultTypes(), sp.Results, b.Results)
		}
		if b.fn == nil || sp.Operation != b.Operation {
			return fmt.Errorf("import[%d] %s.%s operation %q, host %q", i, mod, name, sp.Operation, b.Operation)
		}
	}
	return nil
}

func (s *run) register(r bridge.Runtime, h *host, mod string) (bridge.Module, error) {
	s.stage = "host build"
	b := r.NewHostModuleBuilder(mod)
	for _, op := range h.imports {
		if op.Module != mod {
			continue
		}
		fn := bridge.GoModuleFunc(func(ctx context.Context, m bridge.Module, stack []uint64) {
			h.callbacks++
			s.stack()
			f, ok := ctx.Value(frameKey{}).(*frame)
			check(ok && f.owner == m, "missing or foreign frame in %s.%s", op.Module, op.Name)
			op.fn(f, ctx, stack)
			f.peak = max(f.peak, f.roots())
		})
		b.NewFunctionBuilder().WithGoModuleFunction(fn, types(op.Params), types(op.Results)).Export(op.Name)
	}
	cm, err := b.Compile(s.ctx)
	must(err)
	defs := cm.ExportedFunctions()
	n := 0
	for _, op := range h.imports {
		if op.Module != mod {
			continue
		}
		d := defs[op.Name]
		check(d != nil && slices.Equal(d.ParamTypes(), types(op.Params)) && slices.Equal(d.ResultTypes(), types(op.Results)), "host signature %s.%s", mod, op.Name)
		n++
	}
	check(n == len(defs), "unexpected host exports in %s", mod)
	s.stage = "host registration"
	m, err := r.InstantiateModule(s.ctx, cm, bridge.NewModuleConfig().WithName(mod))
	emit("host", fields{"module": mod, "exports": n, "compile": true, "registered": err == nil, "error": fmt.Sprint(err)})
	// Runtime.Close closes live host modules. The compiled handle can be
	// released now: instances retain their code until they are closed.
	must(cm.Close(s.ctx))
	return m, err
}

func (s *run) install() (*host, manifest) {
	s.stage = "binding check"
	var m manifest
	must(json.Unmarshal(read(s.aux), &m))
	h := newHost()
	must(h.validate(m, s.cm.ImportedFunctions()))
	emit("manifest", fields{"version": m.Version, "imports": m.Imports})
	for _, mod := range []string{"env", "heap"} {
		_, err := s.register(s.r, h, mod)
		must(err)
	}
	check(h.callbacks == 0, "registration called a helper")
	return h, m
}

// Deliberately vary only one aspect of the host offer, never the guest bytes.
func badHost(which string) *host {
	h := newHost()
	switch which {
	case "missing":
		h.imports = h.imports[:5]
	case "module":
		h.imports[0].Module = "other"
	case "name":
		h.imports[3].Name = "other"
	case "params":
		h.imports[3].Params = []string{"i64"}
	case "results":
		h.imports[3].Results = []string{"i64"}
	case "version":
		h.version = "shadow-stack/2"
	case "swap":
		v, n := &h.imports[3], &h.imports[4]
		v.fn, n.fn = n.fn, v.fn
		v.Operation, n.Operation = n.Operation, v.Operation
	default:
		panic("unknown negative control")
	}
	return h
}

// Bypass just the sidecar check in an isolated runtime to measure the native
// linker's own behavior. Never call any mismatched signature.
func (s *run) linkControl(which string) {
	r := bridge.NewRuntimeWithConfig(s.ctx, s.cfg)
	defer func() { must(r.Close(s.ctx)) }()
	h := badHost(which)
	for _, mod := range []string{h.imports[0].Module, "heap"} {
		_, err := s.register(r, h, mod)
		must(err)
	}
	s.stage = "decode/validate/compile"
	cm, err := r.CompileModule(s.ctx, read(s.file))
	must(err)
	defer func() { must(cm.Close(s.ctx)) }()
	s.stage = "link"
	g, err := r.InstantiateModule(s.ctx, cm, bridge.NewModuleConfig().WithName("invalid"))
	emit("link-control", fields{"control": which, "error": fmt.Sprint(err), "callbacks": h.callbacks, "linked": err == nil})
	if which != "swap" {
		check(err != nil && g == nil && r.Module("invalid") == nil && h.callbacks == 0, "bad link accepted or callback observed: %s", which)
		return
	}
	// Same signatures really do link. Observe what the actual functions do.
	must(err)
	s.stage, s.seq, s.instance = "call", 0, g.Name()
	f := &frame{owner: g}
	o := callProbe(s.ctx, s.function(g, "probe"), f, 4096, 0)
	emit("swap-control", fields{"instance": g.Name(), "case": 0, "ops": f.ops, "error": fmt.Sprint(o.err), "roots_at_return": o.roots, "result": o.out, "roots_after": f.roots(), "callbacks": h.callbacks})
	check(strings.Join(f.ops, " ") == trapOps+" put value put" && o.err != nil && strings.HasPrefix(o.err.Error(), "invalid slot assignment 17 to 2") && f.roots() == 0, "same-signature misbinding undetected")
	must(g.Close(s.ctx))
}

func (s *run) bindings() {
	h, m := s.install()
	live := s.openProbe("live")
	live.call(s, s.ctx, 0, false, nil)
	for i, which := range []string{"missing", "module", "name", "params", "results", "version", "swap"} {
		s.stage = "binding check"
		invalid := badHost(which)
		before := h.callbacks
		err := invalid.validate(m, s.cm.ImportedFunctions())
		emit("negative", fields{"control": which, "error": fmt.Sprint(err), "callbacks": invalid.callbacks, "old_callbacks": h.callbacks - before})
		check(err != nil && invalid.callbacks == 0 && h.callbacks == before, "wrong binding admitted: %s", which)
		if which != "version" {
			s.linkControl(which)
		}
		live.call(s, s.ctx, i+1, false, nil)
	}
	for i, mod := range []string{"env", "heap"} {
		before := h.callbacks
		m, err := s.register(s.r, h, mod)
		check(err != nil && m == nil && h.callbacks == before, "duplicate host accepted or called")
		live.call(s, s.ctx, 8+i, false, nil)
	}
	s.closeInstance(live.m)
	emit("bindings", fields{"negative": 7, "native_link_rejected": 5, "native_swap_detected": true, "duplicate_rejected": 2, "live_calls": 10, "callbacks": h.callbacks})
}
