// Independent execution of both encodings; no part of the Go host calls Node.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { basename } from 'node:path'

const files = process.argv.slice(2)
assert.equal(files.length, 2)
for (const file of files) {
  const phases = []
  const mod = new WebAssembly.Module(readFileSync(file))
  const { probe, hash } = new WebAssembly.Instance(mod, {
    env: { phase: n => phases.push(n) },
  }).exports
  let want = 123
  function run() {
    phases.length = 0
    assert.equal(probe(4096, 0), 42)
    assert.deepEqual(phases, [1, 2, 3, 4, 5, 6])
    for (let i = 0; i < 3 * 4096; i++) want = (Math.imul(want, 1664525) + 1013904223) | 0
    assert.equal(hash.value, want)
  }
  run()
  phases.length = 0
  for (let i = 0; i < 512; i++) {
    assert.throws(() => probe(5, 1), { name: 'RuntimeError', message: /unreachable/ })
  }
  assert.deepEqual(phases, [])
  assert.equal(hash.value, want)
  run()
  console.log('PASS V8', process.version, basename(file), 'traps=512 recovery=42 hash=' + hash.value)
}
