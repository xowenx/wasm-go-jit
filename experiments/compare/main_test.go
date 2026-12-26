package main

import (
	"context"
	"testing"

	"github.com/tetratelabs/wazero"
)

// Check both wazero engines on the same byte sequence, including wraparound.
// The separate run.sh checks the dynamically compiled Go implementation.
func TestMix(t *testing.T) {
	raw := input()
	for _, tc := range []struct {
		name string
		cfg  wazero.RuntimeConfig
	}{
		{"interpreter", wazero.NewRuntimeConfigInterpreter()},
		{"compiler", wazero.NewRuntimeConfigCompiler()},
	} {
		t.Run(tc.name, func(t *testing.T) {
			ctx := context.Background()
			rt := wazero.NewRuntimeWithConfig(ctx, tc.cfg)
			defer rt.Close(ctx)
			m, err := rt.Instantiate(ctx, raw)
			if err != nil {
				t.Fatal(err)
			}
			mix := m.ExportedFunction("mix")
			if mix == nil {
				t.Fatal("missing mix")
			}
			for _, x := range []int32{-2147483648, -17, -1, 0, 1, 17, 2147483647} {
				for _, n := range []int32{1, 2, 3, 255, 256, 257, 4096} {
					stack := []uint64{uint64(uint32(x)), uint64(n)}
					if err := mix.CallWithStack(ctx, stack); err != nil {
						t.Fatal(err)
					}
					if got, want := int32(stack[0]), reference(x, n); got != want {
						t.Fatalf("mix(%d,%d)=%d, want %d", x, n, got, want)
					}
				}
			}
		})
	}
}
