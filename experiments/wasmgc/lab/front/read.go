// Package front handles a deliberately bounded, typed subset of WasmGC.
// The decoder consumes the binary directly, including signed heap types.
// Source offsets are absolute, zero based. End is exclusive.
package front

import (
	"bytes"
	"fmt"
	"strings"
	"unicode/utf8"
)

type Issue struct {
	Category string
	Offset   int
	Detail   string
}

func (e *Issue) Error() string { return fmt.Sprintf("%s at 0x%x: %s", e.Category, e.Offset, e.Detail) }
func reject(cat string, at int, format string, a ...any) {
	panic(&Issue{cat, at, fmt.Sprintf(format, a...)})
}
func malformed(at int, format string, a ...any)   { reject("malformed", at, format, a...) }
func invalid(at int, format string, a ...any)     { reject("invalid", at, format, a...) }
func unsupported(at int, format string, a ...any) { reject("unsupported", at, format, a...) }

const (
	I32     Val  = -1
	I64     Val  = -2
	None    Val  = -15 // bottom of the internal reference hierarchy
	Void    Val  = -64
	unknown Val  = -100 // only for unreachable stack polymorphism
	Struct  byte = 0x5f
	Array   byte = 0x5e
	Func    byte = 0x60
	Private      = "__gc_lab"
)

type Val int64

func Ref(idx int, nullable bool) Val {
	t := Val(idx) << 1
	if nullable {
		t++
	}
	return t
}
func (t Val) IsRef() bool    { return t >= 0 || t == None }
func (t Val) Nullable() bool { return t == None || t >= 0 && t&1 != 0 }
func (t Val) Index() int     { return int(t >> 1) }
func (t Val) String() string {
	switch t {
	case I32:
		return "i32"
	case I64:
		return "i64"
	case None:
		return "ref null none"
	case unknown:
		return "bottom"
	case Void:
		return "void"
	}
	if t.Nullable() {
		return fmt.Sprintf("ref null %d", t.Index())
	}
	return fmt.Sprintf("ref %d", t.Index())
}
func (t Val) MarshalText() ([]byte, error) { return []byte(t.String()), nil }
func (m *Module) assignable(got, want Val) bool {
	return got == unknown || want == unknown || got == want || got == None && want.Nullable() ||
		got >= 0 && want >= 0 && m.Canonical[got.Index()] == m.Canonical[want.Index()] && (!got.Nullable() || want.Nullable())
}
func hasRefs(s []Val) bool {
	for _, v := range s {
		if v.IsRef() {
			return true
		}
	}
	return false
}

type Field struct {
	T       Val
	Mutable bool
}
type Type struct {
	Offset          int
	Kind            byte
	Explicit        bool
	Fields          []Field `json:",omitempty"`
	Params, Results []Val
}
type Import struct {
	Offset       int
	Module, Name string
	Type         int
}
type Export struct {
	Offset int
	Name   string
	Kind   byte
	Index  int
}
type Global struct {
	Offset int
	Field
	Init Op
}
type Limits struct {
	Min uint32
	Max *uint32
}
type Body struct {
	Offset, Index, Type int
	Locals              []Val
	Ops                 []Op
}
type Module struct {
	Canonical []int
	Types     []Type
	Imports   []Import
	Funcs     []int // function index -> type index, imports first
	Memory    *Limits
	Globals   []Global
	Exports   []Export
	Start     *int
	Bodies    []Body
	Sections  []Section
	Raw       []byte `json:"-"`
}
type Section struct {
	ID                   byte
	Offset, Payload, End int
}
type Op struct {
	Offset, End   int
	Code          uint16
	A, B          int64
	Before, After []Val
	Branch        []Val `json:",omitempty"`
	Target        *int  `json:",omitempty"`
}
type cursor struct {
	raw        []byte
	pos, limit int
}

