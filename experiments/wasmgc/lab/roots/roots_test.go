package roots

import (
	"fmt"
	"math"
	"strings"
	"testing"

	"lab.local/wasmgc/front"
)

func reject(t *testing.T, want string, fn func()) {
	t.Helper()
	defer func() {
		if e := recover(); e == nil || !strings.Contains(fmt.Sprint(e), want) {
			t.Fatalf("want %q, got %v", want, e)
		}
	}()
	fn()
}
func TestScopes(t *testing.T) {
	var layout front.Manifest
	i, j := New(&layout), New(&layout)
	a, b, z := i.Frame(), i.Frame(), j.Frame()
	if a.Lookup(0) != nil || a.give(nil) != 0 {
		t.Fatal("null")
	}
	x := new(Object)
	id := a.give(x)
	alias := a.give(x)
	if alias == id || b.give(x) == id {
		t.Fatal("tickets")
	}
	for _, f := range []*Frame{b, z} {
		reject(t, "foreign", func() { f.Lookup(id) })
	}
	reject(t, "unknown", func() { a.Lookup(math.MaxUint32) })
	if a.take(id) != x || a.Lookup(alias) != x {
		t.Fatal("alias")
	}
	reject(t, "stale", func() { a.Lookup(id) })
	a.Reset()
	if a.Count() != 0 || b.Count() != 1 || a.give(x) == alias {
		t.Fatal("reset/reuse")
	}
	reject(t, "stale", func() { a.Lookup(alias) })
	a.Reset()
	b.Reset()
	i.Close()
	reject(t, "closed", func() { a.give(x) })
	reject(t, "closed", func() { i.Frame() })
	if z.Count() != 0 {
		t.Fatal("sibling")
	}
}
func TestGraph(t *testing.T) {
	ref := front.Ref(0, true)
	i := New(&front.Manifest{Globals: []front.Val{ref}, Canonical: []int{0, 1, 0}, Types: []front.Layout{
		{Kind: front.Struct, Fields: []front.Field{{T: front.I32}, {T: ref, Mutable: true}}},
		{Kind: front.Array, Fields: []front.Field{{T: front.I32, Mutable: true}}},
		{Kind: front.Struct, Fields: []front.Field{{T: front.I32}, {T: ref, Mutable: true}}},
	}})
	f := i.Frame()
	op := func(name string, ty, field int, args ...uint32) uint32 {
		v := make([]uint64, len(args)+1)
		for j, n := range args {
			v[j] = uint64(n) | 0xfeed00000000
		}
		v[len(args)] = 91
		return f.Apply(front.Binding{Operation: name, Type: ty, Field: field, In: len(v)}, v)
	}
	copyID := func(x uint32) uint32 { return op("copy", -1, -1, x) }
	a := op("new", 0, -1, 17, 0)
	b := op("new", 2, -1, 25, copyID(a))
	op("set", 0, 1, copyID(a), copyID(b))
	if op("equal", -1, -1, copyID(a), copyID(b)) != 0 || op("equal", -1, -1, op("get", 0, 1, b), copyID(a)) != 1 {
		t.Fatal("identity")
	}
	op("global_write", -1, 0, a)
	if f.Count() != 0 || i.Count() != 1 {
		t.Fatal("persistent root")
	}
	f.Reset()
	p := op("global_read", -1, 0)
	if op("get", 0, 0, op("get", 0, 1, p)) != 25 {
		t.Fatal("global")
	}
	op("global_write", -1, 0, 0)
	if i.Count() != 0 || op("is_null", -1, -1, op("global_read", -1, 0)) != 1 {
		t.Fatal("release")
	}
	reject(t, "null reference at source offset 91", func() { op("get", 0, 0, 0) })
	x := op("array", 1, -1, 7, 2)
	if op("read", 1, -1, copyID(x), 1) != 7 {
		t.Fatal("array initializer")
	}
	op("write", 1, -1, copyID(x), 0, 9)
	if op("read", 1, -1, copyID(x), 0) != 9 || op("len", -1, -1, copyID(x)) != 2 {
		t.Fatal("array")
	}
	reject(t, "reference type mismatch", func() { op("get", 0, 0, copyID(x)) })
	reject(t, "out of bounds", func() { op("read", 1, -1, x, math.MaxUint32) })
	if f.Count() != 0 {
		t.Fatal(f.Count())
	}
}
