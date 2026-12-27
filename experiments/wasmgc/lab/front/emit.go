package front

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"slices"
)

const ABI = "wasmgc-lab/1"

// All private parameters and results are i32, including the final source
// location parameter. Environment imports retain their original signatures.
type Binding struct {
	Module, Name, Operation string
	Type, Field             int
	In, Out                 int
}
type Layout struct {
	Kind   byte
	Fields []Field
}
type Manifest struct {
	Canonical []int
	Version   string
	Imports   []Binding
	Types     []Layout
	Globals   []Val
}
type Span struct{ Source, End, StartPC, EndPC, Function int }
type Product struct {
	Wasm                             []byte `json:"-"`
	InputSHA, OutputSHA, ManifestSHA string
	Manifest                         Manifest
	Types, Functions                 []int
	Positions                        []Span
}

func SHA(b []byte) string { v := sha256.Sum256(b); return hex.EncodeToString(v[:]) }
func (m Manifest) Hash() string {
	p, e := json.Marshal(m)
	if e != nil {
		panic(e)
	}
	return SHA(p)
}
func (m Manifest) CacheKey(outputHash string) string {
	return SHA([]byte(m.Version + "\x00" + m.Hash() + "\x00" + outputHash))
}
func (p *Product) Check(m Manifest) error {
	if m.Version != ABI {
		return fmt.Errorf("helper ABI %q", m.Version)
	}
	if SHA(p.Wasm) != p.OutputSHA {
		return fmt.Errorf("output digest")
	}
	if m.Hash() != p.ManifestSHA {
		return fmt.Errorf("binding identity")
	}
	return nil
}

type buffer []byte

func (p *buffer) b(b ...byte) { *p = append(*p, b...) }
func (p *buffer) u(v int) {
	if v < 0 {
		panic("negative index")
	}
	for v > 127 {
		p.b(byte(v) | 128)
		v >>= 7
	}
	p.b(byte(v))
}
func (p *buffer) s(v int64) {
	for v < -64 || v > 63 {
		p.b(byte(v) | 128)
		v >>= 7
	}
	p.b(byte(v) & 127)
}
func (p *buffer) blob(b []byte)               { p.u(len(b)); p.b(b...) }
func (p *buffer) section(kind byte, b []byte) { p.b(kind); p.blob(b) }
func (p *buffer) val(t Val) {
	switch t {
	case I32:
		p.b(0x7f)
	case I64:
		p.b(0x7e)
	default:
		if !t.IsRef() {
			panic("not a value")
		}
		p.b(0x7f)
	}
}
func (p *buffer) signature(in, out []Val) {
	p.b(Func)
	for _, vs := range [][]Val{in, out} {
		p.u(len(vs))
		for _, t := range vs {
			p.val(t)
		}
	}
}
func (p *buffer) imm(op byte, n int) { p.b(op); p.u(n) }
func (p *buffer) constant(v int)     { p.b(0x41); p.s(int64(v)) }

type encoder struct {
	*Product
	m       *Module
	helpers map[Binding]int
	planned bool
}

