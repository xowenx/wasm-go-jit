package main

import (
	_ "embed"
	"fmt"
	"os"
	. "probe.local/lab/common"
	"probe.local/lab/frames"
	"reflect"
	"runtime"
	"runtime/debug"
	"slices"
	"strings"
	"unsafe"
)

//go:embed frames.a
var raw []byte

type outer = func(int, func(int) int, func(int)) int
type inner = func(int, func(), func(int), bool) int
type sample struct {
	a, b  uintptr
	value int
	pan   any
	n     int
	notes []int
}

const depth = 512

//go:noinline
func stackAddr(p *byte) uintptr { return uintptr(unsafe.Pointer(p)) }

//go:noinline
func exercise(o outer, i inner, die bool, prefix string, lo, hi uintptr) (s sample) {
	var mark byte
	s.a = stackAddr(&mark)
	defer func() { s.pan = recover(); s.b = stackAddr(&mark); runtime.KeepAlive(&mark) }()
	note := func(v int) { s.notes = append(s.notes, v) }
	capture := func() {
		var pcs [640]uintptr
		n := runtime.Callers(1, pcs[:])
		it := runtime.CallersFrames(pcs[:n])
		var flow []string
		for {
			f, more := it.Next()
			if strings.HasPrefix(f.Function, prefix+".") {
				Check(f.PC >= lo && f.PC < hi && strings.HasSuffix(f.File, "/stack.go") && f.Line > 0, "frame PC/file mismatch: "+f.Function+" "+f.File)
				kind := strings.TrimPrefix(f.Function, prefix+".")
				if kind == "recurse" {
					s.n++
				}
				if len(flow) == 0 || flow[len(flow)-1] != kind {
					fmt.Printf("frame %s pc=%#x %s:%d\n", f.Function, f.PC, f.File, f.Line)
					flow = append(flow, kind)
				}
			} else if len(flow) > 0 && flow[len(flow)-1] == "Inner" {
				flow = append(flow, "host")
				fmt.Println("between:", f.Function)
			}
			if !more {
				break
			}
		}
		Check(slices.Equal(flow, []string{"recurse", "Inner", "host", "Outer"}), fmt.Sprint(flow))
	}
	s.value = o(depth, func(n int) int { return i(n, capture, note, die) }, note)
	return
}
func run(o outer, i inner, die bool, prefix string, lo, hi uintptr) sample {
	ch := make(chan sample)
	go func() { ch <- exercise(o, i, die, prefix, lo, hi) }()
	r := <-ch
	fmt.Printf("run %s fail=%v stackMarker=%#x->%#x moved=%v recursion=%d result=%d recovered=%v defers=%d\n", prefix, die, r.a, r.b, r.a != r.b, r.n, r.value, r.pan, len(r.notes))
	Check(r.n == depth+1 && r.a != r.b, "depth or stack relocation not demonstrated")
	Check(len(r.notes) == depth+3 && r.notes[depth+1] == 2 && r.notes[depth+2] == 1, "bad defer sequence")
	for k := 0; k <= depth; k++ {
		Check(r.notes[k] == 10+k, "defer order")
	}
	if die {
		Check(r.pan == 8321, "bad panic")
	} else {
		Check(r.pan == nil && r.value > 0, "unexpected panic")
	}
	return r
}
func meta(pc uintptr) uint32 {
	f := runtime.FuncForPC(pc)
	Check(f != nil && f.Entry() == pc, "missing runtime Func")
	return (*[4]uint32)(unsafe.Pointer(f))[3]
}
func main() {
	debug.SetGCPercent(-1)
	m, _, err := Load(raw, "dyn/frames", "dyn/frames.Outer")
	Must(err)
	Print(m, "dyn/frames.Outer")
	lo, hi, _, _, _ := m.Bounds()
	o := Func[outer](m, "dyn/frames.Outer")
	i := Func[inner](m, "dyn/frames.Inner")
	for _, name := range []string{"Outer", "Inner", "recurse", "LoopRecover"} {
		p := m.Syms["dyn/frames."+name]
		fmt.Printf("meta %s entry=%#x deferreturn=%#x\n", name, p, meta(p))
	}
	static := meta(reflect.ValueOf(frames.LoopRecover).Pointer())
	dyn := meta(m.Syms["dyn/frames.LoopRecover"])
	fmt.Printf("LoopRecover deferreturn static=%#x dynamic=%#x\n", static, dyn)
	if len(os.Args) > 1 {
		original := frames.LoopRecover()
		fmt.Println("static", original)
		result := Func[func() int](m, "dyn/frames.LoopRecover")()
		fmt.Println("dynamic", result)
		Check(original == 801 && result == original, "recovery result mismatch")
		Check(static == dyn && static > 0, "deferreturn mismatch")
		fmt.Println("PASS LoopRecover")
		return
	}
	for _, die := range []bool{false, true, false} {
		r := run(frames.Outer, frames.Inner, die, "probe.local/lab/frames", 0, ^uintptr(0))
		s := run(o, i, die, "dyn/frames", lo, hi)
		Check(r.value == s.value && r.pan == s.pan && slices.Equal(r.notes, s.notes), "different result")
	}
	fmt.Println("PASS chain")
}
