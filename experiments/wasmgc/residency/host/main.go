// Standalone, bounded diagnostic host. The parent observes procfs between
// snapshots. This binary is never used for performance measurements.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"runtime"
	"slices"
	"strings"
	"sync"
	"time"

	"example.org/wasmgc/residency/observe"
)

type plan struct {
	Mode, Scenario, Input, SHA string
	N, Workers                 int
	Budget                     int64
	Control                    string
	ExtraAdds                  uint32
}

func (p plan) fixture() bool { return strings.HasPrefix(p.Mode, "L-") }

type gauges struct {
	LastTailGuest, LastTailHost, EmptySorted              int64
	BufferPeak, BufferActive, BufferAlloc, BufferFallback int64
	Held, Returned, Unmapped, Reused, Decommit            int64
}

type row struct {
	TargetHeld                                         *int64 `json:",omitempty"`
	PID, Step, Offset, ControlChecks                   int
	Stage                                              string
	Guest, Host                                        observe.Readout
	Code                                               gauges
	Quick                                              any `json:",omitempty"`
	Heap, HeapInuse, TotalAlloc, HeapSys, HeapReleased uint64
	NumGC                                              uint32
	Check                                              *sample `json:",omitempty"`
}

var checks int
var output = json.NewEncoder(os.Stdout)

func snapshot(stage string, step, off int, g *guest, target ...engine) {
	r := row{PID: os.Getpid(), Stage: stage, Step: step, Offset: off, ControlChecks: checks}
	if len(target) > 0 && observe.Target != nil {
		value := observe.Target(target[0])
		r.TargetHeld = &value
	}
	if g != nil {
		r.Check = &g.sample
	}
	if observe.Quick != nil {
		r.Quick = observe.Quick()
	}
	r.Guest, r.Host = observe.Guest.Read(), observe.Host.Read()
	r.Code = gauges{
		LastTailGuest: observe.LastTailGuest.Load(), LastTailHost: observe.LastTailHost.Load(), EmptySorted: observe.EmptySorted.Load(),
		BufferPeak: observe.BufferPeak.Load(), BufferActive: observe.BufferActive.Load(),
		BufferAlloc: observe.BufferAlloc.Load(), BufferFallback: observe.BufferFallback.Load(),
		Held: observe.Held.Load(), Returned: observe.Returned.Load(), Unmapped: observe.Unmapped.Load(),
		Reused: observe.Reused.Load(), Decommit: observe.Decommit.Load(),
	}
	var stats runtime.MemStats
	runtime.ReadMemStats(&stats)
	r.Heap, r.HeapInuse, r.TotalAlloc, r.HeapSys, r.HeapReleased, r.NumGC = stats.HeapAlloc, stats.HeapInuse, stats.TotalAlloc, stats.HeapSys, stats.HeapReleased, stats.NumGC
	check(output.Encode(&r))
	var ack [1]byte
	_, err := io.ReadFull(os.Stdin, ack[:])
	check(err)
	must(ack[0] == '\n', "invalid supervisor reply")
}

func check(err error) {
	if err != nil {
		panic(err)
	}
}
func mustClose(ctx context.Context, m instance) {
	check(m.Close(ctx))
	must(m.IsClosed(), "close left module open")
}
func collect() {
	for range 4 {
		runtime.GC()
		time.Sleep(4 * time.Millisecond)
	}
}

type group struct {
	r      engine
	hostCM []binaryModule
	host   []instance
	cm     []binaryModule
	guests []*guest
}

func (g *group) register(ctx context.Context) {
	for i, b := range hostBuilders(g.r) {
		cm, err := b.Compile(ctx)
		check(err)
		h, err := start(ctx, g.r, cm, []string{"env", "heap"}[i])
		check(err)
		g.hostCM = append(g.hostCM, cm)
		g.host = append(g.host, h)
	}
}

func (g *group) closeInstances(ctx context.Context) {
	for _, x := range g.guests {
		mustClose(ctx, x.m)
	}
	for _, m := range g.host {
		mustClose(ctx, m)
	}
}
func (g *group) closeCompiled(ctx context.Context) {
	for _, set := range [][]binaryModule{g.cm, g.hostCM} {
		for _, cm := range set {
			check(cm.Close(ctx))
		}
	}
}
func (g *group) retire(ctx context.Context) {
	g.closeInstances(ctx)
	g.closeCompiled(ctx)
	check(g.r.Close(ctx))
}

