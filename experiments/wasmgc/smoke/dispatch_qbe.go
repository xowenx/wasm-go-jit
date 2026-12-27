//go:build qbe

package main

import "context"

func diagnosticContext(*run) context.Context { panic("W-C listener requires official wazero") }
