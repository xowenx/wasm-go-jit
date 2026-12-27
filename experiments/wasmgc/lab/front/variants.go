package front

import (
	"fmt"
	"slices"
)

// Variants exercise semantic dependence on immediates and declared indices.
// Walk typed instructions and rebuild affected lengths, including nested
// function body sizes. No positions in the binary are assumed.
func Variant(source []byte, name string) ([]byte, int, error) {
	m, err := Decode(source)
	if err != nil {
		return nil, 0, err
	}
	var file buffer
	file.b(source[:8]...)
	changes := 0
	var mapTypes []int
	if name == "renumber" {
		// Rotate the function types. Leave the GC group untouched, because
		// moving a singleton backwards can change the set of legal references.
		var funcs []int
		for i, t := range m.Types {
			if t.Kind == Func {
				funcs = append(funcs, i)
			}
			mapTypes = append(mapTypes, i)
		}
		if len(funcs) < 2 || len(m.Imports) != 0 {
			return nil, 0, fmt.Errorf("need distinct function types and no imports")
		}
		for i, idx := range funcs {
			mapTypes[idx] = funcs[(i+1)%len(funcs)]
		}
	}
	for _, sec := range m.Sections {
		var part buffer
		switch {
		case name == "renumber" && sec.ID == 1:
			part.u(len(m.Types))
			blocks := make([][]byte, len(m.Types))
			for i, t := range m.Types {
				to := sec.End
				if i+1 < len(m.Types) {
					to = m.Types[i+1].Offset
				}
				blocks[mapTypes[i]] = source[t.Offset:to]
			}
			for _, data := range blocks {
				part.b(data...)
			}
		case name == "renumber" && sec.ID == 3:
			part.u(len(m.Funcs))
			for _, idx := range m.Funcs {
				part.u(mapTypes[idx])
				changes++
			}
		case sec.ID == 10:
			part.u(len(m.Bodies))
			for _, b := range m.Bodies {
				body := buffer(slices.Clone(source[b.Offset:b.Ops[0].Offset]))
				for i, op := range b.Ops {
					switch {
					case name == "constant" && op.Code == 0x41 && op.A == 1664525:
						body.constant(16807)
						changes++
					case name == "length" && op.Code == 0x41 && op.A == 32 && i+1 < len(b.Ops) && b.Ops[i+1].Code == 0xfb06:
						body.constant(17)
						changes++
					case name == "renumber" && op.Code >= 2 && op.Code <= 4 && op.A >= 0:
						body.b(byte(op.Code))
						body.s(int64(mapTypes[op.A]))
						changes++
					default:
						body.b(source[op.Offset:op.End]...)
					}
				}
				part.blob(body)
			}
		default:
			part.b(source[sec.Payload:sec.End]...)
		}
		file.section(sec.ID, part)
	}
	if changes == 0 {
		return nil, 0, fmt.Errorf("no matching typed operation for %s", name)
	}
	_, err = Decode(file)
	return file, changes, err
}
