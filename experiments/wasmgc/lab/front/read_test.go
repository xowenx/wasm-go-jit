package front

import (
	"bytes"
	"os"
	"slices"
	"testing"
)

const original = "../../.." + "/loader/next/artifacts/p14/original.wasm"
const nodes = "../../../shadow-stack/nodes.wasm"

func read(t *testing.T, name string) []byte {
	t.Helper()
	p, e := os.ReadFile(name)
	if e != nil {
		t.Fatal(e)
	}
	return p
}
func TestTypes(t *testing.T) {
	m, e := Decode(read(t, original))
	if e != nil {
		t.Fatal(e)
	}
	if len(m.Types) != 7 || m.Types[0].Kind != Array || m.Types[1].Fields[0].T != Ref(0, false) ||
		len(m.Funcs) != 4 || *m.Start != 3 || !slices.Equal(m.Funcs, []int{2, 4, 5, 6}) {
		t.Fatal(m.Types, m.Funcs)
	}
	var back int
	for _, o := range m.Bodies[0].Ops {
		if o.Code == 12 {
			back++
			if o.Offset != 152 || o.A != 1 || !slices.Equal(o.Branch, []Val{I32}) ||
				o.Target == nil || *o.Target != 121 || !slices.Equal(o.Before, []Val{I32}) {
				t.Fatal(o)
			}
		}
	}
	if back != 1 {
		t.Fatal(back)
	}
}
func TestEncodings(t *testing.T) {
	a := read(t, nodes)
	b := bytes.Join([][]byte{a[:9], {20, 3, 78, 1}, a[11:]}, nil)
	for j, data := range [][]byte{a, b} {
		m, e := Decode(data)
		if e != nil {
			t.Fatal(e)
		}
		if m.Types[0].Explicit != (j == 1) || m.Types[0].Fields[1].T != Ref(0, true) ||
			m.Bodies[0].Ops[0].Offset != 83+2*j {
			t.Fatal(m.Types)
		}
	}
}
func TestTruncation(t *testing.T) {
	for _, name := range []string{original, nodes, "../fixtures/dense.wasm", "../fixtures/numeric.wasm"} {
		b := read(t, name)
		m, e := Decode(b)
		if e != nil {
			t.Fatal(e)
		}
		for _, s := range m.Sections {
			for cut := s.Offset + 1; cut < s.End; cut++ {
				if _, e := Decode(b[:cut]); e == nil {
					t.Fatalf("%s offset %d", name, cut)
				}
			}
		}
	}
}
