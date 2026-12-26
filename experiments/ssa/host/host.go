// Linux host for the locally built, trusted fixture only.
package main

import (
	"bytes"
	"fmt"
	"os"
	"plugin"
	"reflect"
	"runtime"
	"time"
)

type Runner = func(int32, int32, func(int32)) (int32, int32)
type Observer = func() (bool, bool)

func must(ok bool, s string) {
	if !ok {
		panic(s)
	}
}
func check(err error) {
	if err != nil {
		panic(err)
	}
}
func inBurn() bool {
	buf := make([]byte, 1<<17)
	n := runtime.Stack(buf, true)
	for _, g := range bytes.Split(buf[:n], []byte("\n\n")) {
		if bytes.Contains(g, []byte("wasmbackend/guest.Burn(")) && bytes.Contains(g, []byte("wasmbackend/guest.Probe(")) {
			return true
		}
	}
	if os.Getenv("DUMP_MISS") != "" {
		fmt.Fprintf(os.Stderr, "%.1350s\n", buf[:n])
	}
	return false
}

type sample struct {
	start, finish          time.Duration
	inside1, inside2, a, b bool
}

func measure(run Runner, alive Observer, n int32) (ans, hash int32) {
	var pending chan sample
	var start time.Time
	seen := 0
	cb := func(i int32) {
		seen++
		must(i == int32(seen), "phase order")
		if i%2 == 1 {
			ch := make(chan sample, 1)
			pending = ch
			t := time.Now()
			start = t
			time.AfterFunc(5*time.Millisecond, func() {
				var v sample
				v.start = time.Since(t)
				v.inside1 = inBurn()
				runtime.GC()
				v.finish = time.Since(t)
				v.inside2 = inBurn()
				v.a, v.b = alive()
				ch <- v
			})
		} else {
			d := time.Since(start)
			v := <-pending
			fmt.Printf("stage=%d timer_ms=%.2f gc_end_ms=%.2f loop_ms=%.2f inside=%v/%v alive=%v/%v\n", i/2, float64(v.start)/1e6, float64(v.finish)/1e6, float64(d)/1e6, v.inside1, v.inside2, v.a, v.b)
			want := i < 6
			must(v.a == want && v.b == want, "unexpected weak references")
		}
	}
	ans, hash = run(n, 0, cb)
	must(seen == 6 && ans == 42, "wrong guest result")
	return
}
func trap(run Runner, n, t int32) {
	defer func() { must(recover() == "Wasm unreachable", "wrong trap") }()
	run(n, t, func(i int32) { panic("unexpected phase") })
	panic("expected trap")
}
func main() {
	runtime.GOMAXPROCS(1)
	p, e := plugin.Open(os.Args[1])
	check(e)
	get := func(s string) any { v, e := p.Lookup(s); check(e); return v }
	run := get("Run").(Runner)
	alive := get("Alive").(Observer)
	fmt.Println(runtime.Version(), runtime.GOOS, runtime.GOARCH, "GOMAXPROCS=1")
	for _, id := range []string{"Burn", "Probe"} {
		f := runtime.FuncForPC(reflect.ValueOf(get(id)).Pointer())
		must(f != nil, "unregistered PC")
		fmt.Println("runtime.FuncForPC", f.Name())
	}
	trap(run, 0, 0)
	trap(run, 50, 1)
	runtime.GC()
	runtime.GC()
	a, b := alive()
	must(!a && !b, "trap leak")
	fmt.Println("both traps recovered, no surviving nodes")
	for i := 0; i < 5; i++ {
		n, want := int32(250_000_000), int32(-1834864645)
		if os.Getenv("SHORT") != "" {
			n, want = 50_000_000, 1588070907
		}
		ans, h := measure(run, alive, n)
		fmt.Printf("round=%d answer=%d hash=%d\n", i+1, ans, h)
		must(h == want, "wrong hash")
	}
}
