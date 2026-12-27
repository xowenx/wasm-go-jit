package front

import (
	"bytes"
	"encoding/json"
	"slices"
	"testing"
)

func TestLowerMaps(t *testing.T) {
	for _, file := range []string{original, nodes, "../fixtures/handoff.wasm", "../fixtures/numeric.wasm", "../fixtures/dense.wasm"} {
		t.Run(file, func(t *testing.T) {
			input := read(t, file)
			before, e := Decode(input)
			if e != nil {
				t.Fatal(e)
			}
			p, e := Lower(input)
			if e != nil {
				t.Fatal(e)
			}
			after, e := decode(p.Wasm, true)
			if e != nil {
				t.Fatal(e)
			}
			if len(after.Types) == 0 || len(before.Exports) != len(after.Exports) || len(after.Bodies) != len(before.Bodies) {
				t.Fatal("shape")
			}
			if before.Start != nil && (after.Start == nil || *after.Start != p.Functions[*before.Start]) {
				t.Fatal("start")
			}
			for i, x := range before.Exports {
				y := after.Exports[i]
				if x.Name != y.Name || x.Kind != y.Kind || x.Kind == 0 && p.Functions[x.Index] != y.Index || x.Kind != 0 && x.Index != y.Index {
					t.Fatal(x, y)
				}
			}
			k := 0
			for i, f := range before.Bodies {
				b := after.Bodies[i]
				bytesAt := b.Ops[0].Offset
				if p.Types[f.Type] != b.Type || p.Functions[f.Index] != b.Index {
					t.Fatal(f.Index, b.Index)
				}
				for _, op := range f.Ops {
					span := p.Positions[k]
					k++
					if span.Function != f.Index || span.StartPC != bytesAt || span.Source != op.Offset || span.End != op.End || span.EndPC <= span.StartPC {
						t.Fatal(span, op)
					}
					bytesAt = span.EndPC
					data := p.Wasm[span.StartPC:span.EndPC]
					if op.Code == 0x10 {
						var want buffer
						want.imm(0x10, p.Functions[op.A])
						if !bytes.Equal(data, want) {
							t.Fatal(data, want)
						}
					}
					if op.Code >= 0x28 && op.Code < 0xc5 && !bytes.Equal(data, input[op.Offset:op.End]) {
						t.Fatal("numeric change", op)
					}
				}
				if bytesAt != b.Ops[len(b.Ops)-1].End {
					t.Fatal("end")
				}
			}
			if len(p.Positions) != k {
				t.Fatal(k)
			}
			desc, e := json.Marshal(p)
			if e != nil {
				t.Fatal(e)
			}
			q, e := Open(input, p.Wasm, desc)
			if e != nil || q.Manifest.Hash() != p.ManifestSHA {
				t.Fatal(e)
			}
			if _, e := Open([]byte{}, p.Wasm, desc); e == nil {
				t.Fatal("source")
			}
			if _, e := Open(input, append(slices.Clone(p.Wasm), 1), desc); e == nil {
				t.Fatal("wire")
			}
			if _, e := Open(input, p.Wasm, bytes.ReplaceAll(desc, []byte(ABI), []byte("test-old"))); e == nil {
				t.Fatal("version")
			}
		})
	}
}
func TestCache(t *testing.T) {
	p, e := Lower(read(t, nodes))
	if e != nil {
		t.Fatal(e)
	}
	c := make(Cache)
	v := p.Manifest
	bs, hit, e := c.Bind(p, v)
	if hit || e != nil {
		t.Fatal(hit, e)
	}
	bs[0].Name = "mutated copy"
	saved, hit, e := c.Bind(p, v)
	if !hit || e != nil || !slices.Equal(saved, v.Imports) {
		t.Fatal(hit, e)
	}
	for _, change := range []func(*Manifest){
		func(x *Manifest) { x.Version = "2" },
		func(x *Manifest) { x.Imports[0].In = 99 },
		func(x *Manifest) { x.Imports[0].Operation = "copy" },
	} {
		x := v
		x.Imports = slices.Clone(v.Imports)
		change(&x)
		_, hit, e := c.Bind(p, x)
		if e == nil || hit || len(c) != 1 || x.CacheKey(p.OutputSHA) == v.CacheKey(p.OutputSHA) {
			t.Fatal(hit, e)
		}
	}
	// A separately generated and valid product can share a manifest. Never
	// look up its bindings by the ABI alone.
	b := read(t, nodes)
	q, e := Lower(bytes.Join([][]byte{b[:9], {20, 3, 78, 1}, b[11:]}, nil))
	if e != nil {
		t.Fatal(e)
	}
	_, hit, e = c.Bind(q, q.Manifest)
	if hit || e != nil || len(c) != 2 || p.OutputSHA == q.OutputSHA || q.ManifestSHA != p.ManifestSHA {
		t.Fatal(hit, e)
	}
}
func TestVariants(t *testing.T) {
	src := read(t, original)
	for _, v := range []string{"length", "constant", "renumber"} {
		raw, n, e := Variant(src, v)
		if e != nil || n == 0 || bytes.Equal(raw, src) {
			t.Fatal(v, n, e)
		}
		if _, e := Lower(raw); e != nil {
			t.Fatal(e)
		}
	}
}
