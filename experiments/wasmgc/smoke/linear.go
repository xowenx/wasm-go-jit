package main

import (
	"encoding/json"
	"runtime"

	"wasmgc/smoke/bridge"
)

type testCase struct {
	Instance int
	Name     string
	Args     []int32
	Want     int32
}

type book struct {
	m  bridge.Module
	fn map[string]bridge.Function
}

func (s *run) newBook(name string) book {
	m := s.instantiate(name)
	check(m.ExportedFunction("trap_access") == nil, "unexpected trap_access")
	b := book{m, make(map[string]bridge.Function)}
	for _, k := range []string{"used", "reserve", "work"} {
		b.fn[k] = s.function(m, k)
	}
	emit("linear-memory", fields{"instance": name, "after_start_bytes": m.Memory().Size()})
	check(s.i32(b, "used", 0) == 0, "%s initial state", name)
	return b
}

func (s *run) i32(b book, name string, args ...int32) int32 {
	s.stage, s.instance = "call", b.m.Name()
	params := make([]uint64, len(args))
	for i, v := range args {
		params[i] = uint64(uint32(v))
	}
	out, err := b.fn[name].Call(s.ctx, params...)
	must(err)
	check(len(out) == 1, "expected one i32 for %s", name)
	return int32(out[0])
}

func (s *run) cells(b book, want [32]int32, stage string) {
	var got [32]int32
	for i, v := range want {
		got[i] = s.i32(b, "used", int32(i))
		check(got[i] == v, "%s cell %d got %d want %d", stage, i, got[i], v)
	}
	emit("cells", fields{"stage": stage, "instance": b.m.Name(), "values": got})
}

func (s *run) business() {
	check(s.mode == "W-C", "linear fixture requires W-C")
	var plan struct{ Cases []testCase }
	must(json.Unmarshal(read(s.aux), &plan))
	check(len(plan.Cases) == 1602, "P14 model length")
	pair := [2]book{s.newBook("left"), s.newBook("right")}
	var model [2][32]int32
	var low, bad int
	counts := map[string]int{}
	for i, c := range plan.Cases {
		s.seq = i
		got := s.i32(pair[c.Instance], c.Name, c.Args...)
		emit("business-call", fields{"case": i, "instance": c.Instance, "name": c.Name, "args": c.Args, "want": c.Want, "got": got})
		check(got == c.Want, "%s%v got %d want %d", c.Name, c.Args, got, c.Want)
		counts[c.Name]++
		if c.Name == "reserve" {
			if c.Want == -1 {
				low++
			}
			if c.Want >= 0 {
				model[c.Instance][c.Args[0]] = c.Want
			}
		}
		if c.Name != "work" && c.Want == -2 {
			bad++
		}
		if i == 12 || i%256 == 255 {
			runtime.GC()
		}
	}
	check(counts["reserve"] == 522 && counts["used"] == 1050 && counts["work"] == 30 && low == 147 && bad == 258, "P14 count mismatch %v %d/%d", counts, low, bad)
	s.seq = -1
	for i, b := range pair {
		s.cells(b, model[i], "before-close")
	}
	check(model[0][31] != 0 && model[0] != model[1], "model did not separate books")
	s.closeInstance(pair[0].m)
	pair[0] = book{}
	runtime.GC()
	pair[0] = s.newBook("left")
	s.cells(pair[0], [32]int32{}, "fresh")
	check(s.i32(pair[0], "reserve", 0, 7, 9) == 7, "recreated reserve failed")
	s.cells(pair[0], [32]int32{7}, "after-write")
	s.cells(pair[1], model[1], "after-rebuild")
	for _, b := range pair {
		s.closeInstance(b.m)
	}
	if s.task == "dispatch" {
		check(s.sampled, "missing W-C listener evidence")
	}
	emit("business", fields{"cases": len(plan.Cases), "counts": counts, "low": low, "invalid": bad, "cells": 32, "recreated": true})
}

func (s *run) memory() {
	check(s.mode == "W-C", "memory fixture requires W-C")
	a, b := s.instantiate("memory-a"), s.instantiate("memory-b")
	const page = 65536
	for _, m := range []bridge.Module{a, b} {
		fn := s.function(m, "grow")
		mem := m.Memory()
		check(mem.Size() == page && mem.WriteByte(0, 0x51), "initial memory")
		grow := func(delta uint32, want int32, size uint32) {
			s.stage, s.instance = "call", m.Name()
			out, err := fn.Call(s.ctx, uint64(delta))
			must(err)
			check(len(out) == 1, "memory.grow result arity")
			emit("grow", fields{"instance": m.Name(), "delta": delta, "result": int32(out[0]), "want": want, "pages": mem.Size() / page})
			check(int32(out[0]) == want && mem.Size() == size*page, "memory.grow(%d) returned %d want %d, bytes %d", delta, int32(out[0]), want, mem.Size())
		}
		grow(255, 1, 256)
		value, ok := mem.ReadByte(256*page - 1)
		check(ok && value == 0 && mem.WriteByte(256*page-1, 0xe7) && !mem.WriteByte(256*page, 1), "16 MiB last byte boundary")
		if s.pages == 256 {
			grow(1, -1, 256)
			grow(0, 256, 256)
			check(!mem.WriteByte(256*page, 1), "out-of-bounds write after failed growth")
		} else {
			grow(1, 256, 257)
			grow(0, 257, 257)
			check(mem.WriteByte(256*page, 1), "default memory cannot cross 16 MiB")
		}
		for pos, want := range map[uint32]byte{0: 0x51, 256*page - 1: 0xe7} {
			got, ok := mem.ReadByte(pos)
			check(ok && got == want, "memory byte %d changed", pos)
		}
		emit("memory-state", fields{"instance": m.Name(), "bytes": mem.Size(), "sentinels": true})
	}
	s.closeInstance(a)
	s.closeInstance(b)
}
