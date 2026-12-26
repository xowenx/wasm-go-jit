package main

import (
	"bytes"
	"context"
	"fmt"
	"os"
	"runtime"
	"strings"
	"time"
	"weak"

	"github.com/tetratelabs/wazero"
	"github.com/tetratelabs/wazero/api"
)

func check(err error) {
	if err != nil {
		panic(err)
	}
}

const n = 50000000
const lostRoot = "intentional stop after missing root control"

type window struct {
	alive         [2]bool
	before, after bool
}
type probe struct {
	f        *frame
	negative bool
	seen     int
	pending  chan window
	samples  []window
}

// Only weak observers are passed to the observer. Never turn a stale integer
// into an address, even in the negative control.
//
//go:noinline
func alive(w [2]weak.Pointer[node]) [2]bool {
	return [2]bool{w[0].Value() != nil, w[1].Value() != nil}
}
func nativeFrame() bool {
	buf := make([]byte, 1<<20)
	l := runtime.Stack(buf, true)
	for _, stack := range bytes.Split(buf[:l], []byte("\n\n")) {
		if bytes.Contains(stack, []byte("[syscall")) && bytes.Contains(stack, []byte("afterGoFunctionCallEntrypointInSyscall")) {
			return true
		}
	}
	if os.Getenv("DUMP_STACKS") != "" {
		fmt.Fprintf(os.Stderr, "%.2200s\n", buf[:l])
	}
	return false
}
func observe(w [2]weak.Pointer[node], done chan window) {
	before := nativeFrame()
	runtime.GC()
	runtime.GC()
	after := nativeFrame()
	done <- window{alive(w), before, after}
}
func (p *probe) phase(i uint32) {
	p.seen++
	must(int(i) == p.seen, "phases out of order")
	if i%2 != 0 {
		must(p.f.count == 2 && p.f.slots[0] == nil && p.f.slots[3] == nil, "bad temporary lifetime")
		must((p.f.slots[1] != nil) == (i == 1) && (p.f.slots[2] != nil) == (i == 3), "bad root set")
		if p.negative && i == 1 {
			p.f.release()
		}
		ch := make(chan window, 1)
		p.pending = ch
		w := p.f.watch
		time.AfterFunc(4*time.Millisecond, func() { observe(w, ch) })
	} else {
		x := <-p.pending
		p.pending = nil
		p.samples = append(p.samples, x)
		if p.negative {
			panic(lostRoot)
		}
	}
}
func (p *probe) invoke(fn api.Function, trap uint64) ([]uint64, error) {
	// Essential on early returns and traps. There is one activation, no reentry.
	defer p.f.release()
	return fn.Call(context.Background(), n, trap)
}
func checkGone(w [2]weak.Pointer[node]) bool {
	for i := 0; i < 5; i++ {
		runtime.GC()
		if alive(w) == ([2]bool{}) {
			return true
		}
	}
	return false
}
func run(round int, negative bool, code []byte) {
	ctx := context.Background()
	cfg := wazero.NewRuntimeConfigCompiler().WithCloseOnContextDone(true).WithMemoryLimitPages(16)
	r := wazero.NewRuntimeWithConfig(ctx, cfg)
	defer r.Close(ctx)
	p := &probe{f: new(frame), negative: negative}
	p.f.register(ctx, r)
	_, err := r.NewHostModuleBuilder("env").NewFunctionBuilder().WithFunc(p.phase).Export("phase").Instantiate(ctx)
	check(err)
	m, err := r.Instantiate(ctx, code)
	check(err)
	fn := m.ExportedFunction("probe")
	if !negative {
		_, e := p.invoke(fn, 1)
		must(e != nil && strings.Contains(e.Error(), "unreachable"), "trap expected")
		must(p.f.count == 2 && p.seen == 0 && checkGone(p.f.watch), "trap retained an object")
		fmt.Printf("round=%d trap=clean\n", round)
		p.f.count = 0
	}
	res, e := p.invoke(fn, 0)
	if negative {
		must(e != nil && strings.Contains(e.Error(), lostRoot), "expected negative control stop")
	} else {
		check(e)
	}
	expected := 3
	if negative {
		expected = 1
	}
	must(len(p.samples) == expected, "incorrect number of phases")
	for i, x := range p.samples {
		id := []string{"A", "B", "none"}[i]
		if negative {
			id = "int-only"
		}
		fmt.Printf("round=%d root=%s live=%v native-at-both-samples=%t\n", round, id, x.alive, x.before && x.after)
		want := i < 2 && !negative
		must(x.alive == [2]bool{want, want}, "weak pointer observation different from expectation")
	}
	if !negative {
		hash := uint32(m.ExportedGlobal("hash").Get())
		must(len(res) == 1 && res[0] == 42 && hash == 1588070907, "incorrect output")
		fmt.Printf("round=%d sum=%d hash=%d\n", round, res[0], hash)
	}
	runtime.KeepAlive(p)
}
func main() {
	runtime.GOMAXPROCS(1)
	code, err := os.ReadFile("lowered.wasm")
	check(err)
	fmt.Println(runtime.Version(), runtime.GOOS, runtime.GOARCH, "GOMAXPROCS=1")
	for i := 1; i <= 5; i++ {
		run(i, false, code)
		run(i, true, code)
	}
}
