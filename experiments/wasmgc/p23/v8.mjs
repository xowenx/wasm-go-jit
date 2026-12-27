// One fresh Node process per input. No oracle values are supplied to the guest.
import fs from 'node:fs';
import { createHash } from 'node:crypto';
import assert from 'node:assert/strict';

const [file, cases] = process.argv.slice(2);
const bytes = fs.readFileSync(file);
const row = {
  node: process.version, v8: process.versions.v8, bytes: bytes.length,
  sha256: createHash('sha256').update(bytes).digest('hex'),
};
try {
  row.stage = 'compile';
  const module = new WebAssembly.Module(bytes);
  row.imports = WebAssembly.Module.imports(module);
  row.exports = WebAssembly.Module.exports(module);
  row.stage = 'instantiate';
  const guest = new WebAssembly.Instance(module, {math: {sin: Math.sin, cos: Math.cos}}).exports;
  row.stage = 'call';
  if (cases) {
    row.results = [];
    for (const text of JSON.parse(fs.readFileSync(cases, 'utf8'))) {
      guest.reset();
      for (const c of text) guest.push(c.codePointAt(0));
      row.results.push(guest.evaluate(1));
    }
  } else {
    assert.equal(guest.run(), undefined);
  }
  row.stage = 'complete';
} catch (e) {
  row.error = String(e);
  process.exitCode = 1;
}
console.log(JSON.stringify(row));
