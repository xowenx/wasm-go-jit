# wasm-go-jit

[中文说明](README.zh-CN.md) · [Compiler design](docs/design.md) · [Same-input comparison](experiments/compare/results/summary.txt) · [Go loader research plan (中文)](experiments/loader/README.md)

Can a running Go program compile WebAssembly into functions that Go can schedule and garbage-collect like ordinary Go code?

This repository explores that question with small, reproducible experiments. The main prototype reads selected WasmGC function bodies, constructs typed Go compiler IR, and invokes the Go compiler inside the running host. It reuses Go's inliner, escape analysis, SSA optimizations, write barriers and stack maps. The standard Go linker and the system linker still run as separate processes. The host opens the resulting shared object with `plugin.Open`.

**Research prototype for trusted fixtures only.** The frontends recognize a few fixed layouts. Native plugins have the host's privileges. The experiments do not provide a general Wasm validator, sandbox or production runtime.

## Start here

```sh
make check       # Verify the checked-in observations offline with Python 3
make test        # Also run Go tests, compile checks and go vet
make compiler    # Compile WasmGC inside a live Go host and test version switching
make compare     # Measure the same 67-byte Wasm module on both paths
make reproduce   # Run all five experiments serially
```

The offline check requires Python 3.9+ and make. For a full replay use **Go 1.27.5 with source, Linux/amd64, GCC, CGO, Python 3, GNU sed and timeout**. Use Node.js 24+ for the optional V8 controls. The compiler adapter uses internal APIs tied to this exact toolchain. The first build compiles the Go compiler and can take a few minutes. Go modules may be downloaded. All compiler modifications use temporary overlays or temporary dependency copies. The scripts leave GOROOT unchanged.

## What the experiments show

| Question | Reproduce | Evidence |
| --- | --- | --- |
| Can Go distinguish a short-lived Wasm object from one saved to a global? | [Compiler](experiments/compiler/) | 0 vs 1 heap allocation per call, also with inlining disabled. [Run](experiments/compiler/artifacts/noinline-run.log) |
| Can a second version become active while an old call is suspended? | [Live host](experiments/compiler/host/main.go) | The old call returned 42 and the new call returned 43. [Trace](experiments/compiler/artifacts/inproc.log) |
| Does an earlier compilation change the next object file? | [Repeated compilation](experiments/compiler/sweep/main.go) | All 256 archives matched separate compiler processes byte for byte. [Sweep](experiments/compiler/artifacts/sweep.log) |
| What does the Go backend add to a typed pointer store? | [Direct SSA](experiments/ssa/) | Compare the [optimized store](experiments/ssa/artifacts/Probe_01__opt.dump) with the [write barrier pass](experiments/ssa/artifacts/Probe_02__writebarrier.dump). |
| Can Go collect a cyclic graph reached through indexed roots? | [Shadow stack](experiments/shadow-stack/) | Strong roots were cleared and both weak references became invalid. [Trace](experiments/shadow-stack/results/go.txt) |
| How does Go account for long native Wasm calls? | [Scheduler boundary](experiments/syscall/) | Six configurations compare timer delays, GC and short-call cost. [Results](experiments/syscall/results/summary.txt) |
| What costs dominate a tiny, non-GC module? | [Comparison](experiments/compare/) | Initial latency and repeated calls use the same module. [Measurements](experiments/compare/results/raw.log) |

## A measurement that changed the design

Across [12 fresh processes](experiments/compare/results/summary.txt), time to the first result was **0.478 ms** for wazero v1.12.0 and **229.184 ms** for the Go plugin path, by median. The external link alone took about **206 ms**. A repeated one-step call went the other way, at 29.20 ns through wazero's `CallWithStack` and 3.08 ns through a typed Go function. At one million arithmetic steps per call the ranges overlapped.

Those calls cross different host interfaces. The Go prototype accepts a fixed instruction pattern, while wazero provides general validation and runtime services. The measurements apply to this fixture and machine. They motivate investigating loading costs and testing larger workloads before proposing a backend change upstream.

See [the design notes](docs/design.md) for the role of LLVM, the trade-offs for wazero and the limits of the evidence. Each experiment has its own dependencies and detailed Chinese notes. Saved reports are under `artifacts/` or `results/`. Replay logs are ignored by Git.
