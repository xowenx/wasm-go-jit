import fs from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';

// The upstream board lives in instance globals. Keep both attempts visible.
for (const target of ['wasm-gc', 'wasm']) {
  const bytes = fs.readFileSync(process.argv[2]+'/'+target+'/soli.wasm');
  const mod = new WebAssembly.Module(bytes);
  const events = [];
  for (let instance=0; instance<2; instance++) {
    const guest = new WebAssembly.Instance(mod).exports;
    for (let call=0; call<(instance===0?2:1); call++) {
      try {
        assert.equal(guest.run(), undefined);
        events.push({instance, call, result:'complete'});
      } catch (e) {
        events.push({instance, call, result:String(e)});
      }
    }
  }
  console.log(JSON.stringify({target, sha256:createHash('sha256').update(bytes).digest('hex'), events}));
}
