package main

import (
	"context"
	"os"
	"runtime"
	"testing"

	"github.com/tetratelabs/wazero"
)

// Exercise reference writes from ordinary Go helpers while a separate
// goroutine repeatedly requests collection. All calls share one instance.
func TestConcurrentMarking(t *testing.T) {
	prev := runtime.GOMAXPROCS(2)
	defer runtime.GOMAXPROCS(prev)
	ctx := context.Background()
	r := wazero.NewRuntimeWithConfig(ctx, wazero.NewRuntimeConfigCompiler().WithCloseOnContextDone(true).WithMemoryLimitPages(16))
	defer r.Close(ctx)
	f := new(frame)
	f.register(ctx, r)
	_, e := r.NewHostModuleBuilder("env").NewFunctionBuilder().WithFunc(func(i uint32) {
		must(f.slots[3] == nil, "retained temporary")
		if i == 1 || i == 3 {
			var n *node
			if i == 1 {
				n = f.slots[1]
			} else {
				n = f.slots[2]
			}
			must(n != nil && n.next != nil && n.next.next == n, "broken cycle")
		}
		if i >= 5 {
			must(f.slots == [4]*node{}, "missed a dead root")
		}
	}).Export("phase").Instantiate(ctx)
	check(e)
	code, e := os.ReadFile("lowered.wasm")
	check(e)
	m, e := r.Instantiate(ctx, code)
	check(e)
	fn := m.ExportedFunction("probe")
	stop := make(chan struct{})
	result := make(chan int, 1)
	go func() {
		count := 0
		for {
			select {
			case <-stop:
				result <- count
				return
			default:
			}
			runtime.GC()
			count++
		}
	}()
	defer close(stop)
	const calls = 5000
	for i := 0; i < calls; i++ {
		f.count = 0
		s := [2]uint64{5, 0}
		check(fn.CallWithStack(ctx, s[:]))
		if f.count != 2 || s[0] != 42 || f.slots != [4]*node{} {
			t.Fatal("bad roots or result", i)
		}
	}
	stop <- struct{}{}
	count := <-result
	if count == 0 {
		t.Fatal("no GC observed")
	}
	if !checkGone(f.watch) {
		t.Fatal("unexpected reference retained")
	}
	t.Logf("%d calls, %d allocations of guest nodes, %d forced GC requests", calls, calls*2, count)
}
