package main

import (
	"bytes"
	"cmd/objfile/goobj"
	"cmd/objfile/objabi"
	_ "embed"
	"fmt"
	"github.com/pkujhd/goloader/obj"
	. "probe.local/lab/common"
	"probe.local/lab/va"
	"probe.local/lab/vb"
	"reflect"
	"runtime"
	"strings"
)

//go:embed va.a
var a []byte

//go:embed vb.a
var b []byte

//go:embed missing.a
var missing []byte

type eval = func(uint32) uint32

func check(f, g eval, tag string) {
	cases := []uint32{0, 1, 7, 8, 17, 0x7fffffff, 0x80000000, 0xfffffff0, 0xfffffffe, 0xffffffff}
	x := uint32(11)
	for range 4096 {
		x = x*1664525 + 1013904223
		cases = append(cases, x)
	}
	for _, i := range cases {
		if got, want := f(i), g(i); got != want {
			panic(fmt.Sprintf("%s(%x): got=%x want=%x", tag, i, got, want))
		}
	}
	fmt.Printf("%s staticPC=%#x dynPC=%#x matches=%d max=%d\n", tag, reflect.ValueOf(g).Pointer(), reflect.ValueOf(f).Pointer(), len(cases), f(0xffffffff))
}
func badReloc(orig []byte) []byte {
	data := bytes.Clone(orig)
	raw, err := obj.ObjectBytes(data)
	Must(err)
	r := goobj.NewReaderFromBytes(raw, false)
	for i := range uint32(r.NSym()) {
		if r.Sym(i).Name(r) == "dyn/va.Eval" {
			for j := range r.NReloc(i) {
				x := r.Reloc(i, j)
				if x.Type() == uint16(objabi.R_CALL) {
					x.SetType(30000)
					return data
				}
			}
		}
	}
	panic("expected R_CALL not present")
}
func main() {
	Must(Init())
	fmt.Println("Go", runtime.Version(), "expected", strings.TrimSpace(objabi.HeaderString()))
	ma, _, e := Load(a, "dyn/va", "dyn/va.Eval")
	Must(e)
	Print(ma, "dyn/va.Eval")
	fa := Func[eval](ma, "dyn/va.Eval")
	check(fa, va.Eval, "A")
	mb, _, e := Load(b, "dyn/vb", "dyn/vb.Eval")
	Must(e)
	Print(mb, "dyn/vb.Eval")
	fb := Func[eval](mb, "dyn/vb.Eval")
	check(fb, vb.Eval, "B")
	Check(fa(17) != fb(17), "versions not distinct")
	runtime.GC()
	for _, c := range []struct {
		label, pkg, msg string
		data            []byte
	}{
		{"badMagic", "dyn/va", "archive magic", a[1:]},
		{"truncated", "dyn/va", "archive size", a[:len(a)-12]},
		{"version", "dyn/va", "ABI or version", bytes.ReplaceAll(a, []byte("go1.27.5"), []byte("go1.27.4"))},
		{"arch", "dyn/va", "ABI or version", bytes.ReplaceAll(a, []byte("GOAMD64=v1"), []byte("GOAMD64=v3"))},
		{"symbol", "dyn/missing", "Absent", missing},
		{"reloc", "dyn/va", "unknown reloc", badReloc(a)},
	} {
		m, _, e := Load(c.data, c.pkg, c.pkg+".Eval")
		if e == nil || m != nil || !strings.Contains(e.Error(), c.msg) {
			panic(fmt.Sprintf("bad rejection: %s %v", c.label, e))
		}
		Check(fa(17) == va.Eval(17) && fb(17) == vb.Eval(17), "old entry broken")
		fmt.Printf("reject %s: %s | old A/B OK\n", c.label, strings.TrimSpace(e.Error()))
	}
	check(fa, va.Eval, "A-recheck")
	check(fb, vb.Eval, "B-recheck")
	fmt.Println("PASS")
}
