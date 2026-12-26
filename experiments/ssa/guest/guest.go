// The two guest function bodies are provided by the bytecode-to-SSA front end.
// The declarations below define their ABI and deliberately fail if unmodified.
package main

import "weak"

type Node struct {
	Value int32
	Next  *Node
}
type Instance struct {
	Hash   int32
	Layout [0]Node // type witness for the fixture's recursive GC type; no roots
}

//go:noinline
func Burn(n int32, env *Instance) { panic("Burn stub ran") }

//go:noinline
func Probe(n, trap int32, env *Instance) int32 { panic("Probe stub ran") }

// Helpers written in Go. This probe runs one invocation at a time.
var observed [2]weak.Pointer[Node]
var created int
var onPhase func(int32)

//go:noinline
func Watch(p *Node) {
	observed[created] = weak.Make(p)
	created++
}

//go:noinline
func Phase(i int32) { onPhase(i) }

//go:noinline
func WasmTrap() { panic("Wasm unreachable") }

//go:noinline
func Alive() (bool, bool) { return observed[0].Value() != nil, observed[1].Value() != nil }

func Run(n, trap int32, cb func(int32)) (int32, int32) {
	observed = [2]weak.Pointer[Node]{}
	created = 0
	onPhase = cb
	defer func() { onPhase = nil }()
	env := Instance{Hash: 123}
	ans := Probe(n, trap, &env)
	return ans, env.Hash
}
