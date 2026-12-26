import { readFileSync } from 'node:fs'
import assert from 'node:assert/strict'
const bytes = readFileSync(new URL('mix.wasm', import.meta.url))
const { instance } = await WebAssembly.instantiate(bytes)
const { mix } = instance.exports
const vectors = [[1, 1000000, -1065617733], [256, 50000, -454799237], [1000000, 16, 834495611]]
for (const [n, calls, want] of vectors) {
  let x = 123
  for (let i = 0; i < calls; ++i) x = mix(x, n)
  assert.equal(x, want)
  console.log('V8 PASS steps=%d calls=%d result=%d', n, calls, x)
}