func (e *encoder) helper(out *buffer, op string, ty, field, in, res, at int) {
	name := op
	if ty >= 0 {
		name += fmt.Sprintf("_%d", ty)
	}
	if field >= 0 {
		name += fmt.Sprintf("_%d", field)
	}
	key := Binding{Private, name, op, ty, field, in + 1, res}
	k, ok := e.helpers[key]
	if !ok {
		if e.planned {
			panic("inconsistent helper plan")
		}
		k = len(e.Manifest.Imports)
		e.helpers[key] = k
		e.Manifest.Imports = append(e.Manifest.Imports, key)
	}
	out.constant(at)
	out.imm(0x10, k)
}
func (e *encoder) body(b *Body) (buffer, []Span) {
	var w buffer
	var spans []Span
	fn := e.m.Types[b.Type]
	locals := b.Locals[len(fn.Params):]
	w.u(len(locals))
	for _, t := range locals {
		w.u(1)
		w.val(t)
	}
	release := func(at int) {
		for j, ty := range b.Locals {
			if ty.IsRef() {
				w.imm(0x20, j)
				e.helper(&w, "drop", -1, -1, 1, 0, at)
			}
		}
	}
	for i, op := range b.Ops {
		start := len(w)
		at, k := op.Offset, int(op.A)
		plain := func() { w.b(e.m.Raw[at:op.End]...) }
		helper := func(name string, ty, field, in, out int) { e.helper(&w, name, ty, field, in, out, at) }
		switch op.Code {
		case 0x02, 0x03, 0x04:
			if k < 0 {
				plain()
			} else {
				w.b(byte(op.Code))
				w.s(int64(e.Types[k]))
			}
		case 0x3f, 0x40:
			// One supported memory. Emit the MVP reserved zero byte even
			// for legal, non-minimal LEB spellings of memory index zero.
			w.imm(byte(op.Code), 0)
		case 0x10:
			w.imm(0x10, e.Functions[k])
		case 0x0f:
			release(at)
			plain()
		case 0x0b:
			if i == len(b.Ops)-1 {
				release(at)
			}
			plain()
		case 0x1a:
			if len(op.Before) > 0 && op.Before[len(op.Before)-1].IsRef() {
				helper("drop", -1, -1, 1, 0)
			} else {
				plain()
			}
		case 0x20, 0x21, 0x22:
			if !b.Locals[k].IsRef() {
				plain()
				break
			}
			if op.Code != 0x20 {
				// Stack owns the new handle until the old local is released.
				w.imm(0x20, k)
				helper("drop", -1, -1, 1, 0)
			}
			plain()
			if op.Code != 0x21 {
				helper("copy", -1, -1, 1, 1)
			}
		case 0x23, 0x24:
			if !e.m.Globals[k].T.IsRef() {
				plain()
				break
			}
			if op.Code == 0x23 {
				helper("global_read", -1, k, 0, 1)
			} else {
				helper("global_write", -1, k, 1, 0)
			}
		case 0xd0:
			w.constant(0)
		case 0xd1:
			helper("is_null", -1, -1, 1, 1)
		case 0xd3:
			helper("equal", -1, -1, 2, 1)
		case 0xd4:
			helper("nonnull", -1, -1, 1, 1)
		case 0xfb00:
			helper("new", k, -1, len(e.m.Types[k].Fields), 1)
		case 0xfb02:
			helper("get", k, int(op.B), 1, 1)
		case 0xfb05:
			helper("set", k, int(op.B), 2, 0)
		case 0xfb06:
			helper("array", k, -1, 2, 1)
		case 0xfb0b:
			helper("read", k, -1, 2, 1)
		case 0xfb0e:
			helper("write", k, -1, 3, 0)
		case 0xfb0f:
			helper("len", -1, -1, 1, 1)
		default:
			plain()
		}
		if e.planned {
			spans = append(spans, Span{at, op.End, start, len(w), b.Index})
		}
	}
	return w, spans
}

func Lower(raw []byte) (*Product, error) {
	return LowerStages(raw, nil)
}

