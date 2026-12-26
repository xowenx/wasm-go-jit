package main

import (
	_ "embed"
	"fmt"
	"os"
	. "probe.local/lab/common"
	"probe.local/lab/spin"
	"runtime"
	"runtime/debug"
	"runtime/trace"
	"strconv"
	"time"
)

//go:embed loop.a
var obj []byte

type loopfn = func(uint64, uint64) uint64

// The checker uses exponentiation of the affine map modulo 2^64.
func expected(x, n uint64) uint64 {
	a, b := uint64(6364136223846793005), uint64(1442695040888963407)
	for n > 0 {
		if n&1 == 1 {
			x = a*x + b
		}
		a, b = a*a, a*b+b
		n >>= 1
	}
	return x
}

type pair struct{ begin, end time.Time }
type progress struct {
	first time.Time
	times []time.Time
}

func trial(f loopfn, kind string, k int, n uint64) {
	var before, after runtime.MemStats
	runtime.ReadMemStats(&before)
	done := make(chan pair, 1)
	stop := make(chan struct{})
	peer := make(chan progress, 1)
	ready := make(chan struct{})
	seed := uint64(k) + 17
	go func() {
		interval := time.NewTicker(2 * time.Millisecond)
		defer interval.Stop()
		p := progress{times: make([]time.Time, 0, 512)}
		close(ready)
		for {
			select {
			case <-interval.C:
				now := time.Now()
				if p.first.IsZero() {
					p.first = now
				}
				p.times = append(p.times, now)
			case <-stop:
				peer <- p
				return
			}
		}
	}()
	<-ready
	t := time.Now()
	time.AfterFunc(5*time.Millisecond, func() {
		a := time.Now()
		runtime.GC()
		done <- pair{a, time.Now()}
	})
	begin := time.Now()
	v := f(seed, n)
	end := time.Now()
	close(stop)
	observed := <-peer
	gc := <-done
	runtime.ReadMemStats(&after)
	steps := 0
	for _, at := range observed.times {
		if at.After(begin) && at.Before(end) {
			steps++
		}
	}
	count := after.NumGC - before.NumGC
	Check(v == expected(seed, n), "wrong loop result")
	Check(count == 1, "expected one GC")
	t0 := gc.begin.Sub(t)
	d := end.Sub(begin)
	fmt.Printf("result %s %d %d %d %d %d %d %d %d %d %t %t %#x %d\n", kind, k, runtime.GOMAXPROCS(0), n, d.Nanoseconds(), (t0 - 5*time.Millisecond).Nanoseconds(), gc.end.Sub(begin).Nanoseconds(), (after.PauseTotalNs - before.PauseTotalNs), steps, count, gc.begin.After(begin) && gc.begin.Before(end), gc.end.Before(end), v, begin.Sub(t).Nanoseconds())
}
func main() {
	debug.SetGCPercent(-1)
	m, _, err := Load(obj, "dyn/spin", "dyn/spin.Loop")
	Must(err)
	Print(m, "dyn/spin.Loop")
	dynamic := Func[loopfn](m, "dyn/spin.Loop")
	rounds, err := strconv.Atoi(os.Args[1])
	Must(err)
	n := uint64(180000000)
	fmt.Println("env", os.Getenv("GODEBUG"), "rounds", rounds, "Go", runtime.Version())
	fmt.Println("columns kind k P n loop_ns timer_late_ns gc_done_since_start_ns pauseTotalDelta_ns peer_steps GC_count timer_inside gc_inside value setup_ns")
	runtime.GC()
	if len(os.Args) > 2 {
		file, err := os.Create(os.Args[2])
		Must(err)
		defer file.Close()
		Must(trace.Start(file))
		defer trace.Stop()
	}
	for k := 0; k < rounds; k++ {
		if k%2 == 0 {
			trial(dynamic, "dynamic", k, n)
			trial(spin.Loop, "static", k, n)
		} else {
			trial(spin.Loop, "static", k, n)
			trial(dynamic, "dynamic", k, n)
		}
	}
	fmt.Println("runs complete")
}
