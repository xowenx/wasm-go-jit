// Decode complete binaries and preserve offsets and validation errors as JSONL.
package main

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"

	"lab.local/wasmgc/front"
)

func main() {
	for _, name := range os.Args[1:] {
		raw, err := os.ReadFile(name)
		if err != nil {
			panic(err)
		}
		m, err := front.Decode(raw)
		row := map[string]any{"file": filepath.Base(name), "sha256": fmt.Sprintf("%x", sha256.Sum256(raw)),
			"length": len(raw), "ir": m, "issue": err}
		if e := json.NewEncoder(os.Stdout).Encode(row); e != nil {
			panic(e)
		}
	}
}
