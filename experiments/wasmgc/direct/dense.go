package main

import (
	"runtime"
	"time"

	"github.com/go-quickjs/go-quickjs/wasm"
	"github.com/go-quickjs/go-quickjs/wasm/api"
)

type interval struct {
	RequestNS, DoneNS int64
	PriorLive         int
}

// Time the public guest-call boundary. No guest import, sampling of a
// running instance, or compiler action on the supervising goroutine.
func underGC(f api.Function, n, seed int32, prior pair) int32 {
	origin := time.Now()
	now := func() int64 { return time.Since(origin).Nanoseconds() }
	start, stop, done := make(chan struct{}), make(chan struct{}), make(chan struct{})
	var windows []interval
	go func() {
		defer close(done)
		<-start
		for {
			select {
			case <-stop:
				return
			default:
			}
			t := now()
			runtime.GC()
			live := -1
			if diag != nil {
				live = prior.live()
			}
			windows = append(windows, interval{t, now(), live})
		}
	}()
	close(start)
	a := now()
	ret, err := f.Call(ctx, uint64(n), uint64(uint32(seed)))
	b := now()
	close(stop)
	<-done
	inside := 0
	var cleared int64
	for _, w := range windows {
		if w.RequestNS > a && w.DoneNS < b {
			inside++
			if cleared == 0 && w.PriorLive == 0 {
				cleared = w.DoneNS
			}
		}
	}
	emit("overlap", row{"start_ns": a, "end_ns": b, "windows": windows, "inside": inside, "prior_cleared_inside_ns": cleared})
	must(err)
	check(inside > 0, "GC overlap unverified")
	check(len(ret) == 1, "churn result count %d", len(ret))
	return int32(ret[0])
}

//go:noinline
func retainedControl(m api.Module, current, other pair) {
	// Retain exactly one node of the final ring on purpose. Its peer must
	// survive as well, even after removing the guest global.
	slot := current[0].Value()
	check(slot != nil, "missing control slot")
	must(action(m, "release"))
	check(value(m, "peek") == -1 && diag.global(m).active == 0, "guest release failed")
	for range 3 {
		runtime.GC()
	}
	emit("hold-one", row{"guest_roots": 0, "weak_live": current.live(), "other_live": other.live()})
	check(current.live() == 2 && other.live() == 2, "failed deliberate retention control")
	runtime.KeepAlive(slot)
}

func dense(r wasm.Runtime, mod wasm.CompiledModule) {
	m, other := open(r, mod, "left"), open(r, mod, "right")
	snapshot("started", m)
	check(value(m, "churn", 1, 31) == 63 && value(other, "churn", 1, 901) == 1803, "initial rings")
	var old, peer pair
	if diag != nil {
		old = diag.global(m).cycle(31, 32)
		peer = diag.global(other).cycle(901, 902)
		check(disjoint(old, peer), "shared ring")
		runtime.GC()
		check(old.live() == 2 && peer.live() == 2, "lost live ring")
	}
	snapshot("first", m)
	const n = 500000
	const seed = 23
	stage = "call 1 instance left churn"
	got := underGC(m.ExportedFunction("churn"), n, seed, old)
	count, tail := value(m, "allocs"), value(m, "peek")
	want := int32(n)
	want *= 2*seed + n
	check(got == want && count == 2*(n+1) && tail == 2*(seed+n)-1, "got %d want %d count %d last %d", got, want, count, tail)
	check(value(other, "peek") == 1803 && value(other, "allocs") == 2, "damaged peer")
	snapshot("churn", m)
	q := row{"n": n, "seed": seed, "result": got, "want": want, "allocs": count, "last": tail, "other": value(other, "peek")}
	if diag != nil {
		g := diag.global(m)
		current := g.cycle(seed+n-1, seed+n)
		check(g.active == 1 && len(g.objects) == 2 && disjoint(current, old) && disjoint(current, peer), "bad replacement graph")
		check(peer == diag.global(other).cycle(901, 902), "replaced peer")
		watch("overwritten", old, current)
		retainedControl(m, current, peer)
		watch("host-slot-cleared", current, peer)
		q["unused_pool"] = g.unused
	} else {
		must(action(m, "release"))
	}
	emit("dense", q)
	check(value(m, "peek") == -1 && value(m, "allocs") == count, "release changed counters")
	stage = "nullread"
	_, err := invoke(m, "nullread")
	emit("null", trap(err, "dereferencing a null pointer", 0xfb, 0x02))
	snapshot("null-trap", m)
	check(value(m, "churn", 2, -9) == -32 && value(m, "peek") == -15 && value(m, "allocs") == count+4, "null recovery")
	check(value(other, "peek") == 1803, "peer after recovery")
	must(action(other, "release"))
	if diag != nil {
		watch("peer-released", peer, diag.global(m).cycle(-8, -7))
	}
	closeInstance(r, m)
	closeInstance(r, other)
}