func (r *cursor) take(n int) []byte {
	if n < 0 || n > r.limit-r.pos {
		malformed(r.pos, "truncated, need %d bytes, have %d", n, r.limit-r.pos)
	}
	r.pos += n
	return r.raw[r.pos-n : r.pos]
}
func (r *cursor) octet() byte { return r.take(1)[0] }
func (r *cursor) sub() cursor {
	n := r.u()
	start := r.pos
	r.take(n)
	return cursor{r.raw, start, r.pos}
}
func (r *cursor) eof() {
	if r.pos != r.limit {
		malformed(r.pos, "unconsumed section or function bytes")
	}
}
func (r *cursor) leb(bits int, signed bool) int64 {
	start := r.pos
	var x uint64
	for shift := 0; shift < bits; shift += 7 {
		b := r.octet()
		z := b & 127
		if remaining := bits - shift; remaining < 7 {
			if signed {
				mask := byte(127<<(remaining-1)) & 127
				if z&mask != 0 && z&mask != mask {
					malformed(start, "signed LEB exceeds %d bits", bits)
				}
			} else if z>>remaining != 0 {
				malformed(start, "unsigned LEB exceeds %d bits", bits)
			}
		}
		x |= uint64(z) << shift
		if b&128 == 0 {
			if signed && b&64 != 0 && shift+7 < 64 {
				x |= (^uint64(0)) << (shift + 7)
			}
			return int64(x)
		}
	}
	malformed(start, "overlong LEB%d", bits)
	return 0
}
func (r *cursor) u() int { return int(r.leb(32, false)) }
func (r *cursor) count() int {
	at := r.pos
	n := r.u()
	if n > r.limit-r.pos {
		malformed(at, "truncated vector of %d entries", n)
	}
	if n > 8192 {
		unsupported(at, "vector limit")
	}
	return n
}
func (r *cursor) name() string {
	p := r.pos
	s := r.take(r.u())
	if !utf8.Valid(s) {
		malformed(p, "invalid UTF-8 name")
	}
	return string(s)
}
func (r *cursor) val(max int) Val {
	at := r.pos
	switch b := r.octet(); b {
	case 0x7f:
		return I32
	case 0x7e:
		return I64
	case 0x63, 0x64:
		i := r.leb(33, true)
		if i < 0 {
			checkHeapCode(i, at+1)
			unsupported(at, "abstract reference type %d", i)
		}
		if int(i) >= max {
			invalid(at, "type %d not visible in this recursion group", i)
		}
		return Ref(int(i), b == 0x63)
	case 0x7d, 0x7c, 0x7b, 0x70, 0x6f, 0x6e, 0x6d, 0x6c, 0x6b, 0x6a, 0x69, 0x71, 0x72, 0x73, 0x74:
		unsupported(at, "storage/value type %#x", b)
	default:
		malformed(at, "unknown value type %#x", b)
	}
	return unknown
}
func (r *cursor) vals(max int) (vs []Val) {
	for range r.count() {
		vs = append(vs, r.val(max))
	}
	return
}
func (r *cursor) field(max int) Field {
	if r.pos < r.limit && (r.raw[r.pos] == 0x78 || r.raw[r.pos] == 0x77) {
		unsupported(r.pos, "packed field")
	}
	t := r.val(max)
	v := r.octet()
	if v > 1 {
		malformed(r.pos-1, "mutability %d", v)
	}
	return Field{t, v == 1}
}
func (r *cursor) types(m *Module) {
	for range r.count() {
		offset := r.pos
		t := Type{Offset: offset, Kind: r.octet()}
		if t.Kind == 0x4e {
			t.Explicit = true
			if r.u() != 1 {
				unsupported(t.Offset, "only single-member rec groups")
			}
			t.Kind = r.octet()
		}
		max := len(m.Types) + 1 // the current member can refer to itself in either encoding
		switch t.Kind {
		case Func:
			t.Params = r.vals(max)
			t.Results = r.vals(max)
			if len(t.Results) > 1 {
				unsupported(t.Offset, "multi-value guest results")
			}
		case Struct:
			n := r.count()
			if n > 2 {
				unsupported(t.Offset, "at most two fields")
			}
			for range n {
				f := r.field(max)
				if f.T == I64 {
					unsupported(t.Offset, "i64 object field")
				}
				t.Fields = append(t.Fields, f)
			}
		case Array:
			f := r.field(max)
			if f.T != I32 {
				unsupported(t.Offset, "only i32 arrays")
			}
			t.Fields = []Field{f}
		case 0x4f, 0x50:
			unsupported(t.Offset, "subtyping declarations")
		default:
			malformed(t.Offset, "type form %#x", t.Kind)
		}
		m.Types = append(m.Types, t)
		for _, v := range append(t.Params[:len(t.Params):len(t.Params)], t.Results...) {
			m.internal(v, t.Offset)
		}
		for _, f := range t.Fields {
			m.internal(f.T, t.Offset)
		}
	}
}
func (m *Module) internal(t Val, at int) {
	if t >= 0 && m.Types[t.Index()].Kind == Func {
		unsupported(at, "typed function reference")
	}
}
func (m *Module) typ(i int, kind byte, at int) Type {
	if i < 0 || i >= len(m.Types) || m.Types[i].Kind != kind {
		invalid(at, "expected type kind 0x%x at index %d", kind, i)
	}
	return m.Types[i]
}
func (m *Module) sig(i, at int) Type {
	if i < 0 || i >= len(m.Funcs) {
		invalid(at, "function index %d", i)
	}
	return m.typ(m.Funcs[i], Func, at)
}