func (g *group) compile(ctx context.Context, b []byte) binaryModule {
	cm, err := g.r.CompileModule(ctx, b)
	check(err)
	g.cm = append(g.cm, cm)
	return cm
}
func (g *group) attach(ctx context.Context, p plan, cm binaryModule, name string, b []byte, delta uint32) *guest {
	location = fmt.Sprintf("stage=instantiate instance=%s sha=%s call=0", name, digest(b))
	m, err := start(ctx, g.r, cm, name)
	check(err)
	x := &guest{m: m, sample: sample{Name: name, SHA: digest(b), Delta: delta}, hash: 123}
	g.guests = append(g.guests, x)
	location = fmt.Sprintf("instance=%s sha=%s call=1", name, x.SHA)
	x.check(ctx, p.fixture())
	if p.ExtraAdds > 0 {
		x.Bulk = evaluate(ctx, m, "bulk", 12345, 122333)
		must(x.Bulk == 12345+p.ExtraAdds*122333, "extended arithmetic mismatch")
	}
	return x
}

type batch struct {
	sets   []*group
	caches []cache
}

func (s *batch) prepare(ctx context.Context, p plan) {
	n := 1
	if strings.HasPrefix(p.Scenario, "shared-") || strings.HasPrefix(p.Scenario, "private-") {
		n = p.N
	}
	if p.Scenario == "cached-reverse" || p.Scenario == "cached-cycle" || p.Scenario == "cached" || p.Scenario == "cached-distinct" || p.Scenario == "concurrent" ||
		p.Scenario == "coalesced" || strings.HasPrefix(p.Scenario, "shared-") {
		s.caches = append(s.caches, createCache())
	}
	for range n {
		var c cache
		if strings.HasPrefix(p.Scenario, "private-") {
			s.caches = append(s.caches, createCache())
		}
		if len(s.caches) > 0 {
			c = s.caches[len(s.caches)-1]
		}
		s.sets = append(s.sets, &group{r: open(ctx, p.Mode, c, p.Budget)})
	}
}

func (s *batch) at(i int) *group { return s.sets[i%len(s.sets)] }

// Concurrent requests share no result storage except the deliberately
// coalesced group. Instantiation is serial after the compile barrier.
func (s *batch) cold(ctx context.Context, p plan, b []byte) []binaryModule {
	results := make([]binaryModule, p.N)
	errs := make([]error, p.N)
	begin := make(chan struct{})
	var ready, done sync.WaitGroup
	ready.Add(p.N)
	done.Add(p.N)
	once := sync.OnceValues(func() (binaryModule, error) { return s.at(0).r.CompileModule(ctx, b) })
	for i := range p.N {
		go func() {
			defer done.Done()
			ready.Done()
			<-begin
			if p.Scenario == "coalesced" {
				results[i], errs[i] = once()
			} else {
				results[i], errs[i] = s.at(i).r.CompileModule(ctx, b)
			}
		}()
	}
	ready.Wait()
	close(begin)
	done.Wait()
	for i, err := range errs {
		if err != nil {
			panic(fmt.Errorf("compile request %d: %w", i, err))
		}
		if p.Scenario != "coalesced" || i == 0 {
			g := s.at(i)
			g.cm = append(g.cm, results[i])
		}
	}
	return results
}

var location string

func (s *batch) load(ctx context.Context, p plan, b []byte, off int) {
	s.prepare(ctx, p)
	snapshot("runtime", 0, off, nil)
	if p.fixture() {
		for _, g := range s.sets {
			g.register(ctx)
		}
	}
	snapshot("host", 0, off, nil)
	var batchCM []binaryModule
	switch p.Scenario {
	case "concurrent", "shared-concurrent", "private-concurrent", "coalesced", "default-concurrent":
		batchCM = s.cold(ctx, p, b)
		snapshot("concurrent-compiled", p.N, off, nil)
	}
	var common binaryModule
	for i := range p.N {
		g := s.at(i)
		name := fmt.Sprintf("guest-%d", i)
		delta := uint32(0)
		switch p.Scenario {
		case "distinct", "cached-distinct", "cached-reverse", "rotate", "budget", "tables":
			delta = uint32(i)
		}
		source := variant(b, off, delta)
		location = fmt.Sprintf("stage=compile instance=%s sha=%s delta=%d immediate_offset=%d call=0", name, digest(source), delta, off)
		if p.Scenario == "hosts" && i > 0 {
			mustClose(ctx, g.guests[0].m)
			g.guests = nil
			for _, h := range g.host {
				mustClose(ctx, h)
			}
			for _, cm := range g.hostCM {
				check(cm.Close(ctx))
			}
			g.host, g.hostCM = nil, nil
			g.register(ctx)
		}
		var cm binaryModule
		switch {
		case batchCM != nil:
			cm = batchCM[i]
		case p.Scenario == "reuse" || p.Scenario == "hosts":
			if common == nil {
				common = g.compile(ctx, source)
			}
			cm = common
		default:
			cm = g.compile(ctx, source)
		}
		if i == 0 && batchCM == nil {
			snapshot("first-compiled", 1, off, nil, g.r)
		}
		if p.Scenario == "tables" {
			snapshot("load", i+1, off, &guest{sample: sample{Name: name, SHA: digest(source), Delta: delta}}, g.r)
			continue
		}
		x := g.attach(ctx, p, cm, name, source, delta)
		snapshot("load", i+1, off, x, g.r)
		if p.Scenario == "cycle" || p.Scenario == "cached-cycle" {
			mustClose(ctx, x.m)
			check(cm.Close(ctx))
			g.guests, g.cm = nil, nil
			collect()
			snapshot("cycle-closed", i+1, off, nil)
		}
		// Age the cold set without changing the engine's clock/policy.
		if p.Scenario == "budget" && i%5 == 4 {
			time.Sleep(160 * time.Millisecond)
		}
	}
	if p.Scenario == "rotate" {
		for i := range 8 {
			time.Sleep(160 * time.Millisecond)
			g := s.at(0)
			x := g.guests[i%len(g.guests)]
			location = fmt.Sprintf("rotate instance=%s sha=%s call=%d", x.Name, x.SHA, x.Call+1)
			x.check(ctx, false)
			snapshot("rotate", i+1, off, x, g.r)
		}
	}
	if p.Scenario != "cycle" && p.Scenario != "cached-cycle" && p.Scenario != "tables" {
		x := s.sets[0].guests[0]
		location = fmt.Sprintf("recheck instance=%s sha=%s call=%d", x.Name, x.SHA, x.Call+1)
		x.check(ctx, p.fixture())
		snapshot("recheck-first", p.N, off, x)
	}
}

