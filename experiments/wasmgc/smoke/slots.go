package main

import (
	"context"
	"runtime"
	"weak"

	"wasmgc/smoke/bridge"
)

// Fixed, trusted 322-byte fixture only. These are the node and slot operations
// from ../../shadow-stack/heap.go, with the trace at each actual operation.
// Locals are 1 and 2, 3 is the one expression temporary. 0 never holds a root.
type node struct {
	value uint32
	next  *node
}

type frameKey struct{}
type frame struct {
	owner                                   bridge.Module
	slots                                   [4]*node
	watch                                   [2]weak.Pointer[node]
	count, peak                             int
	ops                                     []string
	phases, phaseRoots, phaseLive, phaseOps []int
	nested                                  func(context.Context)
}

func (f *frame) roots() int {
	n := 0
	for _, p := range f.slots {
		if p != nil {
			n++
		}
	}
	return n
}

func (f *frame) get(i uint32) *node {
	check(i < uint32(len(f.slots)) && f.slots[i] != nil, "null or expired slot %d", i)
	return f.slots[i]
}

func (f *frame) temp(n *node) uint64 {
	check(f.slots[3] == nil, "occupied temporary")
	if n == nil {
		return 0
	}
	f.slots[3] = n
	return 3
}

func (f *frame) allocate(_ context.Context, stack []uint64) {
	f.ops = append(f.ops, "new")
	idx := uint32(stack[1])
	check(idx <= 2 && f.count < len(f.watch), "invalid new argument or allocation count")
	n := &node{value: uint32(stack[0]), next: f.slots[idx]}
	f.watch[f.count] = weak.Make(n)
	f.count++
	stack[0] = f.temp(n)
}

func (f *frame) put(_ context.Context, stack []uint64) {
	f.ops = append(f.ops, "put")
	src, dst := uint32(stack[0]), uint32(stack[1])
	check(src <= 3 && (dst == 1 || dst == 2), "invalid slot assignment %d to %d", src, dst)
	f.slots[dst] = f.slots[src]
	if src == 3 {
		f.slots[3] = nil
	}
	stack[0] = 0
	if f.slots[dst] != nil {
		stack[0] = uint64(dst)
	}
}

func (f *frame) link(_ context.Context, stack []uint64) {
	f.ops = append(f.ops, "link")
	src, dst := uint32(stack[0]), uint32(stack[1])
	check(src <= 2 && dst <= 2, "link expects local slots")
	f.get(src).next = f.slots[dst]
}

func (f *frame) next(_ context.Context, stack []uint64) {
	f.ops = append(f.ops, "next")
	src := uint32(stack[0])
	check(src <= 2, "next expects a local")
	stack[0] = f.temp(f.get(src).next)
}

func (f *frame) value(_ context.Context, stack []uint64) {
	f.ops = append(f.ops, "value")
	src := uint32(stack[0])
	stack[0] = uint64(f.get(src).value)
	if src == 3 {
		f.slots[3] = nil
	}
}

func (f *frame) phase(ctx context.Context, stack []uint64) {
	phase := int(uint32(stack[0]))
	f.phases = append(f.phases, phase)
	f.phaseOps = append(f.phaseOps, len(f.ops))
	f.phaseRoots = append(f.phaseRoots, f.roots())
	runtime.GC()
	live := 0
	for _, p := range f.watch {
		if p.Value() != nil {
			live++
		}
	}
	f.phaseLive = append(f.phaseLive, live)
	if phase >= 1 && phase <= 4 {
		idx := 1 + (phase-1)/2
		n := f.get(uint32(idx))
		check(live == 2 && n == f.watch[idx-1].Value() && n.next == f.watch[2-idx].Value() && n.next.next == n, "cycle identity lost at phase %d", phase)
		if phase == 1 && f.nested != nil {
			f.nested(ctx)
			check(f.get(1) == n && n.next.next == n, "outer frame changed during nested probe")
		}
	}
}
