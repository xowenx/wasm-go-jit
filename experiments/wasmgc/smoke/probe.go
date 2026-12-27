package main

import (
	"context"
	"runtime"
	"slices"
	"strings"

	"wasmgc/smoke/bridge"
)

const (
	trapOps   = "new put new put link"
	normalOps = trapOps + " put next put put value next value put"
)

type observation struct {
	out   []uint64
	err   error
	roots int
}

// Every Call gets its own frame. Inspect the slots before the deferred cleanup,
// including when Call reports a trap. Never keep an instance-global current frame.
func callProbe(ctx context.Context, fn bridge.Function, f *frame, n, fail uint64) (o observation) {
	defer func() { clear(f.slots[:]) }()
	o.out, o.err = fn.Call(context.WithValue(ctx, frameKey{}, f), n, fail)
	o.roots = f.roots()
	return o
}

type probeInstance struct {
	m    bridge.Module
	fn   bridge.Function
	want uint32
}

func (s *run) openProbe(name string) *probeInstance {
	m := s.instantiate(name)
	p := &probeInstance{m, s.function(m, "probe"), 123}
	check(p.hash() == p.want, "%s initial hash=%d", name, p.hash())
	return p
}

func (p *probeInstance) hash() uint32 {
	g := p.m.ExportedGlobal("hash")
	check(g != nil && g.Type() == bridge.I32, "invalid hash export")
	return uint32(g.Get())
}

func step(h uint32, rounds int) uint32 {
	for range rounds {
		h = h*1664525 + 1013904223
	}
	return h
}

func (p *probeInstance) call(s *run, ctx context.Context, seq int, trap bool, nested func(context.Context)) {
	s.stage, s.seq, s.instance = "call", seq, p.m.Name()
	check(p.hash() == p.want, "wrong pre-call hash on %s", p.m.Name())
	n, fail := uint64(4096), uint64(0)
	if trap {
		n, fail = 5, 1
	}
	f := &frame{owner: p.m, nested: nested}
	o := callProbe(ctx, p.fn, f, n, fail)
	s.stage, s.seq, s.instance = "call", seq, p.m.Name()
	ops := strings.Join(f.ops, " ")
	if !trap {
		p.want = step(p.want, 3*int(n))
		if s.task == "wrong-hash" && seq == 0 {
			p.want ^= 1
		}
	}
	errText := ""
	if o.err != nil {
		errText = o.err.Error()
	}
	got := p.hash()
	emit("probe", fields{
		"case": seq, "instance": p.m.Name(), "args": []uint64{n, fail}, "result": o.out,
		"error": errText, "ops": ops, "phases": f.phases, "phase_roots": f.phaseRoots, "phase_after_ops": f.phaseOps, "weak_live": f.phaseLive,
		"hash": int32(got), "want_hash": int32(p.want), "allocations": f.count,
		"peak": f.peak, "roots_at_return": o.roots, "roots_after": f.roots(),
	})
	check(f.roots() == 0 && f.peak == 2 && f.count == 2, "root cleanup, peak or allocation mismatch")
	check(got == p.want, "got hash %d, want %d", int32(got), int32(p.want))
	if trap {
		first, _, _ := strings.Cut(errText, "\n")
		check(first == "wasm error: unreachable" && len(o.out) == 0 && len(f.phases) == 0 && ops == trapOps && o.roots == 2,
			"expected unreachable before phase and two live slots, got %v ops %q", o.err, ops)
		return
	}
	check(o.err == nil && slices.Equal(o.out, []uint64{42}), "return %v err %v, want 42", o.out, o.err)
	check(ops == normalOps, "unexpected helper order %q", ops)
	check(slices.Equal(f.phases, []int{1, 2, 3, 4, 5, 6}) && slices.Equal(f.phaseRoots, []int{1, 1, 1, 1, 0, 0}) && slices.Equal(f.phaseOps, []int{6, 6, 9, 9, 13, 13}) && o.roots == 0,
		"phase or root trace changed")
}

func (s *run) probe() {
	h, _ := s.install()
	left := s.openProbe("left")
	left.call(s, s.ctx, 0, false, nil)
	first := int32(left.hash())
	for i := 1; i <= 512; i++ {
		left.call(s, s.ctx, i, true, nil)
	}
	left.call(s, s.ctx, 513, false, nil)
	second := int32(left.hash())
	check(first == 1295462523 && second == -1100062597, "unexpected reference hash pair %d/%d", first, second)
	check(h.callbacks == 2*19+512*5 && s.sampled, "callback count %d", h.callbacks)
	emit("sequence", fields{"calls": 514, "callbacks": h.callbacks, "first_hash": first, "recovery_hash": second, "traps": 512})

	right := s.openProbe("right")
	right.call(s, s.ctx, 514, false, nil)
	left.call(s, s.ctx, 515, false, func(ctx context.Context) {
		before := left.hash()
		right.call(s, ctx, 516, true, nil)
		right.call(s, ctx, 517, false, nil)
		check(left.hash() == before, "nested calls changed outer hash")
		emit("nested", fields{"outer": left.m.Name(), "inner": right.m.Name(), "outer_hash": int32(before), "inner_hash": int32(right.hash())})
	})
	check(left.hash() != right.hash(), "test requires divergent instance state")
	s.closeInstance(left.m)
	left = nil
	runtime.GC()
	left = s.openProbe("left")
	left.call(s, s.ctx, 518, false, nil)
	right.call(s, s.ctx, 519, false, nil)
	check(left.hash() == left.want && right.hash() == right.want && left.hash() != right.hash(), "recreation lost isolation")
	emit("isolation", fields{"left": int32(left.hash()), "right": int32(right.hash()), "callbacks": h.callbacks, "reuse": true})
	s.closeInstance(left.m)
	s.closeInstance(right.m)
}
