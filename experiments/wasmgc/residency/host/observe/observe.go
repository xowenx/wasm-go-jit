// Package observe only collects monotonic event counts and scalar gauges. No
// module, function, instance, or cache is stored here.
package observe

import "sync/atomic"

type Counts struct {
	Compile, Store, Link, Linked, Units, ILBytes atomic.Int64
	Workers, Active, Peak                        atomic.Int64
}

var (
	Host, Guest                                Counts
	Held, Returned, Unmapped, Reused, Decommit atomic.Int64
	Quick                                      func() any
)

func For(host bool) *Counts {
	if host {
		return &Host
	}
	return &Guest
}

func Max(v *atomic.Int64, n int64) {
	for old := v.Load(); n > old; old = v.Load() {
		if v.CompareAndSwap(old, n) {
			return
		}
	}
}

// Unit is called immediately before CompileWithOptions in the TU worker.
func (c *Counts) Unit(n int) func() {
	c.Units.Add(1)
	c.ILBytes.Add(int64(n))
	Max(&c.Peak, c.Active.Add(1))
	return func() { c.Active.Add(-1) }
}

type Readout struct {
	Compile, Store, Link, Linked, Units, ILBytes int64
	Workers, Peak                                int64
}

func (c *Counts) Read() Readout {
	return Readout{c.Compile.Load(), c.Store.Load(), c.Link.Load(),
		c.Linked.Load(), c.Units.Load(), c.ILBytes.Load(), c.Workers.Load(), c.Peak.Load()}
}

var BufferPeak, BufferActive, BufferAlloc, BufferFallback atomic.Int64

// Target is a non-capturing diagnostic reader in the quickjs build.
var Target func(any) int64

// Scalar counts at the most recent zero logical length in Wazevo.
var LastTailGuest, LastTailHost, EmptySorted atomic.Int64
