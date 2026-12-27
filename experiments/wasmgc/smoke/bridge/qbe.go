//go:build qbe

// Package bridge selects one public Wasm API. The jit/wasm runtime has no
// interpreter. Use its GoModuleFunc and Call bridges without touching PCs.
package bridge

import (
	"context"
	"fmt"

	"modernc.org/jit/wasm"
	"modernc.org/jit/wasm/api"
)

type (
	Runtime            = wasm.Runtime
	RuntimeConfig      = wasm.RuntimeConfig
	CompiledModule     = wasm.CompiledModule
	ModuleConfig       = wasm.ModuleConfig
	CompilationCache   = wasm.CompilationCache
	Module             = api.Module
	Function           = api.Function
	FunctionDefinition = api.FunctionDefinition
	GoModuleFunc       = api.GoModuleFunc
	GoFunc             = api.GoFunc
	Memory             = api.Memory
)

const (
	I32 = api.ValueTypeI32
	I64 = api.ValueTypeI64
)

func Config(mode string) (RuntimeConfig, error) {
	if mode != "L-Q" {
		return nil, fmt.Errorf("unsupported jit/wasm mode %q", mode)
	}
	return wasm.NewRuntimeConfigCompiler(), nil
}

func NewRuntimeWithConfig(ctx context.Context, c RuntimeConfig) Runtime {
	return wasm.NewRuntimeWithConfig(ctx, c)
}

func NewCompilationCache() CompilationCache { return wasm.NewCompilationCache() }
func NewModuleConfig() ModuleConfig         { return wasm.NewModuleConfig() }

// DecodeU32 reads the i32 width specified by the Wasm function type.
func DecodeU32(v uint64) uint32 { return api.DecodeU32(v) }
