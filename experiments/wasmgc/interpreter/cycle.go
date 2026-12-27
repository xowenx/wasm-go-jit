package main

import (
	"context"
	"fmt"
	"os"
	"reflect"
	"runtime"
	"strings"
	"weak"

	"github.com/tetratelabs/wazero"
	"github.com/tetratelabs/wazero/api"
)

// Watch the two backing stores in nodes.wasm. No reference escapes this
// function except the weak pointers. Check the graph, not just its size.
//
//go:noinline
func observeCycle(m api.Module) observed {
	roots := rootTable(m)
	if len(roots) != 2 {
		panic(fmt.Sprintf("expected two node roots, got %d", len(roots)))
	}
	fields := func(node any) []any { return reflect.ValueOf(node).Elem().FieldByName("Fields").Interface().([]any) }
	for _, node := range roots {
		a := fields(node)
		b := fields(a[1])
		if a[1] == node || b[1] != node {
			panic("broken node cycle")
		}
		return observed{weak.Make(&a[0]), weak.Make(&b[0])}
	}
	panic("missing node roots")
}

func verifyCycles(ctx context.Context, r wazero.Runtime, file string) {
	raw, err := os.ReadFile(file)
	must(err)
	var phase int32
	var cycle observed
	var atDrop int
	recovering := false
	onPhase := func(_ context.Context, m api.Module, n int32) {
		phase++
		if phase != n {
			panic("unexpected phase order")
		}
		if n == 1 && !recovering {
			cycle = observeCycle(m)
		}
		runtime.GC()
		if n <= 4 && !recovering && !cycle.check(true) {
			panic("lost live node")
		}
		if n == 5 {
			atDrop = len(rootTable(m))
		}
	}
	host, err := r.NewHostModuleBuilder("env").NewFunctionBuilder().WithFunc(onPhase).Export("phase").Instantiate(ctx)
	must(err)
	defer func() { must(host.Close(ctx)) }()
	m, err := r.Instantiate(ctx, raw)
	must(err)
	defer func() { must(m.Close(ctx)) }()
	hash := uint32(123)
	success := func() {
		phase = 0
		const n = 4096
		got, err := invoke(ctx, m, "probe", n, 0)
		must(err)
		for i := 0; i < 3*n; i++ {
			hash = hash*1664525 + 1013904223
		}
		if got != 42 || phase != 6 || uint32(m.ExportedGlobal("hash").Get()) != hash {
			panic("cycle result, phase or hash mismatch")
		}
		if len(rootTable(m)) != 0 {
			panic("normal return has stale roots")
		}
		if !recovering {
			checkReleased(cycle)
		}
		runtime.KeepAlive(m)
	}
	success()
	dropRoots := atDrop
	// trap=1 happens just after linking the cycle, before any phase callback.
	// Record retention without forcing a sweep or invoking a guest helper.
	phase = 0
	first, peak, last, peakAt := 0, 0, 0, 0
	var trapped observed
	for i := 1; i <= 512; i++ {
		_, err = invoke(ctx, m, "probe", 5, 1)
		if err == nil || !strings.Contains(strings.SplitN(err.Error(), "\n", 2)[0], "unreachable") || phase != 0 {
			panic(fmt.Sprintf("unexpected trap %d: %v", i, err))
		}
		last = len(rootTable(m))
		if i == 1 {
			first = last
			if first == 2 {
				trapped = observeCycle(m)
				runtime.GC()
				if !trapped.check(true) {
					panic("lost rooted trap cycle")
				}
			}
		}
		if last > peak {
			peak, peakAt = last, i
		}
	}
	// At the first callback the table may still hold old trapped nodes.
	// Observe those separately; the result, hash and post-return sweep are checked again.
	recovering = true
	success()
	if first == 2 {
		checkReleased(trapped)
	}
	runtime.KeepAlive(m)
	fmt.Printf("PASS nodes=explicit-rec phase5_roots=%d normal_return_roots=0 weak_cleared=2/2 traps=512 first_roots=%d peak_roots=%d peak_at=%d last_roots=%d recovery_roots=0\n", dropRoots, first, peak, peakAt, last)
}

func checkReleased(o observed) {
	for i := 0; i < 10; i++ {
		runtime.GC()
		if o.check(false) {
			return
		}
	}
	panic("did not observe both cycle backing stores clear within 10 GC cycles")
}

// This is a separate negative control for the pinned interpreter. The original
// and explicit-rec inputs are tested independently, with no engine fallback.
func checkImplicitRec(ctx context.Context, r wazero.Runtime, file string) {
	raw, err := os.ReadFile(file)
	must(err)
	mod, err := r.CompileModule(ctx, raw)
	if err == nil {
		must(mod.Close(ctx))
		panic("implicit recursion accepted; re-evaluate the recorded decoder limitation")
	}
	if !strings.Contains(err.Error(), "unknown type index 0 in field[1]") {
		panic(err)
	}
	fmt.Printf("KNOWN-REJECT nodes=implicit-rec stage=decode error=%q\n", err)
}
