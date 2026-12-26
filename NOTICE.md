# Third-party material

- The generated SSA report includes Go tool output. The [Go license](experiments/ssa/artifacts/Go-LICENSE.txt) accompanies it. Compiler overlays read Go sources from the local installation at build time.
- The comparison and scheduler tests pin [wazero](https://github.com/wazero/wazero) v1.12.0. The shadow-stack test and a scheduler control use a [PR snapshot](https://github.com/mpoindexter/wazero/commit/bd5e8c576760fb0ab61b51c240de981901cbfb78) via a Go module replacement. The repository does not vendor these modules.
- The tests use local Wasm fixtures with accompanying WAT, MoonBit or lowering sources. The numeric comparison and Cell fixtures were assembled with Binaryen wasm-opt 125 distributed with the MoonBit toolchain.
- References to Go, WebAssembly, LLVM and wazero identify the projects under discussion. These experiments are independent of their maintainers.
