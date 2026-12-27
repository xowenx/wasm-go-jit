package main

import (
	"fmt"
	"runtime"

	"github.com/go-quickjs/go-quickjs/wasm"
)

func nodes(r wasm.Runtime, mod wasm.CompiledModule) {
	var call, phase int
	owners := map[any]int{}
	var active pair
	if diag != nil {
		diag.install()
	}
	onPhase := func(n int32) {
		phase++
		check(int(n) == phase && phase <= 6, "call %d phase %d, got %d", call, phase, n)
		q := row{"call": call, "phase": phase}
		if diag != nil {
			g := diag.last
			check(diag.where == "callback", "phase without callback snapshot")
			if phase == 1 {
				active = g.cycle(17, 25)
			}
			if phase <= 4 {
				check(active == g.cycle(17, 25), "wrong node identity")
			}
			runtime.GC()
			q["live"], q["active_slots"], q["backing_slots"], q["objects"] = active.live(), g.active, len(g.slots), len(g.objects)
			check(phase > 4 || active.live() == 2, "lost node at phase %d", phase)
		}
		emit("phase", q)
	}
	host, err := r.NewHostModuleBuilder("env").NewFunctionBuilder().WithFunc(onPhase).Export("phase").Instantiate(ctx)
	must(err)
	m := open(r, mod, "nodes")
	snapshot("started", m)
	hash := func() int32 { return int32(m.ExportedGlobal("hash").Get()) }
	var want int32 = 123
	check(hash() == want, "initial hash")
	annotate := func(q row) {
		if diag == nil {
			return
		}
		g := diag.last
		check(diag.where == "put" && g.active == 0, "logical frame slots after return: %d", g.active)
		q["active_slots"], q["backing_slots"], q["objects"] = g.active, len(g.slots), len(g.objects)
		q["unused_pool"] = diag.global(m).unused
		if owners[g.owner] == 0 {
			owners[g.owner] = len(owners) + 1
		}
		q["exec_id"], q["slot_targets"] = owners[g.owner], g.slots
	}
	normal := func() {
		phase = 0
		stage = fmt.Sprintf("call %d instance nodes probe(4096,0)", call)
		v := value(m, "probe", 4096, 0)
		want = step(want, 3*4096)
		check(phase == 6 && v == 42 && hash() == want, "normal phase %d return %d hash %d want %d", phase, v, hash(), want)
		q := row{"call": call, "result": v, "hash": hash(), "phases": phase}
		annotate(q)
		emit("normal", q)
		if diag != nil {
			watch(fmt.Sprintf("normal-%d", call), active, pair{})
		}
	}
	normal()
	snapshot("first", m)
	phase = 0
	var trapped []pair
	unique := map[pair]bool{}
	var peak, peakAt int
	for call = 1; call <= 512; call++ {
		stage = fmt.Sprintf("call %d instance nodes probe(5,1)", call)
		_, err := invoke(m, "probe", 5, 1)
		q := trap(err, "unreachable", 0)
		q["call"], q["hash"], q["phases"] = call, hash(), phase
		check(phase == 0 && hash() == want, "unexpected phase %d or hash %d", phase, hash())
		annotate(q)
		if diag != nil {
			g := diag.last
			if len(g.slots) > peak {
				peak, peakAt = len(g.slots), call
			}
			p := g.cycle(17, 25)
			check(!unique[p], "duplicate trap cycle")
			unique[p] = true
			trapped = append(trapped, p)
			if call == 1 {
				runtime.GC()
				q["live_after_gc"] = p.live()
			}
		}
		emit("trap", q)
		if call == 1 || call == 511 || call == 512 {
			snapshot(fmt.Sprintf("trap-%d", call), m)
		}
	}
	if diag != nil {
		counts := func() int {
			n := 0
			for _, p := range trapped {
				n += p.live()
			}
			return n
		}
		live := []int{counts()}
		for range 12 {
			runtime.GC()
			live = append(live, counts())
			if live[len(live)-1] == 0 {
				break
			}
		}
		emit("trap-window", row{"peak_backing_slots": peak, "first_peak": peakAt,
			"distinct_execs": len(owners), "distinct_cycles": len(unique), "weak_before_then_after_gc": live})
		check(live[len(live)-1] == 0, "trap reclamation unverified in observation window")
	}
	normal()
	snapshot("recovered", m)
	closeInstance(r, m)
	m = open(r, mod, "nodes")
	check(hash() == 123, "fresh hash")
	emit("rebuild", row{"initial_hash": hash()})
	closeInstance(r, m)
	closeInstance(r, host)
}