func (r *cursor) imports(m *Module, product bool) {
	for range r.count() {
		offset := r.pos
		im := Import{Offset: offset, Module: r.name(), Name: r.name()}
		if r.octet() != 0 {
			unsupported(im.Offset, "non-function import")
		}
		im.Type = r.u()
		t := m.typ(im.Type, Func, im.Offset)
		if hasRefs(t.Params) || hasRefs(t.Results) {
			unsupported(im.Offset, "reference on external boundary")
		}
		if strings.HasPrefix(im.Module, Private) && !product {
			unsupported(im.Offset, "reserved import namespace %q", im.Module)
		}
		if im.Module == "env" && im.Name == "phase" {
			if len(t.Params) != 1 || t.Params[0] != I32 || len(t.Results) != 0 {
				unsupported(im.Offset, "unsupported phase signature")
			}
			if len(m.Imports) > 0 {
				unsupported(im.Offset, "duplicate phase")
			}
		} else if !product || im.Module != Private {
			unsupported(im.Offset, "unbound import %s.%s", im.Module, im.Name)
		}
		m.Imports = append(m.Imports, im)
		m.Funcs = append(m.Funcs, im.Type)
	}
}

func (r *cursor) exports(m *Module) {
	seen := map[string]bool{}
	for range r.count() {
		offset := r.pos
		e := Export{Offset: offset, Name: r.name(), Kind: r.octet(), Index: r.u()}
		if seen[e.Name] {
			invalid(e.Offset, "duplicate export %s", e.Name)
		}
		seen[e.Name] = true
		switch e.Kind {
		case 0:
			sig := m.sig(e.Index, e.Offset)
			if e.Index < len(m.Imports) {
				unsupported(e.Offset, "direct re-export of environment import")
			}
			if hasRefs(sig.Params) || hasRefs(sig.Results) {
				unsupported(e.Offset, "reference export")
			}
		case 2:
			if e.Index != 0 || m.Memory == nil {
				invalid(e.Offset, "memory export")
			}
		case 3:
			if e.Index >= len(m.Globals) {
				invalid(e.Offset, "global export")
			}
			if m.Globals[e.Index].T.IsRef() {
				unsupported(e.Offset, "reference global export")
			}
		case 1, 4:
			unsupported(e.Offset, "unsupported export kind")
		default:
			malformed(e.Offset, "export kind %d", e.Kind)
		}
		m.Exports = append(m.Exports, e)
	}
}
func (r *cursor) globals(m *Module) {
	for range r.count() {
		offset := r.pos
		typ := r.val(len(m.Types))
		mut := r.octet()
		if mut > 1 {
			malformed(r.pos-1, "global mutability %d", mut)
		}
		g := Global{Offset: offset, Field: Field{typ, mut == 1}}
		m.internal(g.T, g.Offset)
		initAt := r.pos
		g.Init = Op{Offset: initAt, Code: uint16(r.octet())}
		var ty Val
		switch g.Init.Code {
		case 0x41:
			ty = I32
			g.Init.A = r.leb(32, true)
		case 0x42:
			ty = I64
			g.Init.A = r.leb(64, true)
		case 0xd0:
			g.Init.A = r.leb(33, true)
			ty = m.null(g.Init.A, g.Init.Offset)
		default:
			unsupported(g.Init.Offset, "initializer opcode %#x", g.Init.Code)
		}
		if !m.assignable(ty, g.T) {
			invalid(g.Init.Offset, "global initializer %s, expected %s", ty, g.T)
		}
		if r.octet() != 0x0b {
			unsupported(r.pos-1, "extended constant expression")
		}
		g.Init.End = r.pos
		m.Globals = append(m.Globals, g)
	}
}
func (r *cursor) memory(m *Module) {
	n := r.count()
	if n == 0 {
		return
	}
	if n > 1 {
		unsupported(r.pos, "multiple memories")
	}
	flags := r.octet()
	if flags > 1 {
		unsupported(r.pos-1, "shared or 64-bit memory")
	}
	l := &Limits{Min: uint32(r.u())}
	if l.Min > 65536 {
		invalid(r.pos, "min memory pages")
	}
	if flags == 1 {
		v := uint32(r.u())
		if v < l.Min || v > 65536 {
			invalid(r.pos, "max memory pages")
		}
		l.Max = &v
	}
	m.Memory = l
}
func Decode(raw []byte) (*Module, error) { return decode(raw, false) }

