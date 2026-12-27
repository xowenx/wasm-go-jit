# Reusing the Go compiler for WebAssembly

## The boundary that matters

A module can arrive after its host starts and still undergo static analysis. In this prototype the compilation unit is a module with fixed function bodies. We can analyze its local call graph and publish a new entry point when the module changes.

```text
Trusted Wasm fixture                       Fixed Go declarations
        |                                           |
        +-------- typed function bodies ------------+
                              |
                  cmd/compile/internal/ir
                              |
                  inlining and escape analysis
                              |
                  SSA, barriers, code, stack maps
                              |
                      Go object archive
                              |
                   cmd/link and system linker
                              |
                 plugin.Open / plugin.Lookup
                              |
                    published Go function
```

The diagram shows the original plugin path. The separate [loader experiment](../experiments/loader/REPORT.md) embeds `cmd/compile` during the host build. From the archive onward it resolves symbols, relocates code, protects the code pages, registers runtime metadata and publishes a typed entry in the same process. This path uses Go 1.27.5 internals and keeps registered modules alive. Its [capacity test](../experiments/loader/artifacts/p6/p6-main.log) limits the number and mapped bytes of these fixtures. It provides no bound on total process memory.

A source template declares the object layouts, signatures and host interface. The Wasm binary supplies the guest instructions. The [adapter](../experiments/compiler/frontend.go.txt) emits typed IR nodes, including allocation, field selection and pointer assignment. The [Go compiler pipeline](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/internal/gc/main.go#L218-L296) runs escape analysis before SSA generation. Directly emitting [SSA](../experiments/ssa/frontend.go.txt) is useful for examining barriers and register allocation, but that entry point misses the earlier escape pass.

The distinction is observable. The A and B fixtures both create a cell and pass it to another function. B additionally stores the reference into an instance field representing a Wasm global. In the no-inline control A passes an address on the stack. B takes a heap allocation path, and the generated store has a conditional write barrier. Ordinary Go pointers allow the collector to trace these objects. Unknown imports and dynamic table calls will need conservative escape decisions whenever a reference could outlive the current frame.

## What embedding uncovered

1. **A symbol needs an implementation.** Taking the address of an unlinked compiler symbol via `//go:linkname` produces the [expected link failure](../experiments/compiler/artifacts/linkname.log). The host loads a separately built compiler plugin containing the implementation.
2. **The inliner needs a fresh body.** Replacing only the already decoded function body left the original panic stub available to the [Unified IR reader](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/internal/noder/reader.go#L3702-L3820). Registering a synthetic body lets both the ordinary reader and the inliner reconstruct typed IR from the same bytes.
3. **A compiler invocation owns state.** In early tests the second invocation saw stale symbols. Even when the new function executed correctly, its archive could still contain types from the previous module. The [compiler wrapper](../experiments/compiler/compiler_plugin.go.txt) and [overlay](../experiments/compiler/overlay.py) reset the state observed in these fixtures. The sweep compares each archive with output from a fresh compiler process. Both paths share the frontend, so matching archives alone cannot establish Wasm semantics.
4. **Loading introduces another lifecycle.** Go's [plugin initialization](https://github.com/golang/go/blob/go1.27.5/src/runtime/plugin.go#L13-L80) checks package hashes and registers module metadata. The host caches code by module bytes within a single build configuration. A durable cache would also need toolchain, target, build options and ABI identities. The host publishes a new function atomically. Old calls retain their original code and instance. [Go plugins](https://pkg.go.dev/plugin) cannot be closed, so this demonstration does not provide bounded code-cache eviction.

The original compiler plugin serializes calls but still changes process-wide argument and flag state. Errors in compiler internals can exit the process. The isolated compiler mode keeps these failure modes outside the host. Repeated success here cannot establish reentrancy, thread safety or bounded memory growth.

## Where LLVM fits

[Gollvm](https://go.googlesource.com/gollvm/+/refs/heads/master/README.md) lowers the Go frontend's IR to LLVM IR. [TinyGo](https://github.com/tinygo-org/tinygo) also uses LLVM to compile Go. LLVM's [WebAssembly target](https://github.com/llvm/llvm-project/tree/main/llvm/lib/Target/WebAssembly) generates Wasm. This project consumes Wasm and targets the standard Go runtime.

An LLVM JIT could generate CPU instructions. Integration with the standard Go runtime would still require compatible calling conventions, stack growth, pointer liveness, barrier semantics, preemption metadata and registration. LLVM's JIT linking architecture may be worth studying when exploring incremental loading. We can investigate those questions without adding an LLVM dependency to these experiments.

## What a useful wazero experiment would need

[wazero](https://github.com/wazero/wazero/tree/v1.12.0) offers a Go implementation with a pure-Go deployment path. Its SSA and backend let it own the representation of Wasm traps, memory accesses, calls and machine code across platforms. This repository does not alter upstream wazero. The scheduler experiment patches a temporary copy, and two controls pin a specific PR revision.

An optional Go backend is a testable research direction. The [same-input benchmark](../experiments/compare/README.md) found a large first-use cost and very different costs for the two call interfaces. A single small integer loop cannot justify replacing wazevo. The following tests would make a future proposal more useful.

- Start from the same validated modules, with equivalent trap, bounds-check, cancellation and host-call behavior.
- Include realistic modules, indirect calls, linear memory loads, allocation-heavy workloads and repeated instantiation.
- Measure validation, compilation, linking, peak memory, code retention, call latency and steady-state throughput separately. Compare equivalent host interfaces.
- Preserve a portable path for applications that require CGO disabled or cannot deploy an extra compiler and linker.
- Test type identity, references returned to the host, stack growth, concurrent GC, traps and safe code retirement. Keep the Go-internal adapter isolated by toolchain version.

Until those checks exist, the observations here apply to the included fixtures. They do not establish a generally faster or safer backend.
