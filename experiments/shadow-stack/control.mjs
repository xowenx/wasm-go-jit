import fs from 'node:fs'
import assert from 'node:assert/strict'
const src = fs.readFileSync(new URL('./nodes.wasm',import.meta.url))
const mod = new WebAssembly.Module(src)
const phases = []
const {probe, hash} = new WebAssembly.Instance(mod,{env:{phase: i => phases.push(i)}}).exports
assert.throws(()=>probe(5,1), WebAssembly.RuntimeError)
const answer = probe(50000000,0)
assert.equal(answer,42)
assert.equal(hash.value,1588070907)
assert.deepEqual(phases,[1,2,3,4,5,6])
console.log('Node',process.version,'original WasmGC, trap and recovery OK, sum',answer,'hash',hash.value)
