package main

import (
	"runtime"
	"slices"
	"weak"

	"github.com/go-quickjs/go-quickjs/wasm"
	"github.com/go-quickjs/go-quickjs/wasm/api"
	"github.com/go-quickjs/go-quickjs/wasm/internal/engine"
)

type observer struct {
	bodies  func(wasm.CompiledModule) map[uint32]uint32
	trace   func() any
	meter   func(api.Module) any
	global  func(api.Module) graph
	install func()
	where   string
	last    graph
}

type vertex struct {
	kind   engine.ObjKind
	first  int32
	length int
	edges  []int
	ptr    weak.Pointer[byte]
}

type graph struct {
	owner          any
	active, unused int
	slots          []int
	objects        []vertex
}

type pair [2]weak.Pointer[byte]

//go:noinline
func (p pair) live() int {
	n := 0
	for _, w := range p {
		if w.Value() != nil {
			n++
		}
	}
	return n
}

func (g graph) book() pair {
	check(g.active == 1 && len(g.objects) == 2 && g.objects[0].kind == engine.ObjStruct &&
		slices.Equal(g.objects[0].edges, []int{1}) && g.objects[1].kind == engine.ObjArray &&
		g.objects[1].length == 32, "unexpected global graph: %d roots %d objects", g.active, len(g.objects))
	return pair{g.objects[0].ptr, g.objects[1].ptr}
}

// Select by values and both directed edges, allowing stale, unrelated slots.
func (g graph) cycle(a, b int32) pair {
	for i, x := range g.objects {
		if x.kind != engine.ObjStruct || x.first != a || len(x.edges) != 1 {
			continue
		}
		y := g.objects[x.edges[0]]
		if y.kind == engine.ObjStruct && y.first == b && x.ptr != y.ptr && slices.Equal(y.edges, []int{i}) {
			return pair{x.ptr, y.ptr}
		}
	}
	panic("missing intact two-object cycle")
}

func disjoint(p, q pair) bool {
	return !slices.Contains(p[:], q[0]) && !slices.Contains(p[:], q[1])
}

// A bounded observation window. An uncleared weak pointer is insufficient
// evidence of reclamation and is never labelled as an unbounded leak.
func watch(label string, retired, active pair) {
	var series []int
	for range 12 {
		runtime.GC()
		n := retired.live()
		series = append(series, n)
		if active != (pair{}) {
			check(active.live() == 2, "%s lost active objects", label)
		}
		if n == 0 {
			break
		}
	}
	remaining := series[len(series)-1]
	emit("release", row{"stage": label, "weak_live_after_each_gc": series, "active": active.live(), "unverified": remaining})
	check(remaining == 0, "%s reclamation unverified in %d GC cycles", label, len(series))
}
