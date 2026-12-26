import fs from 'node:fs'
import assert from 'node:assert/strict'
const src = fs.readFileSync(new URL('./nodes.wasm',import.meta.url))
const mod = new WebAssembly.Module(src)
for (const [n,expected] of [[50000000,1588070907],[250000000,-1834864645]]) {
 const phases = []
 const {probe, hash} = new WebAssembly.Instance(mod,{env:{phase: i => phases.push(i)}}).exports
 assert.throws(()=>probe(0,0), WebAssembly.RuntimeError)
 assert.throws(()=>probe(5,1), WebAssembly.RuntimeError)
 const answer = probe(n,0)
 assert.equal(answer,42)
 assert.equal(hash.value,expected)
 assert.deepEqual(phases,[1,2,3,4,5,6])
 console.log('Node',process.version,'original WasmGC traps and result verified, iterations',n,'sum',answer,'hash',hash.value)
}
