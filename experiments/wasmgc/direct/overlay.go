//go:build p15trace

package main

import (
	"github.com/go-quickjs/go-quickjs/wasm"
	"github.com/go-quickjs/go-quickjs/wasm/api"
	"github.com/go-quickjs/go-quickjs/wasm/internal/engine"
)

func convert(src engine.P15Graph) graph {
	g := graph{owner: src.Owner, active: src.Active, slots: src.Slots, unused: src.PoolUnused}
	for _, s := range src.Objects {
		g.objects = append(g.objects, vertex{s.Kind, s.First, s.Length, s.Edges, s.Weak})
	}
	return g
}

func init() {
	diag = &observer{
		bodies: wasm.P15Bodies,
		trace:  func() any { return engine.P15Trace() },
		meter:  func(m api.Module) any { return wasm.P15Budget(m) },
		global: func(m api.Module) graph { return convert(wasm.P15Inspect(m)) },
		install: func() {
			engine.P15Watch = func(stage string, g engine.P15Graph) {
				diag.where, diag.last = stage, convert(g)
			}
		},
	}
}
