package main

import (
	"errors"
	"fmt"
	"runtime"
	"time"

	"github.com/go-quickjs/go-quickjs/wasm"
	"github.com/go-quickjs/go-quickjs/wasm/internal/engine"
)

func objects(r wasm.Runtime, mod wasm.CompiledModule) {
	m := open(r, mod, "objects")
	snapshot("started", m)
	size := func() int32 { return int32(m.ExportedGlobal("size").Get()) }
	const n = 100000
	must(action(m, "fill", n, 0))
	check(size() == 0, "discarded entries visible")
	snapshot("discarded", m)
	err := action(m, "fill", n, 1)
	kept := size()
	q := row{"requested": n, "committed": kept, "closed": m.IsClosed(), "memory_limit": errors.Is(err, wasm.ErrMemoryLimit)}
	if err != nil {
		q["error"], q["type"] = err.Error(), fmt.Sprintf("%T", err)
	}
	emit("hoard", q)
	snapshot("retained", m)
	if *objBudget == 0 {
		must(err)
		check(kept == n, "default budget retained %d", kept)
	} else {
		check(errors.Is(err, wasm.ErrMemoryLimit) && kept > 0 && kept < n, "expected partial state with ErrMemoryLimit, got %v", err)
	}
	runtime.GC()
	check(!m.IsClosed() && value(m, "check") == 0, "retained list damaged")
	must(action(m, "release"))
	check(size() == 0 && value(m, "check") == 0, "release")
	must(action(m, "fill", n, 0))
	must(action(m, "fill", 3, 1))
	check(size() == 3 && value(m, "check") == 0, "budget recovery")
	snapshot("recovered", m)
	closeInstance(r, m)
}

func code(r wasm.Runtime, mod wasm.CompiledModule) {
	m := open(r, mod, "cold")
	snapshot("started", m)
	run := func(i int) {
		n := int32(23 + i)
		f := fmt.Sprintf("f%d", i)
		check(value(m, f, n) == n*17+int32(i), "bad code result %s", f)
	}
	// First exceed available space. Keep f0 hot between passes and
	// exercise f23 after two complete 50 ms clock epochs have elapsed.
	epoch := time.Now()
	for i := range 24 {
		run(i)
	}
	snapshot("pressure", m)
	first := engine.ReadJITStats()
	for range 5 {
		run(0)
		time.Sleep(32 * time.Millisecond)
	}
	run(0)
	snapshot("hot-f0", m)
	run(23)
	snapshot("retry-f23", m)
	after := engine.ReadJITStats()
	for range 5 {
		run(0)
		time.Sleep(32 * time.Millisecond)
	}
	run(0)
	for i := 1; i < 23; i++ {
		run(i)
	}
	snapshot("revisit", m)
	last := engine.ReadJITStats()
	emit("budget-window", row{"elapsed_ns": time.Since(epoch).Nanoseconds(), "compiled_pressure": first.Compiled,
		"compiled_retry": after.Compiled, "compiled_final": last.Compiled, "dropped": last.Dropped})
	if *mode == "J-C" {
		if *jitBudget == 0 {
			check(last.Compiled == 24 && last.Dropped == 0 && last.Interpreted == 0, "default budget %+v", last)
		} else {
			check(first.Refused[engine.RefuseBudget] > 0 && first.Interpreted > 0, "budget fallback unobserved")
			if *jitBudget < 1024 {
				check(last.Compiled == 0 && last.Interpreted == 24, "tiny budget %+v", last)
			} else {
				check(first.Compiled > 0 && after.Compiled > first.Compiled && last.Compiled > after.Compiled && last.Dropped > 0,
					"recompile or drop unobserved: first=%d after=%d final=%d dropped=%d", first.Compiled, after.Compiled, last.Compiled, last.Dropped)
			}
		}
	}
	closeInstance(r, m)
}

func startFailure(r wasm.Runtime, mod wasm.CompiledModule) {
	if diag != nil {
		diag.install()
	}
	for i := range 2 {
		stage = fmt.Sprintf("start failed instance trial %d", i)
		m, err := r.InstantiateModule(ctx, mod, wasm.NewModuleConfig().WithName("failed"))
		q := trap(err, "unreachable", 0)
		q["attempt"] = i
		check(m == nil && r.Module("failed") == nil, "start published module")
		emit("start-rejected", q)
		if diag != nil {
			g := diag.last
			check(diag.where == "start-error" && g.active == 1 && len(g.objects) == 1 && g.objects[0].first == 42, "start global was not observed")
			watch("failed-start", pair{g.objects[0].ptr}, pair{})
		}
		runtime.GC()
		snapshot(fmt.Sprintf("attempt-%d", i), nil)
	}
}

func small(r wasm.Runtime, mod wasm.CompiledModule) {
	m := open(r, mod, "small")
	snapshot("started", m)
	stage = "instance small call 0 one"
	vals, err := invoke(m, "one")
	q := row{"closed": m.IsClosed(), "memory_limit": errors.Is(err, wasm.ErrMemoryLimit), "result": vals}
	if err != nil {
		q["error"], q["type"] = err.Error(), fmt.Sprintf("%T", err)
	}
	emit("small", q)
	snapshot("result", m)
	if err == nil {
		check(len(vals) == 1 && vals[0] == 42, "unexpected result")
	} else {
		check(*objBudget > 0 && errors.Is(err, wasm.ErrMemoryLimit), "unexpected failure %v", err)
	}
	check(!m.IsClosed(), "closed after allocation")
	closeInstance(r, m)
}

// One P keeps the optimizer synchronous without overriding any threshold.
func tiers(r wasm.Runtime, mod wasm.CompiledModule) {
	check(runtime.GOMAXPROCS(0) == 1, "tiers requires one P")
	m := open(r, mod, "tier")
	snapshot("started", m)
	for i := range 256 {
		seed := int32(57 + i)
		check(value(m, "work", 4096, seed) == step(seed, 4096), "tier checksum %d", i)
		if i == 0 || i == 127 || i == 255 {
			snapshot(fmt.Sprintf("work-%d", i+1), m)
		}
	}
	st := engine.ReadJITStats()
	check(st.Compiled > 0 && st.Interpreted == 0 && st.InstrExits == 0 && len(st.Refused) == 0, "baseline missing")
	if *jitBudget == 0 {
		check(st.Optimized > 0, "optimizer not reached")
	} else {
		check(st.OptRefused[engine.RefuseBudget] > 0 && st.Optimized == 0, "expected optimizing-tier refusal")
	}
	closeInstance(r, m)
}
