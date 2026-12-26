package main

import (
	"context"
	"fmt"
	"weak"

	"github.com/tetratelabs/wazero"
)

// Ordinary Go heap nodes. Both the collector and Go's write barriers see next.
type node struct {
	value uint32
	next  *node
}

// A single activation, exclusively used by one Wasm call. Slot 0 is always nil.
// Slots 1 and 2 are locals A and B. Slot 3 holds at most one expression temporary.
type frame struct {
	slots [4]*node
	watch [2]weak.Pointer[node]
	count int
}

func must(ok bool, detail string) {
	if !ok {
		panic(detail)
	}
}

func (f *frame) temp(n *node) uint32 {
	must(f.slots[3] == nil, "occupied temporary")
	if n == nil {
		return 0
	}
	f.slots[3] = n
	return 3
}
func (f *frame) get(i uint32) *node {
	n := f.slots[i]
	if n == nil {
		panic(fmt.Sprintf("null or expired slot %d", i))
	}
	return n
}
func (f *frame) newNode(value, next uint32) uint32 {
	n := &node{value: value, next: f.slots[next]}
	f.watch[f.count] = weak.Make(n)
	f.count++
	return f.temp(n)
}
func (f *frame) put(src, dst uint32) uint32 {
	must(dst == 1 || dst == 2, "bad local slot")
	f.slots[dst] = f.slots[src]
	if src == 3 {
		f.slots[3] = nil
	}
	if f.slots[dst] == nil {
		return 0
	}
	return dst
}
func (f *frame) link(first, second uint32) {
	must(first <= 2 && second <= 2, "expected two locals")
	f.get(first).next = f.slots[second]
}
func (f *frame) next(src uint32) uint32 {
	must(src <= 2, "expected a local")
	return f.temp(f.get(src).next)
}
func (f *frame) value(src uint32) uint32 {
	v := f.get(src).value
	if src == 3 {
		f.slots[3] = nil
	}
	return v
}
func (f *frame) release() { clear(f.slots[:]) }
func (f *frame) register(ctx context.Context, r wazero.Runtime) {
	b := r.NewHostModuleBuilder("heap")
	b.NewFunctionBuilder().WithFunc(f.newNode).Export("new")
	b.NewFunctionBuilder().WithFunc(f.link).Export("link")
	b.NewFunctionBuilder().WithFunc(f.next).Export("next")
	b.NewFunctionBuilder().WithFunc(f.value).Export("value")
	b.NewFunctionBuilder().WithFunc(f.put).Export("put")
	_, err := b.Instantiate(ctx)
	check(err)
}
