//go:build !qbe

package main

import (
	"context"

	"github.com/tetratelabs/wazero/api"
	"github.com/tetratelabs/wazero/experimental"
)

// W-C has no host imports. Collect a stack at an actual listener exit in a
// separate, untimed run. The normal business runs have no listeners.
func diagnosticContext(s *run) context.Context {
	seen := make(map[uint32]bool)
	return experimental.WithFunctionListenerFactory(s.ctx, experimental.FunctionListenerFactoryFunc(func(api.FunctionDefinition) experimental.FunctionListener {
		return experimental.FunctionListenerFunc(func(_ context.Context, m api.Module, d api.FunctionDefinition, _ []uint64, _ experimental.StackIterator) {
			if !seen[d.Index()] {
				seen[d.Index()] = true
				s.stack()
				emit("listener", fields{"instance": m.Name(), "index": d.Index(), "exports": d.ExportNames()})
			}
		})
	}))
}
