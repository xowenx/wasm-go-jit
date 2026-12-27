package front

import (
	"encoding/json"
	"fmt"
	"slices"
	"strconv"
	"strings"
)

func (t *Val) UnmarshalText(b []byte) error {
	s := string(b)
	switch s {
	case "i32":
		*t = I32
	case "i64":
		*t = I64
	case "ref null none":
		*t = None
	default:
		id, e := strconv.Atoi(s[strings.LastIndexByte(s, ' ')+1:])
		if e != nil || id < 0 {
			return fmt.Errorf("bad type %q", s)
		}
		*t = Ref(id, strings.HasPrefix(s, "ref null "))
		if t.String() != s {
			return fmt.Errorf("bad reference %q", s)
		}
	}
	return nil
}

// Open receives products of this experiment's own trusted front end. This
// consistency check is not an authorization mechanism for arbitrary binaries.
func Open(input, compiled, description []byte) (*Product, error) {
	var p Product
	if err := json.Unmarshal(description, &p); err != nil {
		return nil, err
	}
	if SHA(input) != p.InputSHA {
		return nil, fmt.Errorf("source digest")
	}
	p.Wasm = compiled
	if err := p.Verify(); err != nil {
		return nil, err
	}
	return &p, nil
}

// Cache entries are per runtime. A cache hit still requires the supplied
// imports to describe the same operations and the same ABI.
type Cache map[string][]Binding

func (c Cache) Bind(p *Product, request Manifest) (bindings []Binding, hit bool, err error) {
	key := request.CacheKey(p.OutputSHA)
	if e := p.Check(request); e != nil {
		return nil, false, e
	}
	if items, ok := c[key]; ok {
		if !slices.Equal(items, request.Imports) {
			return nil, false, fmt.Errorf("cache binding mismatch")
		}
		return slices.Clone(items), true, nil
	}
	c[key] = slices.Clone(request.Imports)
	return slices.Clone(request.Imports), false, nil
}
