// Runtime compilation test for three fixed, trusted WasmGC inputs.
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
	"sync/atomic"
	"testing"
	"time"
)

// Enforce the exact fixtures. The compiler adapter is not a Wasm validator.
var allowed = map[string]string{
	"A": "5a4f278182cc671089a089ce0e3f142dbf900fa4169fddc7dacf575ff8dc7fd7",
	"B": "b32eccc26e0e7bae55699062c18132685a96ba519125cd89d86be1f9385a7c48",
	"C": "66e5e2f03e07f03ec692c8e548e5c2b8aa82122577e67d8cdffb1dcdb921d100",
}

type factory = func(func()) (func(int32) int32, func() int32)
type code struct{ newGuest factory }
type live struct{ eval func(int32) int32 }
type engine struct {
	tmp, linker, logs, mode string
	compile                 func([]string, string)
	cache                   map[[32]byte]*code // owned by one compiler coordinator
	active                  atomic.Pointer[live]
}

func must(err error) {
	if err != nil {
		panic(err)
	}
}
func check(v bool, msg string) {
	if !v {
		panic(msg)
	}
}
func read(p string) []byte        { data, err := os.ReadFile(p); must(err); return data }
func write(p string, data []byte) { must(os.WriteFile(p, data, 0600)) }
func noOp()                       {}
func nullTrap(f func() int32) (trapped bool) {
	defer func() {
		if x := recover(); x != nil {
			if x != "wasm: null reference" {
				panic(x)
			}
			trapped = true
		}
	}()
	_ = f()
	return
}
func (e *engine) call(x int32) int32          { return e.active.Load().eval(x) }
func (e *engine) publish(f func(int32) int32) { e.active.Store(&live{eval: f}) }

func runTool(cmd *exec.Cmd) ([]byte, time.Duration) {
	start := time.Now()
	out, err := cmd.CombinedOutput()
	if err != nil {
		fmt.Fprintln(os.Stderr, string(out))
		panic(err)
	}
	return out, time.Since(start)
}

// A miss uses a fresh compiler process or the in-process compiler plugin,
// followed by the regular linker. The host never needs to generate Go syntax for a Wasm body.
// The key is process-local. This demo uses one immutable toolchain and ABI.
func (e *engine) load(label string, raw []byte) *code {
	h := sha256.Sum256(raw)
	check(fmt.Sprintf("%x", h) == allowed[label], "unsupported input")
	if c, ok := e.cache[h]; ok {
		fmt.Printf("cache-hit label=%s module=%x\n", label, h[:6])
		return c
	}
	pkg := fmt.Sprintf("example.org/wasmjitlab/m%x", h)
	prefix := filepath.Join(e.tmp, fmt.Sprintf("m%x", h))
	src, archive, lib := prefix+".wasm", prefix+".a", prefix+".so"
	for _, p := range []string{lib, archive} {
		_, err := os.Stat(p)
		check(os.IsNotExist(err), "stale compiled guest")
	}
	write(src, raw)
	cfg := filepath.Join(e.tmp, "deps.cfg")
	args := []string{"-o", archive, "-p", pkg,
		"-lang=go1.27", "-complete", "-installsuffix", "dynlink", "-goversion", runtime.Version(),
		"-dynlink", "-importcfg", cfg, "-pack"}
	if e.mode == "normal" || e.mode == "noinline" {
		args = append(args, "-S", "-m=2", "-d=wb,ssa/check/on")
	}
	if e.mode == "noinline" {
		args = append(args, "-l")
	}
	args = append(args, filepath.Join(e.tmp, "guest.go"))
	var ct time.Duration
	if e.compile != nil {
		// The compiler itself lives inside this host in this mode.
		now := time.Now()
		e.compile(args, src)
		ct = time.Since(now)
	} else {
		cmd := exec.Command(filepath.Join(e.tmp, "ircompile"), args...)
		cmd.Env = append(os.Environ(), "WASM_IR_PATH="+src)
		log, elapsed := runTool(cmd)
		ct = elapsed
		check(bytes.Contains(log, []byte("WASM-IR Eval")), "compiler did not consume Wasm")
		if e.mode != "timing" {
			write(filepath.Join(e.logs, label+".log"), log)
		}
	}
	_, lt := runTool(exec.Command(e.linker, "-o", lib, "-importcfg", cfg, "-installsuffix", "dynlink",
		"-pluginpath", pkg, "-buildmode=plugin", "-w", "-extld=gcc", archive))
	now := time.Now()
	p, err := plugin.Open(lib)
	must(err)
	sym, err := p.Lookup("NewGuest")
	must(err)
	c := &code{newGuest: sym.(factory)}
	ot := time.Since(now)
	e.cache[h] = c
	stat, err := os.Stat(lib)
	must(err)
	fmt.Printf("load label=%s module=%x compile_us=%d link_us=%d open_lookup_us=%d file_bytes=%d\n",
		label, h[:6], ct.Microseconds(), lt.Microseconds(), ot.Microseconds(), stat.Size())
	return c
}

