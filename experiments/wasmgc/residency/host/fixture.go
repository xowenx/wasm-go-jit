package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"fmt"
)

// The pinned inputs each contain this immediate exactly once in section 10.
// Derive the location from the opcode and its operand. Keep section/body
// lengths untouched. No generated answers, offsets or module substitutions.
const increment uint32 = 1013904223

func constI32(x uint32) []byte {
	if x < 1<<27 || x >= 1<<31 {
		panic("expected a positive five-byte signed LEB")
	}
	b := []byte{0x41}
	for range 4 {
		b = append(b, byte(x&127)|128)
		x >>= 7
	}
	return append(b, byte(x))
}

func operandOffset(b []byte) (int, error) {
	if len(b) < 8 || string(b[:8]) != "\x00asm\x01\x00\x00\x00" {
		return 0, fmt.Errorf("bad Wasm header")
	}
	off := -1
	for p := 8; p < len(b); {
		id := b[p]
		p++
		n, k := binary.Uvarint(b[p:])
		if k <= 0 || k > 5 || n > uint64(len(b)-p-k) {
			return 0, fmt.Errorf("invalid section at %d", p-1)
		}
		p += k
		end := p + int(n)
		if id == 10 {
			needle := constI32(increment)
			if off >= 0 || bytes.Count(b[p:end], needle) != 1 {
				return 0, fmt.Errorf("missing or ambiguous code immediate at %d", p)
			}
			off = p + bytes.Index(b[p:end], needle) + 1
		}
		p = end
	}
	if off < 0 {
		return 0, fmt.Errorf("missing code")
	}
	return off, nil
}

func variant(b []byte, off int, delta uint32) []byte {
	v := bytes.Clone(b)
	if delta != 0 {
		copy(v[off:], constI32(increment + delta)[1:])
	}
	return v
}

func digest(b []byte) string {
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}

// The frame implementation is taken verbatim from shadow-stack/heap.go at
// build time. Only the binding changes, to route each call by its context.
type frameKey struct{}
type activation struct {
	frame
	phase int
}

func active(ctx context.Context) *activation { return ctx.Value(frameKey{}).(*activation) }
func onPhase(ctx context.Context, n uint32) {
	a := active(ctx)
	a.phase++
	must(a.phase == int(n) && n <= 6, "phase order")
}

func hostBuilders(r engine) []builder {
	env := r.NewHostModuleBuilder("env")
	env.NewFunctionBuilder().WithFunc(onPhase).Export("phase")
	h := r.NewHostModuleBuilder("heap")
	h.NewFunctionBuilder().WithFunc(func(c context.Context, v, n uint32) uint32 { return active(c).newNode(v, n) }).Export("new")
	h.NewFunctionBuilder().WithFunc(func(c context.Context, x, y uint32) { active(c).link(x, y) }).Export("link")
	h.NewFunctionBuilder().WithFunc(func(c context.Context, x uint32) uint32 { return active(c).value(x) }).Export("value")
	h.NewFunctionBuilder().WithFunc(func(c context.Context, x uint32) uint32 { return active(c).next(x) }).Export("next")
	h.NewFunctionBuilder().WithFunc(func(c context.Context, x, y uint32) uint32 { return active(c).put(x, y) }).Export("put")
	return []builder{env, h}
}

type sample struct {
	Name, SHA               string
	Call                    int
	Delta, Want, Got        uint32
	Returned, Balance, Bulk uint32
}

type guest struct {
	m instance
	sample
	hash uint32
}

func evaluate(ctx context.Context, m instance, name string, args ...uint64) uint32 {
	f := m.ExportedFunction(name)
	if f == nil {
		panic("missing function: " + name)
	}
	out, err := f.Call(ctx, args...)
	if err != nil {
		panic(fmt.Errorf("%s%v: %w", name, args, err))
	}
	if len(out) != 1 {
		panic(fmt.Sprintf("%s returned %v", name, out))
	}
	return uint32(out[0])
}

func iterate(seed, delta uint32, n int) uint32 {
	for range n {
		seed = seed*1664525 + increment + delta
	}
	return seed
}

func (g *guest) check(ctx context.Context, fixture bool) {
	must(!g.m.IsClosed(), "closed control instance")
	g.Call++
	if fixture {
		a := new(activation)
		defer a.release()
		g.Returned = evaluate(context.WithValue(ctx, frameKey{}, a), g.m, "probe", 31, 0)
		must(a.phase == 6 && a.count == 2 && g.Returned == 42, "probe result, phase or allocation mismatch")
		for _, v := range a.slots {
			must(v == nil, "probe retained slot")
		}
		g.Want = iterate(g.hash, g.Delta, 3*31)
		g.Got = uint32(g.m.ExportedGlobal("hash").Get())
		g.hash = g.Want
	} else {
		must(evaluate(ctx, g.m, "used", 0) == g.Balance, "cross-instance initial balance")
		g.Balance++
		g.Returned = evaluate(ctx, g.m, "reserve", 0, 1, 10000)
		must(g.Returned == g.Balance && evaluate(ctx, g.m, "used", 0) == g.Balance, "balance after reserve")
		g.Want = iterate(57, g.Delta, 31)
		g.Got = evaluate(ctx, g.m, "work", 31, 57)
	}
	if g.Want != g.Got {
		panic(fmt.Sprintf("LCG initial/actual mismatch: %+v", g.sample))
	}
}
