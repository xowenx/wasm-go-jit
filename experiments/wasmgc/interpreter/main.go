// Run the two P14 inputs with an explicit Wasm interpreter.
// The Go toolchain builds this host once. It never compiles guest functions.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"runtime"
	"strings"

	"github.com/tetratelabs/wazero"
	"github.com/tetratelabs/wazero/api"
	"github.com/tetratelabs/wazero/experimental"
)

type call struct {
	Instance int
	Name     string
	Args     []int32
	Want     int32
}

func must(err error) {
	if err != nil {
		panic(err)
	}
}

func invoke(ctx context.Context, m api.Module, name string, args ...int32) (int32, error) {
	fn := m.ExportedFunction(name)
	if fn == nil {
		panic("missing export " + name)
	}
	inputs := make([]uint64, len(args))
	for i, v := range args {
		inputs[i] = uint64(uint32(v))
	}
	out, err := fn.Call(ctx, inputs...)
	if err != nil {
		return 0, err
	}
	if len(out) != 1 {
		panic("unexpected result count for " + name)
	}
	return int32(out[0]), nil
}

func verify(ctx context.Context, r wazero.Runtime, file string, traps bool, cases []call) {
	raw, err := os.ReadFile(file)
	must(err)
	mod, err := r.CompileModule(ctx, raw)
	must(err)
	defer func() { must(mod.Close(ctx)) }()
	instantiate := func(name string) api.Module {
		m, err := r.InstantiateModule(ctx, mod, wazero.NewModuleConfig().WithName(name))
		must(err)
		return m
	}
	read := func(m api.Module, i int32) int32 {
		n, err := invoke(ctx, m, "used", i)
		must(err)
		return n
	}
	instances := [2]api.Module{instantiate("left"), instantiate("right")}
	for _, m := range instances {
		if read(m, 0) != 0 {
			panic("invalid initial state")
		}
		if (m.ExportedFunction("trap_access") != nil) != traps {
			panic("unexpected trap export")
		}
	}
	leftStorage, rightStorage := observe(instances[0]), observe(instances[1])
	runtime.GC()
	if !leftStorage.check(true) || !rightStorage.check(true) {
		panic("expected live storage on both instances")
	}
	for i, c := range cases {
		got, err := invoke(ctx, instances[c.Instance], c.Name, c.Args...)
		if err != nil || got != c.Want {
			panic(fmt.Sprintf("%s case %d instance %d %s%v: got %d, error %v, want %d", file, i, c.Instance, c.Name, c.Args, got, err, c.Want))
		}
		if i == 12 || i%256 == 255 {
			runtime.GC()
		}
	}
	right := instances[1]
	var saved [32]int32
	for i := range saved {
		saved[i] = read(right, int32(i))
	}
	if read(instances[0], 31) == 0 {
		panic("expected populated left instance")
	}
	trapCount := 0
	if traps {
		for _, idx := range []int32{32, -1} {
			_, err := invoke(ctx, right, "trap_access", idx)
			if err == nil || !strings.Contains(strings.SplitN(err.Error(), "\n", 2)[0], "out of bounds") {
				panic(fmt.Sprintf("unexpected trap for %d: %v", idx, err))
			}
			trapCount++
			runtime.GC()
			for _, j := range []int32{1, 31} {
				got, err := invoke(ctx, right, "trap_access", j)
				must(err)
				if got != saved[j] || read(right, j) != saved[j] {
					panic("state changed after trap")
				}
			}
		}
	}
	// Retire one instance, reuse its name and compiled module, and check all cells.
	must(instances[0].Close(ctx))
	instances[0] = nil
	checkLifetime(leftStorage, rightStorage, right)
	replacement := instantiate("left")
	v, err := invoke(ctx, replacement, "reserve", 0, 7, 9)
	must(err)
	if v != 7 {
		panic("fresh reserve failed")
	}
	for i, want := range saved {
		var fresh int32
		if i == 0 {
			fresh = 7
		}
		if read(replacement, int32(i)) != fresh || read(right, int32(i)) != want {
			panic(fmt.Sprintf("instance state mismatch at %d", i))
		}
	}
	must(replacement.Close(ctx))
	must(right.Close(ctx))
	fmt.Printf("PASS engine=interpreter bytes=%d cases=%d bounds_traps=%d reinstantiate=true isolated_cells=%d weak_retired=2/2 weak_live=2/2\n", len(raw), len(cases), trapCount, len(saved))
}

func main() {
	if len(os.Args) != 6 {
		panic("usage: probe cases.json original.wasm trap.wasm nodes.wasm explicit-rec.wasm")
	}
	data, err := os.ReadFile(os.Args[1])
	must(err)
	var plan struct{ Cases []call }
	must(json.Unmarshal(data, &plan))
	if len(plan.Cases) != 1602 {
		panic("unexpected P14 case count")
	}
	ctx := context.Background()
	cfg := wazero.NewRuntimeConfigInterpreter().WithCoreFeatures(api.CoreFeaturesV2 | experimental.CoreFeaturesGC)
	r := wazero.NewRuntimeWithConfig(ctx, cfg)
	defer func() { must(r.Close(ctx)) }()
	verify(ctx, r, os.Args[2], false, plan.Cases)
	verify(ctx, r, os.Args[3], true, plan.Cases)
	checkImplicitRec(ctx, r, os.Args[4])
	verifyCycles(ctx, r, os.Args[5])
}
