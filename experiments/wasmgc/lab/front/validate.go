package front

import "slices"

type label struct {
	code            uint16
	height, at      int
	in, out         []Val
	dead, otherwise bool
}

func checkHeapCode(v int64, at int) {
	if v < 0 && (v < -23 || v > -12) {
		malformed(at, "unknown heap type %d", v)
	}
}

func (m *Module) null(ty int64, at int) Val {
	if ty == int64(None) {
		return None
	}
	checkHeapCode(ty, at+1)
	if ty < 0 {
		unsupported(at, "abstract heap type %d", ty)
	}
	if int(ty) >= len(m.Types) {
		invalid(at, "ref.null type %d", ty)
	}
	t := Ref(int(ty), true)
	m.internal(t, at)
	return t
}

func (r *cursor) validate(m *Module, b *Body) {
	t := m.Types[b.Type]
	control := []label{{code: 0xff, out: t.Results, at: b.Offset}}
	var st []Val
	var pc int
	top := func() *label { return &control[len(control)-1] }
	pop := func(want Val) Val {
		if len(st) == top().height {
			if top().dead {
				return unknown
			}
			invalid(pc, "empty operand stack, expected %s", want)
		}
		i := len(st) - 1
		v := st[i]
		st = st[:i]
		if !m.assignable(v, want) {
			invalid(pc, "expected %s, got %s", want, v)
		}
		return v
	}
	reference := func() Val {
		v := pop(unknown)
		if !v.IsRef() && v != unknown {
			invalid(pc, "reference expected, got %s", v)
		}
		return v
	}
	consume := func(vs []Val) {
		for i := len(vs) - 1; i >= 0; i-- {
			pop(vs[i])
		}
	}
	dead := func() { st = st[:top().height]; top().dead = true }
	unary := func(x, y Val) { pop(x); st = append(st, y) }
	binary := func(x, y Val) { pop(x); unary(x, y) }
	budget := 0
	for len(control) > 0 {
		pc = r.pos
		if len(control) > 512 || len(st) > 1024 || len(b.Ops) >= 32768 {
			unsupported(pc, "instruction, nesting or stack limit")
		}
		budget += len(st)
		if budget > 65536 {
			unsupported(pc, "stack snapshot limit")
		}
		o := Op{Offset: pc, Code: uint16(r.octet()), Before: slices.Clone(st)}
		if o.Code == 0xfb {
			kind := r.u()
			if kind > 30 {
				malformed(pc, "unknown GC opcode %d", kind)
			}
			o.Code = 0xfb00 | uint16(kind)
		}
		index := func() int { o.A = int64(r.u()); return int(o.A) }
		switch op := o.Code; {
		case op == 0x00:
			dead()
		case op == 0x01:
		case op >= 2 && op <= 4:
			if op == 4 {
				pop(I32)
			}
			begin := r.pos
			o.A = r.leb(33, true)
			if o.A < 0 && r.pos-begin > 1 {
				malformed(begin, "negative blocktype must use a single value-type byte")
			}
			var in, out []Val
			switch Val(o.A) {
			case Void:
			case -8, -9:
				malformed(begin, "packed block result type")
			case I32, I64:
				out = []Val{Val(o.A)}
			default:
				if o.A < 0 {
					unsupported(pc, "non-integer block signature")
				}
				sig := m.typ(int(o.A), Func, pc)
				in, out = sig.Params, sig.Results
				if hasRefs(in) || hasRefs(out) {
					unsupported(pc, "reference-valued block")
				}
			}
			consume(in)
			control = append(control, label{code: op, height: len(st), in: in, out: out, at: pc})
			st = append(st, in...)
			if op == 3 {
				o.Branch = in
			} else {
				o.Branch = out
			}
		case op == 5 || op == 11:
			c := top()
			consume(c.out)
			if len(st) != c.height {
				invalid(pc, "extra operands at end of block at %d", c.at)
			}
			if op == 5 {
				if c.code != 4 || c.otherwise {
					malformed(pc, "unexpected else")
				}
				c.dead = false
				c.otherwise = true
				st = append(st, c.in...)
			} else {
				if c.code == 4 && !c.otherwise && !slices.Equal(c.in, c.out) {
					invalid(pc, "implicit else signature")
				}
				st = append(st, c.out...)
				control = control[:len(control)-1]
			}
		case op == 12 || op == 13:
			k := index()
			if k >= len(control) {
				invalid(pc, "branch depth %d", k)
			}
			target := control[len(control)-1-k]
			o.Target = &target.at
			o.Branch = target.out
			if target.code == 3 {
				o.Branch = target.in
			}
			if op == 13 {
				pop(I32)
			}
			consume(o.Branch)
			if len(st) > target.height && hasRefs(st[target.height:]) {
				unsupported(pc, "branch discarding live references")
			}
			if target.code == 0xff && hasRefs(b.Locals) {
				unsupported(pc, "branch to function exit with reference locals")
			}
			if op == 13 {
				st = append(st, o.Branch...)
			} else {
				dead()
			}
		case op == 0x0f:
			consume(t.Results)
			if hasRefs(st) {
				unsupported(pc, "return discarding reference operands")
			}
			o.Branch = t.Results
			dead()
		case op == 0x10:
			fn := m.sig(index(), pc)
			consume(fn.Params)
			st = append(st, fn.Results...)
		case op == 0x1a:
			pop(unknown)
		case op == 0x1b:
			pop(I32)
			ty := pop(unknown)
			x := pop(ty)
			if ty == unknown {
				ty = x
			}
			if ty.IsRef() {
				invalid(pc, "untyped select of reference")
			}
			st = append(st, ty)
		case op >= 0x20 && op <= 0x22:
			i := index()
			if i >= len(b.Locals) {
				invalid(pc, "local %d", i)
			}
			v := b.Locals[i]
			if op != 0x20 {
				pop(v)
			}
			if op != 0x21 {
				st = append(st, v)
			}
		case op == 0x23 || op == 0x24:
			i := index()
			if i >= len(m.Globals) {
				invalid(pc, "global %d", i)
			}
			g := m.Globals[i]
			if op == 0x23 {
				st = append(st, g.T)
			} else {
				if !g.Mutable {
					invalid(pc, "immutable global")
				}
				pop(g.T)
			}
		case op >= 0x28 && op <= 0x3e:
			if m.Memory == nil {
				invalid(pc, "missing memory")
			}
			align := index()
			if align&64 != 0 {
				unsupported(pc, "explicit memory index encoding")
			}
			o.B = int64(r.u())
			var value Val
			max := 0
			switch op {
			case 0x28, 0x36:
				value, max = I32, 2
			case 0x29, 0x37:
				value, max = I64, 3
			case 0x2c, 0x2d, 0x3a:
				value = I32
			case 0x2e, 0x2f, 0x3b:
				value, max = I32, 1
			case 0x30, 0x31, 0x3c:
				value = I64
			case 0x32, 0x33, 0x3d:
				value, max = I64, 1
			case 0x34, 0x35, 0x3e:
				value, max = I64, 2
			default:
				unsupported(pc, "floating-point memory operation")
			}
			if align > max {
				invalid(pc, "overaligned memory access")
			}
			if op >= 0x36 {
				pop(value)
				pop(I32)
			} else {
				unary(I32, value)
			}
		case op == 0x3f || op == 0x40:
			if index() != 0 || m.Memory == nil {
				invalid(pc, "memory index")
			}
			if op == 0x40 {
				pop(I32)
			}
			st = append(st, I32)
		case op == 0x41:
			o.A = r.leb(32, true)
			st = append(st, I32)
		case op == 0x42:
			o.A = r.leb(64, true)
			st = append(st, I64)
		case op == 0x45 || op >= 0x67 && op <= 0x69 || op == 0xc0 || op == 0xc1:
			unary(I32, I32)
		case op >= 0x46 && op <= 0x4f || op >= 0x6a && op <= 0x78:
			binary(I32, I32)
		case op == 0x50 || op == 0xa7:
			unary(I64, I32)
		case op >= 0x51 && op <= 0x5a:
			binary(I64, I32)
		case op >= 0x79 && op <= 0x7b || op >= 0xc2 && op <= 0xc4:
			unary(I64, I64)
		case op >= 0x7c && op <= 0x8a:
			binary(I64, I64)
		case op == 0xac || op == 0xad:
			unary(I32, I64)
		case op == 0xd0:
			o.A = r.leb(33, true)
			st = append(st, m.null(o.A, pc))
		case op == 0xd1:
			reference()
			st = append(st, I32)
		case op == 0xd3:
			reference()
			reference()
			st = append(st, I32)
		case op == 0xd4:
			v := reference()
			if v >= 0 {
				v = Ref(v.Index(), false)
			} else if v == None {
				unsupported(pc, "non-null bottom type")
			}
			st = append(st, v)
		case op == 0xfb00:
			i := index()
			fields := m.typ(i, Struct, pc).Fields
			for j := len(fields) - 1; j >= 0; j-- {
				pop(fields[j].T)
			}
			st = append(st, Ref(i, false))
		case op == 0xfb02 || op == 0xfb05:
			i := index()
			fields := m.typ(i, Struct, pc).Fields
			o.B = int64(r.u())
			if int(o.B) >= len(fields) {
				invalid(pc, "field %d", o.B)
			}
			f := fields[o.B]
			if op == 0xfb05 {
				if !f.Mutable {
					invalid(pc, "immutable field")
				}
				pop(f.T)
				pop(Ref(i, true))
			} else {
				unary(Ref(i, true), f.T)
			}
		case op == 0xfb06 || op == 0xfb0b || op == 0xfb0e:
			i := index()
			f := m.typ(i, Array, pc).Fields[0]
			switch op {
			case 0xfb06:
				pop(I32)
				pop(f.T)
				st = append(st, Ref(i, false))
			case 0xfb0b:
				pop(I32)
				unary(Ref(i, true), f.T)
			case 0xfb0e:
				if !f.Mutable {
					invalid(pc, "immutable array")
				}
				pop(f.T)
				pop(I32)
				pop(Ref(i, true))
			}
		case op == 0xfb0f:
			v := reference()
			if v >= 0 && m.Types[v.Index()].Kind != Array {
				invalid(pc, "array.len on %s", v)
			}
			st = append(st, I32)
		case op == 0xff || op >= 0xd7 && op < 0xfb:
			malformed(pc, "unknown opcode %#x", op)
		default:
			unsupported(pc, "opcode %#x", op)
		}
		o.End = r.pos
		o.After = slices.Clone(st)
		b.Ops = append(b.Ops, o)
	}
}