// LowerStages gives a caller one timing boundary following input validation.
func LowerStages(raw []byte, decoded func()) (*Product, error) {
	m, err := Decode(raw)
	if err != nil {
		return nil, err
	}
	if decoded != nil {
		decoded()
	}
	p := &Product{InputSHA: SHA(raw), Manifest: Manifest{Version: ABI, Canonical: m.Canonical}, Functions: make([]int, len(m.Funcs))}
	e := &encoder{Product: p, m: m, helpers: map[Binding]int{}}
	var types buffer
	count := 0
	for _, t := range m.Types {
		p.Manifest.Types = append(p.Manifest.Types, Layout{t.Kind, t.Fields})
		idx := -1
		if t.Kind == Func {
			idx = count
			count++
			types.signature(t.Params, t.Results)
		}
		p.Types = append(p.Types, idx)
	}
	for _, g := range m.Globals {
		p.Manifest.Globals = append(p.Manifest.Globals, g.T)
	}
	for _, im := range m.Imports {
		p.Manifest.Imports = append(p.Manifest.Imports, Binding{im.Module, im.Name, "phase", -1, -1, 1, 0})
	}
	for i := range m.Bodies {
		e.body(&m.Bodies[i])
	} // collect only used imports
	e.planned = true
	for i := range p.Functions {
		p.Functions[i] = i
		if i >= len(m.Imports) {
			p.Functions[i] += len(e.helpers)
		}
	}
	var imports buffer
	shapes := map[[2]int]int{}
	imports.u(len(p.Manifest.Imports))
	for i, im := range p.Manifest.Imports {
		imports.blob([]byte(im.Module))
		imports.blob([]byte(im.Name))
		imports.b(0)
		if i < len(m.Imports) {
			imports.u(p.Types[m.Imports[i].Type])
			continue
		}
		key := [2]int{im.In, im.Out}
		j, ok := shapes[key]
		if !ok {
			j = count
			shapes[key] = j
			count++
			types.b(Func)
			for _, n := range key {
				types.u(n)
				for range n {
					types.val(I32)
				}
			}
		}
		imports.u(j)
	}
	var file, prefix buffer
	file.b(raw[:8]...)
	prefix.u(count)
	prefix.b(types...)
	file.section(1, prefix)
	if len(p.Manifest.Imports) > 0 {
		file.section(2, imports)
	}
	var funcs buffer
	funcs.u(len(m.Bodies))
	for _, b := range m.Bodies {
		funcs.u(p.Types[b.Type])
	}
	file.section(3, funcs)
	if mem := m.Memory; mem != nil {
		var sec buffer
		sec.u(1)
		if mem.Max == nil {
			sec.b(0)
		} else {
			sec.b(1)
		}
		sec.u(int(mem.Min))
		if mem.Max != nil {
			sec.u(int(*mem.Max))
		}
		file.section(5, sec)
	}
	if len(m.Globals) > 0 {
		var sec buffer
		sec.u(len(m.Globals))
		for _, g := range m.Globals {
			sec.val(g.T)
			if g.Mutable {
				sec.b(1)
			} else {
				sec.b(0)
			}
			if g.T.IsRef() {
				sec.constant(0)
				sec.b(0x0b)
			} else {
				sec.b(raw[g.Init.Offset:g.Init.End]...)
			}
		}
		file.section(6, sec)
	}
	if len(m.Exports) > 0 {
		var sec buffer
		sec.u(len(m.Exports))
		for _, exp := range m.Exports {
			idx := exp.Index
			if exp.Kind == 0 {
				idx = p.Functions[idx]
			}
			sec.blob([]byte(exp.Name))
			sec.imm(exp.Kind, idx)
		}
		file.section(7, sec)
	}
	if m.Start != nil {
		var sec buffer
		sec.u(p.Functions[*m.Start])
		file.section(8, sec)
	}
	var code buffer
	code.u(len(m.Bodies))
	for i := range m.Bodies {
		body, spans := e.body(&m.Bodies[i])
		code.u(len(body))
		for _, span := range spans {
			span.StartPC += len(code)
			span.EndPC += len(code)
			p.Positions = append(p.Positions, span)
		}
		code.b(body...)
	}
	file.b(10)
	file.u(len(code))
	for i := range p.Positions {
		p.Positions[i].StartPC += len(file)
		p.Positions[i].EndPC += len(file)
	}
	file.b(code...)
	p.Wasm = file
	p.OutputSHA = SHA(file)
	p.ManifestSHA = p.Manifest.Hash()
	if err := p.Verify(); err != nil {
		return nil, err
	}
	return p, nil
}

func (p *Product) Verify() error {
	if err := p.Check(p.Manifest); err != nil {
		return err
	}
	m, err := decode(p.Wasm, true)
	if err != nil {
		return fmt.Errorf("revalidate: %w", err)
	}
	for _, t := range m.Types {
		if t.Kind != Func || hasRefs(t.Params) || hasRefs(t.Results) {
			return fmt.Errorf("non-core type")
		}
	}
	if len(m.Imports) != len(p.Manifest.Imports) {
		return fmt.Errorf("binding count")
	}
	for i, im := range m.Imports {
		k := p.Manifest.Imports[i]
		t := m.Types[im.Type]
		ints := func(v []Val) bool { return !slices.ContainsFunc(v, func(x Val) bool { return x != I32 }) }
		if im.Module != k.Module || im.Name != k.Name || len(t.Params) != k.In || len(t.Results) != k.Out || !ints(t.Params) || !ints(t.Results) {
			return fmt.Errorf("import %d: %+v", i, k)
		}
	}
	for _, b := range m.Bodies {
		for _, op := range b.Ops {
			if op.Code >= 0xd0 {
				return fmt.Errorf("residual opcode %#x at %d", op.Code, op.Offset)
			}
		}
	}
	return nil
}
