// Compile the four additional trusted WATs before running any guest.
package main

import (
	"os"
	"path/filepath"

	"github.com/go-quickjs/go-quickjs/wasm/wat"
)

func main() {
	for _, name := range []string{"small", "cold", "objects", "startfail"} {
		src, err := os.ReadFile(filepath.Join("fixtures", name+".wat"))
		if err != nil {
			panic(err)
		}
		bin, err := wat.Compile(src)
		if err != nil {
			panic(err)
		}
		if err = os.WriteFile(filepath.Join(os.Args[1], name+".wasm"), bin, 0644); err != nil {
			panic(err)
		}
	}
}
