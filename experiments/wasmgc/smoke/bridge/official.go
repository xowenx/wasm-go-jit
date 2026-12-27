//go:build !qbe

// Package bridge selects a single public Wasm API at build time. It does not
// interpret Wasm, translate imports or provide a fallback execution tier.
package bridge

import (
	"context"
	"fmt"

	"github.com/tetratelabs/wazero"
	"github.com/tetratelabs/wazero/api"
)

type (
	Runtime            = wazero.Runtime
	RuntimeConfig      = wazero.RuntimeConfig
	CompiledModule     = wazero.CompiledModule
	ModuleConfig       = wazero.ModuleConfig
	CompilationCache   = wazero.CompilationCache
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
	switch mode {
	case "L-I":
		return wazero.NewRuntimeConfigInterpreter(), nil
	case "L-C", "W-C":
		return wazero.NewRuntimeConfigCompiler(), nil
	default:
		return nil, fmt.Errorf("unsupported official wazero mode %q", mode)
	}
}

func NewRuntimeWithConfig(ctx context.Context, c RuntimeConfig) Runtime {
	return wazero.NewRuntimeWithConfig(ctx, c)
}

func NewCompilationCache() CompilationCache { return wazero.NewCompilationCache() }
func NewModuleConfig() ModuleConfig         { return wazero.NewModuleConfig() }

// DecodeU32 reads the i32 width specified by the Wasm function type.
func DecodeU32(v uint64) uint32 { return api.DecodeU32(v) }