func execute(p plan) {
	must(p.N > 0 && p.N <= 128 && p.Workers >= 1 && p.Workers <= 4, "outside count or worker bound")
	b, err := os.ReadFile(p.Input)
	check(err)
	must(digest(b) == p.SHA, "unverified input")
	off, err := operandOffset(b)
	check(err)
	ctx := context.Background()
	snapshot("initial", 0, off, nil)
	// Keep this instance callable in a separate runtime throughout every
	// treatment, including cache deletion and the last GC observation.
	control := &group{r: open(ctx, p.Mode, nil, 0)}
	if p.fixture() {
		control.register(ctx)
	}
	base, controlPlan := b, p
	if p.Control != "" {
		base, err = os.ReadFile(p.Control)
		check(err)
		controlPlan.ExtraAdds = 0
	}
	live := control.attach(ctx, controlPlan, control.compile(ctx, base), "live", base, 0)
	checks++
	collect()
	snapshot("baseline", 0, off, live)
	s := new(batch)
	s.load(withWorkers(ctx, p.Workers), p, b, off)
	location = "cleanup"
	mark := func(stage string) {
		location = fmt.Sprintf("stage=%s instance=live sha=%s call=%d", stage, live.SHA, live.Call+1)
		live.check(ctx, p.fixture())
		checks++
		// Match the control baseline: finish its call *before* collection.
		// Calling it afterwards would allocate a fresh scratch buffer.
		if strings.HasSuffix(stage, "-gc") {
			collect()
		}
		if len(s.sets) > 0 {
			snapshot(stage, p.N, off, live, s.sets[0].r)
		} else {
			snapshot(stage, p.N, off, live)
		}
	}
	mark("loaded")
	for _, g := range s.sets {
		g.closeInstances(ctx)
	}
	mark("instances-closed")
	for _, g := range s.sets {
		if p.Scenario == "cached-reverse" {
			slices.Reverse(g.cm)
			slices.Reverse(g.hostCM)
			for _, cm := range g.hostCM {
				check(cm.Close(ctx))
			}
			for _, cm := range g.cm {
				check(cm.Close(ctx))
			}
		} else {
			g.closeCompiled(ctx)
		}
	}
	mark("compiled-closed")
	for _, g := range s.sets {
		check(g.r.Close(ctx))
	}
	mark("runtimes-closed")
	mark("held-gc")
	runtime.KeepAlive(s.sets)
	s.sets = nil
	mark("dropped-gc")
	for _, c := range s.caches {
		check(c.Close(ctx))
	}
	mark("cache-closed")
	runtime.KeepAlive(s.caches)
	s.caches = nil
	mark("released-gc")
	mark("control-checked")
	control.retire(ctx)
	runtime.KeepAlive(control)
}

func main() {
	defer func() {
		if x := recover(); x != nil {
			fmt.Fprintln(os.Stderr, location)
			panic(x)
		}
	}()
	var p plan
	check(json.Unmarshal([]byte(os.Args[1]), &p))
	execute(p)
	collect()
	snapshot("control-released", p.N, 0, nil)
}