func inspect(label string, c *code, add int32, keep bool) {
	eval, readHeld := c.newGuest(noOp)
	check(nullTrap(readHeld), "read of null should trap")
	check(eval(17) == 17+add, "bad answer")
	runtime.GC()
	if keep {
		check(readHeld() == 17, "reference lost after GC")
	} else {
		check(nullTrap(readHeld), "unexpected retained object")
	}
	alloc := testing.AllocsPerRun(10000, func() {
		if eval(17) != 17+add {
			panic("wrong value")
		}
	})
	other, readOther := c.newGuest(noOp)
	check(nullTrap(readOther), "new instance has stale state")
	check(other(-40) == -40+add, "bad signed result")
	if keep {
		check(readOther() == -40 && readHeld() == 17, "globals shared across instances")
		check(alloc == 1, "expected one allocation per call")
	} else {
		check(alloc == 0, "unexpected local allocation")
	}
	check(eval(2147483647) == int32(2147483647)+add, "bad wrapping i32.add")
	fmt.Printf("check label=%s result=%d allocs_per_eval=%.0f retained=%t isolated=true null_trap=true wrap=true\n", label, 17+add, alloc, keep)
}
func main() {
	if len(os.Args) != 5 {
		panic("host WORKDIR LINKER LOGDIR MODE")
	}
	e := engine{tmp: os.Args[1], linker: os.Args[2], logs: os.Args[3], mode: os.Args[4], cache: make(map[[32]byte]*code)}
	pid := os.Getpid()
	fmt.Printf("ready pid=%d go=%s platform=%s/%s entries=%d\n", pid, runtime.Version(), runtime.GOOS, runtime.GOARCH, len(e.cache))
	if e.mode == "inproc" {
		start := time.Now()
		compiler, err := plugin.Open(filepath.Join(e.tmp, "ircompile.so"))
		must(err)
		entry, err := compiler.Lookup("Compile")
		must(err)
		e.compile = entry.(func([]string, string))
		fmt.Printf("inproc compiler_loaded pid=%d open_us=%d\n", os.Getpid(), time.Since(start).Microseconds())
	}
	get := func(label string) *code {
		return e.load(label, read(filepath.Join("fixtures", label+".wasm")))
	}
	a := get("A")
	inspect("A", a, 25, false)
	b := get("B")
	inspect("B", b, 25, true)
	// Park a B frame during an imported call. C does not exist yet.
	entered, release := make(chan struct{}), make(chan struct{})
	result := make(chan int32, 1)
	old, oldRead := b.newGuest(func() { close(entered); <-release })
	e.publish(old)
	go func() { result <- e.call(17) }()
	<-entered
	runtime.GC()
	check(oldRead() == 17, "suspended B lost its object")
	fmt.Println("paused=B in_import=true gc=true")
	c := get("C")
	next, nextRead := c.newGuest(noOp)
	e.publish(next)
	fast := e.call(17)
	check(fast == 43, "new call must use C")
	check(e.call(88) == 114 && nextRead() == 88, "C instance lost its object")
	runtime.GC()
	check(oldRead() == 17, "B instance was disturbed by publishing C")
	close(release)
	slow := <-result
	check(slow == 42, "old call must finish on B")
	fmt.Printf("publish old_inflight_B=%d new_C=%d old_held=%d new_held=%d\n", slow, fast, oldRead(), nextRead())
	inspect("C", c, 26, true)
	back := get("A")
	check(a == back, "cache not reused")
	f, _ := back.newGuest(noOp)
	e.publish(f)
	check(e.call(17) == 42 && len(e.cache) == 3 && os.Getpid() == pid, "bad final state")
	fmt.Printf("done pid=%d compiled=%d cache_hits=1 result=%d PASS\n", pid, len(e.cache), e.call(17))
}
