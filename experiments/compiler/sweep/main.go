// Compile every signed one-byte i32 constant for both object lifetimes.
// A fresh process is an oracle for detecting stale compiler state, not an
// independent oracle for the Wasm translation. No plugins are linked here.
package main

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"plugin"
	"runtime"
	"slices"
	"time"
)

func must(err error) {
	if err != nil {
		panic(err)
	}
}
func read(path string) []byte { b, e := os.ReadFile(path); must(e); return b }
func main() {
	dir := os.Args[1]
	p, err := plugin.Open(filepath.Join(dir, "ircompile.so"))
	must(err)
	s, err := p.Lookup("Compile")
	must(err)
	compile := s.(func([]string, string))
	src := filepath.Join(dir, "sweep.wasm")
	a, b := filepath.Join(dir, "loop.a"), filepath.Join(dir, "fresh.a")
	ref := filepath.Join(dir, "ircompile")
	templates := [][]byte{read("fixtures/A.wasm"), read("fixtures/B.wasm")}
	var durations []int64
	for k := 0; k < 128; k++ {
		for j, t := range templates {
			idx := bytes.Index(t, []byte{0x41, 0x19, 0x6a})
			if idx < 0 {
				panic("missing i32.const")
			}
			raw := bytes.Clone(t)
			raw[idx+1] = byte(k)
			must(os.WriteFile(src, raw, 0600))
			pkg := fmt.Sprintf("example.org/wasmjitlab/s%x", sha256.Sum256(raw))
			args := []string{"-o", a, "-p", pkg, "-lang=go1.27", "-complete", "-installsuffix", "dynlink",
				"-goversion", runtime.Version(), "-dynlink", "-importcfg", filepath.Join(dir, "deps.cfg"),
				"-pack", filepath.Join(dir, "guest.go")}
			start := time.Now()
			compile(args, src)
			durations = append(durations, time.Since(start).Microseconds())
			args[1] = b
			cmd := exec.Command(ref, args...)
			cmd.Env = append(os.Environ(), "WASM_IR_PATH="+src)
			if out, err := cmd.CombinedOutput(); err != nil {
				fmt.Fprintln(os.Stderr, string(out))
				panic(err)
			}
			if !bytes.Equal(read(a), read(b)) {
				panic(fmt.Sprintf("archive mismatch byte=%d global=%d", k, j))
			}
			must(os.Remove(a))
			must(os.Remove(b))
		}
		if k%32 == 31 {
			runtime.GC()
			fmt.Printf("same pid=%d checked=%d\n", os.Getpid(), len(durations))
		}
	}
	slices.Sort(durations)
	fmt.Printf("sweep PASS signed_constants=-64..63 layouts=2 byte_identical=%d compile_median_us=%.1f\n", len(durations), float64(durations[127]+durations[128])/2)
}
