//go:build linux && amd64

package main

import (
	"context"
	"fmt"
	"os"
	"runtime"
	"sync"
	"syscall"
	"time"

	"github.com/tetratelabs/wazero"
	"github.com/tetratelabs/wazero/api"
)

const iterations uint64 = 120000000
const seed uint64 = 123

var bg = context.Background()
var engine wazero.Runtime
var cm wazero.CompiledModule
var expected uint32

func check(e error) {
	if e != nil {
		panic(e)
	}
}
func must(b bool) {
	if !b {
		panic("check failed")
	}
}
func read(path string) []byte { b, e := os.ReadFile("wasm/" + path + ".wasm"); check(e); return b }
func inst() api.Module {
	m, e := engine.InstantiateModule(bg, cm, wazero.NewModuleConfig().WithName(""))
	check(e)
	return m
}
func work(f api.Function, ctx context.Context) error {
	s := [2]uint64{iterations, seed}
	err := f.CallWithStack(ctx, s[:])
	if err == nil {
		must(uint32(s[0]) == expected)
	}
	return err
}
func ms(t time.Duration) float64 { return float64(t) / 1e6 }
func roundtrip() {
	calls := 0
	_, e := engine.NewHostModuleBuilder("host").NewFunctionBuilder().WithFunc(func(x uint32) uint32 { calls++; runtime.Gosched(); runtime.GC(); return x * 2 }).Export("twice").Instantiate(bg)
	check(e)
	m, e := engine.InstantiateWithConfig(bg, read("bounce"), wazero.NewModuleConfig().WithName(""))
	check(e)
	defer m.Close(bg)
	_, e = m.ExportedFunction("trap").Call(bg)
	must(e != nil)
	v, e := m.ExportedFunction("bounce").Call(bg, 10)
	check(e)
	must(v[0] == 42 && calls == 2 && m.Memory().Size() == 131072)
	fmt.Printf("bounce trap=ok calls=%d result=%d memory=%d\n", calls, v[0], m.Memory().Size())
}

// Measure host timer while the same goroutine is executing Wasm, with a deadline.
func deadline(procs int) {
	runtime.GOMAXPROCS(procs)
	for i := 0; i < 5; i++ {
		m := inst()
		f := m.ExportedFunction("work")
		ready := make(chan time.Duration, 1)
		ctx, cancel := context.WithTimeout(bg, 20*time.Millisecond)
		t := time.Now()
		time.AfterFunc(5*time.Millisecond, func() { ready <- time.Since(t) })
		err := work(f, ctx)
		duration := time.Since(t)
		first := <-ready
		closed := m.IsClosed()
		if err != nil {
			must(ctx.Err() == context.DeadlineExceeded && closed)
		}
		fmt.Printf("timer p=%d round=%d first_ms=%.3f work_ms=%.3f interrupted=%t closed=%t\n", procs, i+1, ms(first), ms(duration), err != nil, closed)
		cancel()
		check(m.Close(bg))
	}
}

// The GC trial has no deadline. Wait for the GC callback AND the work to finish.
func pause() {
	runtime.GOMAXPROCS(2)
	for i := 0; i < 5; i++ {
		m := inst()
		f := m.ExportedFunction("work")
		runtime.GC()
		done := make(chan [2]time.Duration, 1)
		var before, after runtime.MemStats
		runtime.ReadMemStats(&before)
		t := time.Now()
		time.AfterFunc(5*time.Millisecond, func() { started := time.Since(t); runtime.GC(); done <- [2]time.Duration{started, time.Since(t)} })
		check(work(f, bg))
		duration := time.Since(t)
		elapsed := <-done
		runtime.ReadMemStats(&after)
		fmt.Printf("gc p=2 round=%d first_ms=%.3f end_ms=%.3f pause_ms=%.4f work_ms=%.3f gc_count=%d\n", i+1, ms(elapsed[0]), ms(elapsed[1]), float64(after.PauseTotalNs-before.PauseTotalNs)/1e6, ms(duration), after.NumGC-before.NumGC)
		check(m.Close(bg))
	}
}
func processCPU() time.Duration {
	var r syscall.Rusage
	check(syscall.Getrusage(syscall.RUSAGE_SELF, &r))
	return time.Duration(r.Utime.Nano() + r.Stime.Nano())
}

// GOMAXPROCS=1, four separate module instances and no shared mutable Wasm memory.
func load() {
	runtime.GOMAXPROCS(1)
	const n = 4
	for trial := 0; trial < 3; trial++ {
		var modules [n]api.Module
		var ready, done sync.WaitGroup
		start := make(chan struct{})
		ready.Add(n)
		done.Add(n)
		for i := range modules {
			modules[i] = inst()
			go func(f api.Function) { defer done.Done(); ready.Done(); <-start; check(work(f, bg)) }(modules[i].ExportedFunction("work"))
		}
		ready.Wait()
		cpu := processCPU()
		t := time.Now()
		close(start)
		done.Wait()
		d := time.Since(t)
		delta := processCPU() - cpu
		fmt.Printf("load p=1 n=%d round=%d wall_ms=%.3f cpu_ms=%.3f cpu_wall=%.3f\n", n, trial+1, ms(d), ms(delta), float64(delta)/float64(d))
		for _, m := range modules {
			check(m.Close(bg))
		}
	}
}

// This call has no loop: cached lookup, reused params, no external calls.
func short() {
	runtime.GOMAXPROCS(2)
	m := inst()
	defer m.Close(bg)
	f := m.ExportedFunction("used")
	var s [1]uint64
	const n = 25000
	for i := 0; i < 6; i++ {
		t := time.Now()
		for j := 0; j < n; j++ {
			s[0] = 2
			check(f.CallWithStack(bg, s[:]))
			must(s[0] == 0)
		}
		d := time.Since(t)
		if i > 0 {
			fmt.Printf("short p=2 n=%d round=%d ns=%.2f\n", n, i, float64(d)/n)
		}
	}
}
func main() {
	if len(os.Args) != 2 {
		panic("specify mode")
	}
	mode := os.Args[1]
	runtime.GOMAXPROCS(2)
	guard := mode == "pr-on" || mode == "stable-on"
	fmt.Printf("mode=%s Go=%s %s/%s deadline-checks=%t iterations=%d\n", mode, runtime.Version(), runtime.GOOS, runtime.GOARCH, guard, iterations)
	engine = wazero.NewRuntimeWithConfig(bg, wazero.NewRuntimeConfigCompiler().WithCloseOnContextDone(guard).WithMemoryLimitPages(128))
	defer engine.Close(bg)
	var e error
	cm, e = engine.CompileModule(bg, read("limit"))
	check(e)
	expected = uint32(seed)
	for i := uint64(0); i < iterations; i++ {
		expected = expected*1664525 + 1013904223
	}
	roundtrip()
	deadline(1)
	deadline(2)
	pause()
	if mode != "stable-on" {
		load()
	}
	short()
}
