// Compare two execution paths for one fixed, trusted, numeric Wasm module.
// The host invokes each public entry point in an otherwise identical loop.
package main

import (
	"context"
	"crypto/sha256"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"plugin"
	"runtime"
	"strconv"
	"time"

	"github.com/tetratelabs/wazero"
)

const digest = "798afb0d98a8d91e30597abc971783fbfcc4ea2e0cf795d8c3ffb96cb173643c"

type mixFunc func(int32, int32) int32
type engine struct {
	name  string
	mix   mixFunc
	close func()
}

func must(err error) {
	if err != nil {
		panic(err)
	}
}
func check(ok bool, what string) {
	if !ok {
		panic(what)
	}
}
func input() []byte {
	raw, err := os.ReadFile("mix.wasm")
	must(err)
	check(fmt.Sprintf("%x", sha256.Sum256(raw)) == digest, "unexpected fixture")
	return raw
}
func reference(x, n int32) int32 {
	if n < 1 {
		panic("need a positive iteration count")
	}
	v := uint32(x)
	for ; n > 0; n-- {
		v = v*1664525 + 1013904223
	}
	return int32(v)
}
func initWazero(raw []byte) engine {
	ctx := context.Background()
	start := time.Now()
	rt := wazero.NewRuntimeWithConfig(ctx, wazero.NewRuntimeConfigCompiler())
	init := time.Now()
	module, err := rt.CompileModule(ctx, raw)
	must(err)
	compiled := time.Now()
	instance, err := rt.InstantiateModule(ctx, module, wazero.NewModuleConfig())
	must(err)
	f := instance.ExportedFunction("mix")
	check(f != nil, "wazero export")
	var slots [2]uint64
	mix := func(x, n int32) int32 {
		slots[0], slots[1] = uint64(uint32(x)), uint64(uint32(n))
		must(f.CallWithStack(ctx, slots[:]))
		return int32(slots[0])
	}
	finish("wazero", mix, start, init, compiled, compiled)
	return engine{"wazero", mix, func() { must(rt.Close(ctx)) }}
}

func initGo(dir, linker string) engine {
	cfg := filepath.Join(dir, "deps.cfg")
	obj := filepath.Join(dir, "mix.a")
	lib := filepath.Join(dir, "mix.so")
	pkg := "example.org/wasmjitlab/mix"
	path, err := filepath.Abs("mix.wasm")
	must(err)
	start := time.Now()
	compiler, err := plugin.Open(filepath.Join(dir, "ircompile.so"))
	must(err)
	sym, err := compiler.Lookup("Compile")
	must(err)
	compile := sym.(func([]string, string))
	init := time.Now()
	compile([]string{"-o", obj, "-p", pkg, "-lang=go1.27", "-complete", "-installsuffix", "dynlink",
		"-goversion", runtime.Version(), "-dynlink", "-importcfg", cfg, "-pack", filepath.Join(dir, "guest.go")}, path)
	compiled := time.Now()
	link := exec.Command(linker, "-o", lib, "-importcfg", cfg, "-installsuffix", "dynlink",
		"-pluginpath", pkg, "-buildmode=plugin", "-w", "-extld=gcc", obj)
	link.Stderr = os.Stderr
	must(link.Run())
	linked := time.Now()
	module, err := plugin.Open(lib)
	must(err)
	entry, err := module.Lookup("Mix")
	must(err)
	mix := entry.(func(int32, int32) int32)
	finish("go", mix, start, init, compiled, linked)
	return engine{"go", mix, func() {}}
}

func finish(name string, f mixFunc, start, init, compiled, linked time.Time) {
	got := f(123, 1)
	end := time.Now()
	check(got == reference(123, 1), "wrong first result")
	fmt.Printf("first engine=%s setup_ns=%d compile_ns=%d link_ns=%d load_call_ns=%d total_ns=%d\n",
		name, init.Sub(start).Nanoseconds(), compiled.Sub(init).Nanoseconds(), linked.Sub(compiled).Nanoseconds(),
		end.Sub(linked).Nanoseconds(), end.Sub(start).Nanoseconds())
}
func main() {
	if len(os.Args) != 4 {
		panic("compare WORKDIR LINKER ROUND")
	}
	round, err := strconv.Atoi(os.Args[3])
	must(err)
	dir, linker := os.Args[1], os.Args[2]
	raw := input()
	fmt.Printf("round id=%d go=%s platform=%s/%s bytes=%d sha256=%s\n", round, runtime.Version(), runtime.GOOS, runtime.GOARCH, len(raw), digest)
	var pair [2]engine
	if round%2 == 1 {
		pair[0] = initWazero(raw)
		pair[1] = initGo(dir, linker)
	} else {
		pair[0] = initGo(dir, linker)
		pair[1] = initWazero(raw)
	}
	for _, e := range pair {
		defer e.close()
		for _, x := range []int32{-2147483648, -1, 0, 123, 2147483647} {
			for _, n := range []int32{1, 2, 3, 41, 256, 4097, 65535} {
				check(e.mix(x, n) == reference(x, n), "numeric mismatch")
			}
		}
	}
	// The return from each call seeds the next one. Check the whole chain
	// against an independently written Go reference, outside the timed loop.
	for _, test := range []struct{ steps, calls int32 }{{1, 1000000}, {256, 50000}, {1000000, 16}} {
		want := reference(123, test.steps*test.calls)
		for _, e := range pair {
			runtime.GC()
			x := int32(123)
			start := time.Now()
			for remaining := test.calls; remaining > 0; remaining-- {
				x = e.mix(x, test.steps)
			}
			elapsed := time.Since(start)
			check(x == want, "batch result mismatch")
			fmt.Printf("warm engine=%s steps=%d calls=%d total_ns=%d result=%d\n", e.name, test.steps, test.calls, elapsed.Nanoseconds(), x)
		}
	}
	fmt.Println("PASS")
}
