// Build reference artifacts once for the semantic tests. The measured
// end-to-end path invokes front.Lower independently on every cold request.
package main

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"

	"lab.local/wasmgc/front"
)

func must(err error) {
	if err != nil {
		panic(err)
	}
}
func read(path string) []byte        { p, e := os.ReadFile(path); must(e); return p }
func write(path string, data []byte) { must(os.WriteFile(path, data, 0600)) }
func main() {
	in, out := os.Args[1], os.Args[2]
	must(os.MkdirAll(out, 0700))
	src := read(filepath.Join(in, "original.wasm"))
	for _, v := range []string{"constant", "length", "renumber"} {
		b, n, e := front.Variant(src, v)
		must(e)
		write(filepath.Join(out, v+".source"), b)
		write(filepath.Join(in, v+".wasm"), b)
		fmt.Printf("variant %s %d %s\n", v, n, front.SHA(b))
	}
	for _, name := range os.Args[3:] {
		b := read(filepath.Join(in, name+".wasm"))
		p, e := front.Lower(b)
		must(e)
		meta, e := json.MarshalIndent(p, "", "  ")
		must(e)
		write(filepath.Join(out, name+".json"), append(meta, '\n'))
		write(filepath.Join(out, name+".wasm"), p.Wasm)
		fmt.Printf("lowered %s %d %d %d %s %s\n", name, len(b), len(p.Wasm), len(p.Manifest.Imports), p.OutputSHA, p.ManifestSHA)
	}
}
