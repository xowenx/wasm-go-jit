package main

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"runtime"

	"github.com/go-quickjs/go-quickjs/wasm"
	"github.com/go-quickjs/go-quickjs/wasm/api"
	"github.com/go-quickjs/go-quickjs/wasm/internal/engine"
)

type call struct {
	Instance int
	Name     string
	Args     []int32
	Want     int32
}

func cells(m api.Module) (v [32]int32) {
	for i := range v {
		v[i] = value(m, "used", int32(i))
	}
	return v
}

func business(r wasm.Runtime, mod wasm.CompiledModule) {
	data, err := os.ReadFile(*cases)
	must(err)
	var plan struct{ Cases []call }
	must(json.Unmarshal(data, &plan))
	check(len(plan.Cases) == 1602, "P14 count %d", len(plan.Cases))
	_, hasBounds := mod.ExportedFunctions()["trap_access"]
	check(hasBounds == *bounds, "unexpected trap export")
	inst := [2]api.Module{open(r, mod, "left"), open(r, mod, "right")}
	snapshot("both-started", inst[0])
	check(value(inst[0], "used", 0) == 0, "initial used")
	snapshot("first-used", inst[0])
	check(value(inst[1], "used", 0) == 0, "initial right")
	var left, right pair
	if diag != nil {
		left, right = diag.global(inst[0]).book(), diag.global(inst[1]).book()
		runtime.GC()
		check(disjoint(left, right) && left.live() == 2 && right.live() == 2, "shared or lost book")
		emit("book", row{"left": left.live(), "right": right.live(), "global_roots": 1, "array_length": 32})
	}
	counts := map[string]int{}
	var want [2][32]int32
	var low, invalid int
	for i, t := range plan.Cases {
		stage = fmt.Sprintf("case %d instance %d %s", i, t.Instance, t.Name)
		got, err := invoke(inst[t.Instance], t.Name, t.Args...)
		entry := row{"case": i, "instance": t.Instance, "name": t.Name, "args": t.Args, "want": t.Want}
		if err != nil {
			entry["error"] = err.Error()
		}
		if len(got) == 1 {
			entry["got"] = int32(got[0])
		}
		if err != nil || len(got) != 1 || int32(got[0]) != t.Want {
			idx := mod.ExportedFunctions()[t.Name].Index()
			entry["function"] = idx
			if diag != nil {
				entry["body_offset"] = diag.bodies(mod)[idx]
			}
		}
		emit("model", entry)
		must(err)
		check(len(got) == 1 && int32(got[0]) == t.Want, "want %d, got %v", t.Want, entry["got"])
		counts[t.Name]++
		if t.Name == "reserve" {
			if t.Want == -1 {
				low++
			}
			if t.Want > 0 {
				want[t.Instance][t.Args[0]] = t.Want
			}
		}
		if t.Name != "work" && t.Want == -2 {
			invalid++
		}
		if counts[t.Name] == 1 {
			snapshot("case-first-"+t.Name, inst[t.Instance])
		}
		if i == 12 || i%256 == 255 {
			runtime.GC()
		}
	}
	check(counts["used"] == 1050 && counts["work"] == 30 && counts["reserve"] == 522 && low == 147 && invalid == 258,
		"unexpected cases %+v low=%d invalid=%d", counts, low, invalid)
	snapshot("model-complete", inst[1])
	for i, m := range inst {
		check(cells(m) == want[i], "model final cells %d", i)
	}
	emit("business", row{"counts": counts, "low": low, "invalid": invalid, "cells": want})
	if *bounds {
		for i, k := range []int32{32, -1} {
			stage = fmt.Sprintf("bounds %d instance 1 trap_access(%d)", i, k)
			_, err := invoke(inst[1], "trap_access", k)
			info := trap(err, "array element access out of bounds", 0xfb, 0x0b)
			info["index"], info["instance"], info["ordinal"] = k, 1, i
			emit("bounds", info)
			snapshot(fmt.Sprintf("bounds-%d", k), inst[1])
			stage = fmt.Sprintf("recovery after bounds %d instance 1", i)
			runtime.GC()
			for j, v := range want[1] {
				check(value(inst[1], "trap_access", int32(j)) == v, "bad read after trap %d at %d", k, j)
			}
			check(cells(inst[1]) == want[1] && cells(inst[0]) == want[0], "unexpected state after trap %d", k)
			j := i
			for want[1][j] == math.MaxInt32 {
				j++
			}
			want[1][j]++
			check(value(inst[1], "reserve", int32(j), 1, math.MaxInt32) == want[1][j] &&
				value(inst[1], "trap_access", int32(j)) == want[1][j], "bad write after trap %d", k)
			emit("recovery", row{"bounds_index": k, "wrote": j, "new_value": want[1][j], "cells_checked": 64})
		}
	}
	check(cells(inst[0]) == want[0] && cells(inst[1]) == want[1], "state before retirement")
	closeInstance(r, inst[0])
	inst[0] = nil
	if diag != nil {
		watch("left-retired", left, right)
	}
	inst[0] = open(r, mod, "left")
	check(cells(inst[0]) == [32]int32{}, "fresh book not empty")
	check(value(inst[0], "reserve", 0, 7, 9) == 7 && cells(inst[0]) == [32]int32{7} &&
		cells(inst[1]) == want[1], "isolation after replacement")
	if diag != nil {
		fresh := diag.global(inst[0]).book()
		check(disjoint(fresh, left) && disjoint(fresh, right) && right == diag.global(inst[1]).book(),
			"wrong global identity after replacement")
	}
	emit("rebuild", row{"fresh": cells(inst[0]), "survivor": cells(inst[1])})
	snapshot("reused-name", inst[0])
	closeInstance(r, inst[0])
	closeInstance(r, inst[1])
}

func step(x int32, n int) int32 {
	for range n {
		x = x*1664525 + 1013904223
	}
	return x
}

func forceOSR(r wasm.Runtime, mod wasm.CompiledModule) {
	m := open(r, mod, "osr-control")
	snapshot("started", m)
	check(value(m, "work", 4096, 57) == step(57, 4096), "OSR checksum")
	snapshot("after-loop", m)
	check(engine.ReadJITStats().OSR == 1, "expected one loop entry")
	closeInstance(r, m)
}
