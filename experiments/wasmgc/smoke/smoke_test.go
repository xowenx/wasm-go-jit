package main

import (
	"context"
	"encoding/json"
	"slices"
	"testing"

	"wasmgc/smoke/bridge"
)

func TestBindingContract(t *testing.T) {
	ctx := context.Background()
	cfg, err := bridge.Config(testMode)
	if err != nil {
		t.Fatal(err)
	}
	r := bridge.NewRuntimeWithConfig(ctx, cfg)
	t.Cleanup(func() {
		if err := r.Close(ctx); err != nil {
			t.Error(err)
		}
	})
	cm, err := r.CompileModule(ctx, read("../../shadow-stack/lowered.wasm"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := cm.Close(ctx); err != nil {
			t.Error(err)
		}
	})
	var m manifest
	if err := json.Unmarshal(read("abi.json"), &m); err != nil {
		t.Fatal(err)
	}
	if err := newHost().validate(m, cm.ImportedFunctions()); err != nil {
		t.Fatal(err)
	}
	for _, neg := range []string{"missing", "module", "name", "params", "results", "version", "swap"} {
		t.Run(neg, func(t *testing.T) {
			if err := badHost(neg).validate(m, cm.ImportedFunctions()); err == nil {
				t.Fatal("accepted bad binding")
			}
		})
	}
	m.Imports[3].Operation, m.Imports[4].Operation = m.Imports[4].Operation, m.Imports[3].Operation
	if err := newHost().validate(m, cm.ImportedFunctions()); err == nil {
		t.Fatal("accepted modified sidecar")
	}
	if _, err := bridge.Config("unknown"); err == nil {
		t.Fatal("unsupported mode fell back")
	}
}

func TestFrame(t *testing.T) {
	var f frame
	ctx := context.Background()
	stack := []uint64{17, 0}
	f.allocate(ctx, stack)
	if stack[0] != 3 || f.roots() != 1 {
		t.Fatal("allocation must root a temporary")
	}
	stack[1] = 1
	f.put(ctx, stack)
	if f.slots[3] != nil || f.roots() != 1 || f.get(1).value != 17 {
		t.Fatal("temporary transfer")
	}
	f.allocate(ctx, []uint64{25, 1})
	f.put(ctx, []uint64{3, 2})
	f.link(ctx, []uint64{1, 2})
	if f.get(1).next != f.get(2) || f.get(2).next != f.get(1) {
		t.Fatal("missing cycle")
	}
	f.put(ctx, []uint64{0, 1})
	f.next(ctx, []uint64{2})
	stack[0] = 3
	f.value(ctx, stack)
	if stack[0] != 17 || f.roots() != 1 || f.slots[3] != nil {
		t.Fatal("temporary read")
	}
	f.put(ctx, []uint64{0, 2})
	if f.roots() != 0 || !slices.Equal(f.ops, []string{"new", "put", "new", "put", "link", "put", "next", "value", "put"}) {
		t.Fatal("cleanup or operation order")
	}
}

func TestExpectedSequence(t *testing.T) {
	first := step(123, 3*4096)
	if int32(first) != 1295462523 || int32(step(first, 3*4096)) != -1100062597 {
		t.Fatal("reference recurrence")
	}
	if bridge.DecodeU32(0xf7a0811c8a7850dc) != 0x8a7850dc || bridge.DecodeU32(0xf7a0811c8a7850dd) == 0x8a7850dc {
		t.Fatal("i32 width")
	}
}
