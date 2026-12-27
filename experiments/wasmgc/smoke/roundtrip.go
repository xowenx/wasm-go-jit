package main

import (
	"context"
	"runtime"
	"slices"

	"wasmgc/smoke/bridge"
)

type bridgeKey struct{}
type callFrame struct {
	owner  bridge.Module
	x      uint32
	y      uint64
	nested *callFrame
	root   *node
	calls  int
}

// The test guest adds 3 and 5 on the way into the callback, then adds 7
// and 11 to the two results in reverse type order. Preserve the callback's
// context across reentry, including the runtime's own nesting information.
func (s *run) roundtrip() {
	s.stage = "host build"
	const mask32 = uint32(0xa50319c7)
	const mask64 = uint64(0x61bf142c839da075)
	var invoke func(context.Context, *callFrame)
	callback := bridge.GoModuleFunc(func(ctx context.Context, m bridge.Module, stack []uint64) {
		s.stack()
		f := ctx.Value(bridgeKey{}).(*callFrame)
		f.calls++
		check(f.owner == m && f.calls == 1 && len(stack) == 2, "foreign callback module, count or arity")
		x, y := bridge.DecodeU32(stack[0]), stack[1]
		check(x == f.x+3 && y == f.y+5, "callback arguments %x %x want %x %x", x, y, f.x+3, f.y+5)
		var before, after runtime.MemStats
		runtime.ReadMemStats(&before)
		runtime.GC()
		if f.nested != nil {
			check(f.owner != f.nested.owner, "nested test needs distinct instances")
			invoke(ctx, f.nested)
		}
		runtime.GC()
		runtime.ReadMemStats(&after)
		check(after.NumGC >= before.NumGC+2 && ctx.Value(bridgeKey{}) == f && f.root.value == f.x && f.root.next == f.root, "callback GC or outer root failure")
		check(uint32(stack[0]) == x && stack[1] == y, "outer callback stack changed")
		stack[0], stack[1] = y^mask64, uint64(x^mask32)
		emit("callback", fields{"instance": m.Name(), "params": []uint64{uint64(x), y}, "results": stack, "gc_before": before.NumGC, "gc_after": after.NumGC})
	})
	_, err := s.r.NewHostModuleBuilder("bridge").NewFunctionBuilder().
		WithGoModuleFunction(callback, []byte{bridge.I32, bridge.I64}, []byte{bridge.I64, bridge.I32}).
		Export("exchange").Instantiate(s.ctx)
	must(err)
	inner := &callFrame{owner: s.instantiate("inner"), x: 0x2f7b4913, y: 0xf7a0811c649ed352}
	outer := &callFrame{owner: s.instantiate("outer"), x: 0xed82de13, y: 0x32def970b8196a54, nested: inner}
	invoke = func(ctx context.Context, f *callFrame) {
		s.stage, s.instance = "call", f.owner.Name()
		s.seq = 0
		f.root = &node{value: f.x}
		f.root.next = f.root
		want := []uint64{((f.y + 5) ^ mask64) + 7, uint64(((f.x + 3) ^ mask32) + 11)}
		out, err := s.function(f.owner, "exchange").Call(context.WithValue(ctx, bridgeKey{}, f), uint64(f.x), f.y)
		s.instance = f.owner.Name()
		f.root = nil
		must(err)
		check(len(out) == 2, "exchange arity %d", len(out))
		decoded := []uint64{out[0], uint64(bridge.DecodeU32(out[1]))}
		if s.task == "wrong-low" && f == inner {
			want[1] ^= 1
		}
		emit("exchange", fields{"instance": s.instance, "case": 0, "args": []uint64{uint64(f.x), f.y}, "result": out, "decoded": decoded, "want": want, "callbacks": f.calls, "root_cleared": f.root == nil})
		if s.task == "strict" {
			// Preserve the original full-slot comparison as a separate test.
			check(slices.Equal(out, want) && f.calls == 1, "roundtrip got %x want %x", out, want)
		}
		check(slices.Equal(decoded, want) && f.calls == 1, "typed exchange got %x want %x", decoded, want)
	}
	invoke(s.ctx, outer)
	check(outer.calls == 1 && inner.calls == 1 && s.sampled, "nested exchange missing")
	s.closeInstance(outer.owner)
	s.closeInstance(inner.owner)
}

// Keep the low word fixed and change the high word of an i64. No imports,
// callbacks, forced collections, multiple results or nested calls here.
func (s *run) wrap() {
	m := s.instantiate("wrap")
	fn := s.function(m, "wrap")
	for i, arg := range []uint64{0x8a7850dc, 0xf7a0811c8a7850dc, 0x314159268a7850dc} {
		s.seq, s.stage = i, "call"
		out, err := fn.Call(s.ctx, arg)
		must(err)
		check(len(out) == 1, "wrap arity %d", len(out))
		got := bridge.DecodeU32(out[0])
		emit("wrap", fields{"case": i, "input": arg, "slot": out[0], "decoded": got, "high": out[0] >> 32})
		check(got == uint32(arg), "wrap %x decoded as %x", arg, got)
	}
	s.closeInstance(m)
}
