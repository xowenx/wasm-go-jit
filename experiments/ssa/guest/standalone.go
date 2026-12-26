//go:build wasmstatic

package main

import (
	"fmt"
	"runtime"
)

func main() {
	runtime.GOMAXPROCS(1)
	phases := int32(0)
	ans, h := Run(50_000_000, 0, func(i int32) {
		phases++
		if phases != i {
			panic("phase order")
		}
		runtime.GC()
		a, b := Alive()
		if a != (i <= 4) || b != (i <= 4) {
			panic("root liveness")
		}
	})
	fmt.Printf("Go static answer=%d hash=%d phases=%d\n", ans, h, phases)
	if h != 1588070907 || phases != 6 {
		panic("invalid result")
	}
}
