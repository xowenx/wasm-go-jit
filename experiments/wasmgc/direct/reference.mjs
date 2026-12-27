// Independent V8 checks for the additional fixtures, without Go-side budgets.
import assert from "node:assert/strict"
import {readFileSync} from "node:fs"
import {createHash} from "node:crypto"

const [dense, objects, cold, small, startfail] = process.argv.slice(2)
function compile(path) {
  const data = readFileSync(path)
  console.log(createHash("sha256").update(data).digest("hex"), path)
  return new WebAssembly.Module(data)
}
function open(mod) {
  return new WebAssembly.Instance(mod).exports
}
console.log(process.version, process.versions.v8)
const rings = compile(dense)
const m = open(rings), other = open(rings)
assert.equal(m.churn(1, 31), 63)
assert.equal(other.churn(1, 901), 1803)
let want = 0
for (let i = 0; i < 500000; ++i) want = (want + 23 + i + 24 + i) | 0
assert.equal(m.churn(500000, 23), want)
assert.equal(m.allocs(), 1000002)
assert.equal(m.peek(), 1000045)
m.release()
assert.equal(m.peek(), -1)
assert.throws(m.nullread, {name: "RuntimeError", message: /null/})
assert.equal(m.churn(2, -9), -32)
assert.equal(m.allocs(), 1000006)
assert.equal(m.peek(), -15)
assert.equal(other.peek(), 1803)
console.log("PASS dense", want)
const list = open(compile(objects))
for (const keep of [0, 1]) {
  list.fill(100000, keep)
  assert.equal(list.check(), 0)
  assert.equal(list.size.value, 100000 * keep)
}
list.release()
assert.equal(list.check(), 0)
assert.equal(list.size.value, 0)
console.log("PASS objects")
const f = open(compile(cold))
for (let i = 0; i < 24; ++i) assert.equal(f["f" + i](23 + i), 17 * (23 + i) + i)
console.log("PASS cold")
assert.equal(open(compile(small)).one(), 42)
console.log("PASS small")
const failed = compile(startfail)
for (let i = 0; i < 2; ++i) assert.throws(() => open(failed), {name:"RuntimeError", message:/unreachable/})
console.log("PASS startfail")
