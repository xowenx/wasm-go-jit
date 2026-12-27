package main

import (
	_ "embed"
	"encoding/binary"
	"fmt"
	"github.com/pkujhd/goloader/link"
	. "probe.local/lab/common"
	"probe.local/lab/roots"
	"runtime"
	"runtime/debug"
	"sync/atomic"
	"unsafe"
	"weak"
)

//go:embed roots.a
var objects []byte

type blob = roots.Blob
type testfn = func(func() *blob, func(), func(*blob) bool) uint64
type storefn = func(**blob, *blob)
type parked struct {
	before, after, pc uintptr
	who               string
}

//go:noinline
func factory(w *weak.Pointer[blob], seed uint64) *blob {
	p := new(blob)
	for k := range p {
		p[k] = seed + uint64(k)*37
	}
	*w = weak.Make(p)
	return p
}

//go:noinline
func alive(w weak.Pointer[blob]) bool { return w.Value() != nil }

//go:noinline
func addr(p *byte) uintptr { return uintptr(unsafe.Pointer(p)) }

//go:noinline
func grow(n int) int {
	var buf [2048]byte
	buf[n&2047] = byte(n + 1)
	if n == 0 {
		return int(buf[n])
	}
	return grow(n-1) + int(buf[n&2047])
}

//go:noinline
func park(signal chan<- parked, resume <-chan struct{}, want string) {
	var marker byte
	before := addr(&marker)
	Check(grow(400) > 0, "stack work")
	after := addr(&marker)
	runtime.KeepAlive(&marker)
	var pcs [20]uintptr
	frames := runtime.CallersFrames(pcs[:runtime.Callers(1, pcs[:])])
	for {
		f, more := frames.Next()
		if f.Function == want {
			signal <- parked{before, after, f.PC, f.Function}
			<-resume
			return
		}
		if !more {
			panic("missing held frame " + want)
		}
	}
}

//go:noinline
func pressure() {
	var deps [256][]byte
	for i := range deps {
		deps[i] = make([]byte, 8192)
		deps[i][0] = byte(i)
	}
	runtime.GC()
	runtime.KeepAlive(deps)
}
func dead(w weak.Pointer[blob]) int {
	for k := 1; k <= 8; k++ {
		runtime.GC()
		if !alive(w) {
			return k
		}
	}
	panic("no calibrated post-release observation")
}
func checkOne(m *link.CodeModule, fn testfn, name string, hold bool, seed uint64) {
	var w weak.Pointer[blob]
	sig := make(chan parked)
	back := make(chan struct{})
	end := make(chan uint64)
	go func() {
		end <- fn(func() *blob { return factory(&w, seed) }, func() { park(sig, back, name) }, func(p *blob) bool { return weak.Make(p) == w })
	}()
	info := <-sig
	Check(info.before != info.after, "stack not moved")
	Check(w != (weak.Pointer[blob]{}), "no weak observation")
	mi, bits, bitmap := -1, -1, []byte{}
	if m != nil {
		mi, bits, bitmap = m.LocalMap(info.pc)
		if hold {
			Check(bits == 1 && len(bitmap) == 1 && bitmap[0] == 1, "local pointer bit absent")
		} else {
			Check(bits == 0, "unexpected live local")
		}
	}
	for range 4 {
		pressure()
	}
	seen := alive(w)
	if hold != seen {
		panic(fmt.Sprintf("liveness mismatch %s live=%t", name, seen))
	}
	close(back)
	x := <-end
	Check(x == seed^(seed+80*37)^(seed+256*37), "wrong payload")
	released := dead(w)
	fmt.Printf("stack %s id=%d moved=%#x->%#x pc=%#x localIndex=%d bits=%d map=%x parkedLive=%v identityChecked=%v gcUntilNil=%d\n", name, seed, info.before, info.after, info.pc, mi, bits, bitmap, seen, hold, released)
}
func checkWB(m *link.CodeModule) {
	raw := m.CodeBytes("dyn/roots.Store", 32)
	pc := m.Syms["dyn/roots.Store"]
	// Verified below against offsets of this exact go tool compile -S listing.
	for _, s := range []struct {
		name      string
		off, next int
	}{{"runtime.writeBarrier", 12, 17}, {"runtime.gcWriteBarrier2", 23, 27}} {
		p := uintptr(int64(pc) + int64(s.next) + int64(int32(binary.LittleEndian.Uint32(raw[s.off:]))))
		fmt.Printf("Store %s resolved=%#x wanted=%#x\n", s.name, p, Symbol(s.name))
		Check(p == Symbol(s.name), "barrier relocation")
	}
}

//go:noinline
func markStore(store storefn, dst **blob, seed uint64) (weak.Pointer[blob], bool) {
	var w weak.Pointer[blob]
	p := factory(&w, seed)
	gcphase := (*uint32)(unsafe.Pointer(Symbol("runtime.gcphase")))
	wb := (*uint32)(unsafe.Pointer(Symbol("runtime.writeBarrier")))
	Check(atomic.LoadUint32(gcphase) == 0, "unexpected overlapping GC")
	done := make(chan struct{})
	go func() { runtime.GC(); close(done) }()
	for atomic.LoadUint32(gcphase) != 1 {
		select {
		case <-done:
			return w, false
		default:
			runtime.Gosched()
		}
	}
	in := atomic.LoadUint32(wb) == 1
	store(dst, p)
	during := in && atomic.LoadUint32(wb) == 1 && atomic.LoadUint32(gcphase) == 1
	<-done
	return w, during
}

//go:noinline
func stored(dst **blob, w weak.Pointer[blob], seed uint64) bool {
	return *dst != nil && weak.Make(*dst) == w && (*dst)[80] == seed+80*37 && alive(w)
}
func barrier(tag string, store storefn) {
	budget := make([]*int, 2<<20)
	v := 31
	for j := range budget {
		budget[j] = &v
	}
	dst := new(*blob)
	runtime.GC()
	got := 0
	for j := 1; j <= 32 && got < 8; j++ {
		*dst = nil
		w, during := markStore(store, dst, uint64(j))
		if !during {
			fmt.Printf("barrier %s round=%d not observed\n", tag, j)
			continue
		}
		runtime.GC()
		Check(stored(dst, w, uint64(j)), "missing stored pointer")
		got++
		*dst = nil
		fmt.Printf("barrier %s round=%d phase=mark enabled=1 identity=ok gcUntilNil=%d\n", tag, j, dead(w))
	}
	Check(got == 8, "insufficient observed mark-phase stores")
	runtime.KeepAlive(budget)
	runtime.KeepAlive(dst)
}
func main() {
	debug.SetGCPercent(-1)
	m, _, err := Load(objects, "dyn/roots", "dyn/roots.Hold")
	Must(err)
	Print(m, "dyn/roots.Hold")
	checkWB(m)
	hold := Func[testfn](m, "dyn/roots.Hold")
	drop := Func[testfn](m, "dyn/roots.Drop")
	for k := uint64(1); k <= 16; k++ {
		checkOne(nil, roots.Drop, "probe.local/lab/roots.Drop", false, k)
		checkOne(nil, roots.Hold, "probe.local/lab/roots.Hold", true, k+90)
		checkOne(m, drop, "dyn/roots.Drop", false, k+200)
		checkOne(m, hold, "dyn/roots.Hold", true, k+330)
	}
	barrier("static", roots.Store)
	barrier("dynamic", Func[storefn](m, "dyn/roots.Store"))
	fmt.Println("PASS P3")
}