func decode(raw []byte, product bool) (out *Module, err error) {
	defer func() {
		if x := recover(); x != nil {
			if issue, ok := x.(*Issue); ok {
				out, err = nil, issue
				return
			}
			panic(x)
		}
	}()
	if len(raw) > 1<<20 {
		unsupported(0, "module byte limit")
	}
	r := cursor{raw, 0, len(raw)}
	if !bytes.Equal(r.take(8), []byte{0, 97, 115, 109, 1, 0, 0, 0}) {
		malformed(0, "bad preamble")
	}
	m := &Module{Raw: raw}
	order := [...]int{0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 12, 13, 11, 6}
	previous := 0
	for r.pos < r.limit {
		offset := r.pos
		id := r.octet()
		if int(id) >= len(order) {
			malformed(offset, "section id %d", id)
		}
		if id != 0 {
			if order[id] <= previous {
				malformed(offset, "duplicate or out-of-order section %d", id)
			}
			previous = order[id]
		}
		sub := r.sub()
		m.Sections = append(m.Sections, Section{id, offset, sub.pos, sub.limit})
		switch id {
		case 0:
			sub.name()
			sub.pos = sub.limit
		case 1:
			sub.types(m)
			m.intern()
		case 2:
			sub.imports(m, product)
		case 3:
			for range sub.count() {
				pos := sub.pos
				i := sub.u()
				m.typ(i, Func, pos)
				m.Funcs = append(m.Funcs, i)
			}
		case 4, 9, 11, 13:
			if sub.u() != 0 {
				unsupported(offset, "nonempty section %d", id)
			}
		case 5:
			sub.memory(m)
		case 6:
			sub.globals(m)
		case 7:
			sub.exports(m)
		case 8:
			i := sub.u()
			t := m.sig(i, offset)
			if len(t.Params)+len(t.Results) > 0 {
				invalid(offset, "start must have signature () -> ()")
			}
			m.Start = &i
		case 10:
			n := sub.count()
			if n != len(m.Funcs)-len(m.Imports) {
				malformed(offset, "function/code counts disagree")
			}
			for j := range n {
				data := sub.sub()
				idx := j + len(m.Imports)
				b := Body{Offset: data.pos, Index: idx, Type: m.Funcs[idx]}
				b.Locals = append(b.Locals, m.Types[b.Type].Params...)
				for range data.count() {
					k := data.u()
					t := data.val(len(m.Types))
					m.internal(t, data.pos)
					if t.IsRef() && !t.Nullable() {
						unsupported(data.pos, "non-defaultable local")
					}
					if k > 4096-len(b.Locals) {
						unsupported(data.pos, "locals limit")
					}
					for range k {
						b.Locals = append(b.Locals, t)
					}
				}
				data.validate(m, &b)
				data.eof()
				m.Bodies = append(m.Bodies, b)
			}
		case 12:
			if sub.u() != 0 {
				unsupported(offset, "nonzero data count")
			}
		}
		sub.eof()
	}
	if len(m.Bodies) != len(m.Funcs)-len(m.Imports) {
		malformed(len(raw), "missing code section")
	}
	return m, nil
}

// Intern the supported singleton recursive groups. A self index denotes
// the group's binder, while earlier indices refer to already closed types.
// Preserve the original indices for decoding, diagnostics and code emission.
func (m *Module) intern() {
	type shape struct {
		Kind   byte
		Count  int
		Fields [2]Field
	}
	seen := make(map[shape]int)
	m.Canonical = make([]int, len(m.Types))
	for i, t := range m.Types {
		m.Canonical[i] = i
		if t.Kind == Func {
			continue
		}
		k := shape{Kind: t.Kind, Count: len(t.Fields)}
		for j, f := range t.Fields {
			if f.T >= 0 {
				id := len(m.Types)
				if f.T.Index() != i {
					id = m.Canonical[f.T.Index()]
				}
				f.T = Ref(id, f.T.Nullable())
			}
			k.Fields[j] = f
		}
		if old, ok := seen[k]; ok {
			m.Canonical[i] = old
		} else {
			seen[k] = i
		}
	}
}
