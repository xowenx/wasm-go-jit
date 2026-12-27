// Package common is a local test harness for fixed, trusted Go 1.27.5 fixtures.
package common

import (
	"fmt"
	"github.com/pkujhd/goloader/link"
	"os"
	"runtime"
	"strings"
	"sync"
	"time"
	"unsafe"
)

var table map[string]uintptr
var loaded []*link.CodeModule
var serial sync.Mutex
var registry = sync.OnceValue(func() error {
	table = make(map[string]uintptr)
	return link.RegSymbol(table)
})

func Init() error { return registry() }
func Must(err error) {
	if err != nil {
		panic(err)
	}
}
func Check(x bool, msg string) {
	if !x {
		panic(msg)
	}
}
func Load(blob []byte, pkg, entry string) (m *link.CodeModule, t0 time.Time, err error) {
	serial.Lock()
	defer serial.Unlock()
	if err = Init(); err != nil {
		return
	}
	t0 = time.Now()
	l, err := link.ReadMemory(blob, pkg)
	if err != nil {
		return nil, t0, err
	}
	sym, ok := l.SymMap[entry]
	if !ok || sym.Func == nil {
		return nil, t0, fmt.Errorf("missing entry %s", entry)
	}
	m, err = link.Load(l, table)
	if err != nil {
		return nil, t0, err
	}
	loaded = append(loaded, m)
	pc := m.Syms[entry]
	lo, hi, _, _, _ := m.Bounds()
	if pc < lo || pc >= hi {
		return nil, t0, fmt.Errorf("entry outside module %x [%x,%x)", pc, lo, hi)
	}
	f := runtime.FuncForPC(pc)
	if f == nil || f.Name() != entry || f.Entry() != pc {
		return nil, t0, fmt.Errorf("unexpected PC metadata %x %v", pc, f)
	}
	return
}
func Func[T any](m *link.CodeModule, name string) T {
	pc := m.Syms[name]
	Check(pc != 0, "missing "+name)
	fv := &struct{ p uintptr }{pc}
	return *(*T)(unsafe.Pointer(&fv))
}
func Mapping(pc uintptr) string {
	data, err := os.ReadFile("/proc/self/maps")
	Must(err)
	for _, line := range strings.Split(string(data), "\n") {
		var lo, hi uintptr
		if n, _ := fmt.Sscanf(line, "%x-%x", &lo, &hi); n == 2 && pc >= lo && pc < hi {
			return line
		}
	}
	return ""
}
func Print(m *link.CodeModule, entry string) {
	lo, hi, cs, ds, pcln := m.Bounds()
	pc := m.Syms[entry]
	mapping := Mapping(pc)
	fmt.Printf("%s pc=%#x code=[%#x,%#x) codeMap=%d dataMap=%d pclntab=%d mapping=%s\n", entry, pc, lo, hi, cs, ds, pcln, mapping)
	Check(strings.Contains(mapping, " r-xp "), "entry must be RX")
}

func Symbol(name string) uintptr {
	p := table[name]
	Check(p != 0, "missing host symbol "+name)
	return p
}
