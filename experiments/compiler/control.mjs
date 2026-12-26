// Independent WasmGC reference engine. No Go code participates in this check.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
console.log("node", process.version, "v8", process.versions.v8)
for (const [label, increment, keep] of [["A",25,false],["B",25,true],["C",26,true]]) {
  const bytes = readFileSync(new URL("./fixtures/" + label + ".wasm", import.meta.url))
  assert(WebAssembly.validate(bytes))
  const wasm = new WebAssembly.Module(bytes)
  let pauses = 0
  const start = () => new WebAssembly.Instance(wasm, {env:{pause(){pauses++}}}).exports
  const left = start()
  assert.throws(left.read, WebAssembly.RuntimeError)
  const answer = left.eval(17)
  assert.equal(answer, 17+increment)
  if (keep) assert.equal(left.read(), 17)
  else assert.throws(left.read, WebAssembly.RuntimeError)
  const right = start()
  assert.throws(right.read, WebAssembly.RuntimeError)
  assert.equal(right.eval(-40), -40+increment)
  if (keep) {
    assert.equal(right.read(), -40)
    assert.equal(left.read(), 17)
  }
  assert.equal(left.eval(2147483647), (2147483647+increment)|0)
  assert.equal(pauses, 3)
  console.log("V8 PASS label=%s bytes=%d answer=%d retained=%s trap=true wrap=true isolated=true",label,bytes.length,answer,keep)
}
