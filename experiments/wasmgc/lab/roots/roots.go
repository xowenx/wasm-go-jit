// Package roots holds a graph in ordinary, scanned Go memory. A handle is an
// opaque, non-reused number, never an address. A frame belongs to one entry
// from the host. Nested Wasm calls transfer ownership on the operand stack.
package roots

import (
	"fmt"
	"math"
	"sync/atomic"

	"lab.local/wasmgc/front"
)

type Object struct {
	Type     int
	Values   [2]uint32
	Links    [2]*Object
	Elements []uint32
}

type Instance struct {
	layout  *front.Manifest
	globals []*Object
	closed  bool
}

type Frame struct {
	owner *Instance
	live  map[uint32]*Object
	// Optional diagnostics and a per-call allocation control. A negative
	// limit disables the control. It is not a Go heap or JIT code budget.
	Observe   func(*Object)
	Peak      int
	Remaining int
}

func New(layout *front.Manifest) *Instance {
	return &Instance{layout: layout, globals: make([]*Object, len(layout.Globals))}
}
func (s *Instance) Frame() *Frame {
	if s.closed {
		panic("instance closed")
	}
	return &Frame{owner: s, live: make(map[uint32]*Object), Remaining: -1}
}
func (s *Instance) Close() { clear(s.globals); s.closed = true }
func (s *Instance) Count() int {
	total := 0
	for _, g := range s.globals {
		if g != nil {
			total++
		}
	}
	return total
}
func (f *Frame) Count() int { return len(f.live) }
func (f *Frame) Reset()     { clear(f.live); f.Peak = 0 }

var issued atomic.Uint64

func (f *Frame) give(x *Object) uint32 {
	if f.owner.closed {
		panic("instance closed")
	}
	if x == nil {
		return 0
	}
	// Never wrap, including across instances, re-entry and name reuse.
	id := issued.Add(1)
	if id > math.MaxUint32 {
		panic("handle space exhausted")
	}
	f.live[uint32(id)] = x
	if f.Observe != nil && len(f.live) > f.Peak {
		f.Peak = len(f.live)
	}
	return uint32(id)
}
func (f *Frame) Lookup(h uint32) *Object {
	if f.owner.closed {
		panic("instance closed")
	}
	if h == 0 {
		return nil
	}
	x := f.live[h]
	if x == nil {
		panic(fmt.Sprintf("unknown, stale or foreign handle %d", h))
	}
	return x
}
func (f *Frame) take(h uint32) *Object {
	x := f.Lookup(h)
	if x != nil {
		delete(f.live, h)
	}
	return x
}
func bit(ok bool) uint32 {
	if ok {
		return 1
	}
	return 0
}
func (f *Frame) check(x *Object, t front.Val, at uint32) *Object {
	if x == nil {
		if !t.Nullable() {
			panic(fmt.Sprintf("null reference at source offset %d", at))
		}
	} else {
		c := f.owner.layout.Canonical
		if t < 0 || c[x.Type] != c[t.Index()] {
			panic(fmt.Sprintf("reference type mismatch at source offset %d", at))
		}
	}
	return x
}
func (f *Frame) allocate(ty int, at uint32) *Object {
	if f.Remaining == 0 {
		panic(fmt.Sprintf("object allocation limit at source offset %d", at))
	}
	if f.Remaining > 0 {
		f.Remaining--
	}
	x := &Object{Type: ty}
	if f.Observe != nil {
		f.Observe(x)
	}
	return x
}

// Apply operates only on the front end's validated manifest. All arguments
// are Wasm i32. The last argument is the original opcode's byte position.
func (f *Frame) Apply(b front.Binding, v []uint64) uint32 {
	if f.owner.closed {
		panic("instance closed")
	}
	at := uint32(v[b.In-1])
	arg := func(i int) uint32 { return uint32(v[i]) }
	must := func(x *Object) *Object {
		if x == nil {
			panic(fmt.Sprintf("null reference at source offset %d", at))
		}
		return x
	}
	base := func() *Object { return f.check(f.take(arg(0)), front.Ref(b.Type, false), at) }
	m := f.owner.layout
	switch b.Operation {
	case "drop":
		f.take(arg(0))
	case "copy":
		return f.give(f.Lookup(arg(0)))
	case "is_null":
		return bit(f.take(arg(0)) == nil)
	case "nonnull":
		must(f.Lookup(arg(0)))
		return arg(0)
	case "equal":
		a := f.take(arg(0))
		z := f.take(arg(1))
		return bit(a == z)
	case "global_read":
		return f.give(f.owner.globals[b.Field])
	case "global_write":
		f.owner.globals[b.Field] = f.check(f.take(arg(0)), m.Globals[b.Field], at)
	case "new":
		x := f.allocate(b.Type, at)
		for i, field := range m.Types[b.Type].Fields {
			if field.T.IsRef() {
				x.Links[i] = f.check(f.take(arg(i)), field.T, at)
			} else {
				x.Values[i] = arg(i)
			}
		}
		return f.give(x)
	case "get":
		x := base()
		if m.Types[b.Type].Fields[b.Field].T.IsRef() {
			return f.give(x.Links[b.Field])
		}
		return x.Values[b.Field]
	case "set":
		x := base()
		field := m.Types[b.Type].Fields[b.Field]
		if !field.Mutable {
			panic("immutable field")
		}
		if field.T.IsRef() {
			x.Links[b.Field] = f.check(f.take(arg(1)), field.T, at)
		} else {
			x.Values[b.Field] = arg(1)
		}
	case "array":
		size := arg(1)
		if size > 1<<20 {
			panic(fmt.Sprintf("array test limit at source offset %d", at))
		}
		x := f.allocate(b.Type, at)
		x.Elements = make([]uint32, size)
		if init := arg(0); init != 0 {
			for i := range x.Elements {
				x.Elements[i] = init
			}
		}
		return f.give(x)
	case "len":
		x := must(f.take(arg(0)))
		if m.Types[x.Type].Kind != front.Array {
			panic("array type required")
		}
		return uint32(len(x.Elements))
	case "read", "write":
		x := base()
		i := arg(1)
		if uint64(i) >= uint64(len(x.Elements)) {
			panic(fmt.Sprintf("array index %d out of bounds at source offset %d", i, at))
		}
		if b.Operation == "read" {
			return x.Elements[i]
		}
		if !m.Types[b.Type].Fields[0].Mutable {
			panic("immutable array")
		}
		x.Elements[i] = arg(2)
	default:
		panic("unbound operation " + b.Operation)
	}
	return 0
}
