import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { hrtime } from "node:process";

const [name, action] = process.argv.slice(2);
const { cases, worksum } = JSON.parse(readFileSync("cases.json"));
const bytes = readFileSync(name + ".wasm");
const digest = createHash("sha256").update(bytes).digest("hex");
console.log("V8", process.version, process.versions.v8, name, action, bytes.length, digest);

const ns = hrtime.bigint;
const start = ns();
const mod = new WebAssembly.Module(bytes);
const compiled = ns();
const m = new WebAssembly.Instance(mod).exports;
const ready = ns();
assert.equal(m.used(0), 0);
const first = ns();
const second = new WebAssembly.Instance(mod).exports;

if (action === "check") {
  const instances = [m, second];
  for (const [i, t] of cases.entries()) {
    assert.equal(instances[t.instance][t.name](...t.args), t.want, "case " + i);
    if (i === 12 || i % 256 === 255) global.gc();
  }
  if (name === "trap") {
    const values = [second.used(1), second.used(31)];
    assert.deepEqual([second.trap_access(1), second.trap_access(31)], values);
    for (const n of [32, -1]) {
      assert.throws(() => second.trap_access(n), e => {
        console.log("trap", n, e.message);
        return e instanceof WebAssembly.RuntimeError && /out of bounds/i.test(e.message);
      });
    }
    assert.deepEqual([second.trap_access(1), second.trap_access(31)], values);
    assert.deepEqual([second.used(1), second.used(31)], values);
  }
  console.log("PASS cases=" + cases.length + " independent_instances=true");
} else {
  assert.equal(action, "bench");
  for (let i = 0; i < 256; i++) assert.equal(second.used(0), 0);
  for (let i = 0; i < 256; i++) assert.equal(second.reserve(0, 1, 1000), i + 1);
  for (let i = 0; i < 256; i++) second.work(64, i);

  const { reserve, used, work } = m;
  let sum = 0, total = 0;
  const t = ns();
  for (let i = 0; i < 8192; i++) {
    const a = i & 31;
    sum += reserve(a, 1, 1000) + used(a);
  }
  const state = ns() - t;
  assert.equal(sum, 32 * 256 * 257);
  const u = ns();
  for (let i = 0; i < 32; i++) total += work(4096, i + 57);
  const math = ns() - u;
  assert.equal(total, worksum);
  console.log("TIME", ...[compiled - start, ready - compiled, first - ready, first - start, state, math].map(Number));
  console.log("PASS");
}
