import {readFileSync} from 'node:fs';
const module = new WebAssembly.Module(readFileSync('witness.wasm'));
const {exports: instance} = new WebAssembly.Instance(module);
const {Calls} = JSON.parse(readFileSync('witness.plan'));
const rows = Calls.map(({name, args}) => {
  try {
    const value = instance[name](...args);
    return {name, args, result: value === undefined ? [] : [value]};
  } catch (e) {
    if (!(e instanceof WebAssembly.RuntimeError)) throw e;
    return {name, args, error: String(e)};
  }
});
console.log(JSON.stringify(rows, null, 2));
