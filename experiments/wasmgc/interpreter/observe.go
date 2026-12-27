package main

import (
	"fmt"
	"reflect"
	"runtime"
	"weak"

	"github.com/tetratelabs/wazero/api"
)

// A white-box measurement for d50c79c09032 only. The public API exposes no
// object observer. Read exported Go fields without decoding tagged addresses.
// Track the backing storage of the two non-empty []any slices, not the headers.
type observed struct {
	fields, elements weak.Pointer[any]
}

//go:noinline
func rootTable(m api.Module) map[uint64]any {
	return reflect.ValueOf(m).Elem().FieldByName("GCRoots").Interface().(map[uint64]any)
}

//go:noinline
func observe(m api.Module) observed {
	roots := rootTable(m)
	if len(roots) != 1 {
		panic(fmt.Sprintf("expected only the top-level struct in GCRoots after used(), got %d roots", len(roots)))
	}
	for _, root := range roots {
		fields := reflect.ValueOf(root).Elem().FieldByName("Fields").Interface().([]any)
		elements := reflect.ValueOf(fields[0]).Elem().FieldByName("Elements").Interface().([]any)
		if len(elements) != 32 {
			panic("unexpected P14 array length")
		}
		return observed{weak.Make(&fields[0]), weak.Make(&elements[0])}
	}
	panic("missing root")
}

//go:noinline
func (o observed) check(live bool) bool {
	return (o.fields.Value() != nil) == live && (o.elements.Value() != nil) == live
}

func checkLifetime(left, right observed, active api.Module) {
	// Called only after Close and dropping the host's last left-instance reference.
	// A timeout means this empirical check did not establish release.
	for i := 0; i < 10; i++ {
		runtime.GC()
		if !right.check(true) {
			panic("lost live peer storage")
		}
		if left.check(false) {
			runtime.KeepAlive(active)
			return
		}
	}
	panic("did not observe both retired backing stores clear within 10 GC cycles")
}
