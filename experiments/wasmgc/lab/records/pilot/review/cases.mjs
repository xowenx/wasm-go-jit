import { readFileSync } from 'node:fs';
for (const file of process.argv.slice(2)) {
 const out={file, validates: false, phases:[]};
 const raw=readFileSync(file);
 try {
  const mod=new WebAssembly.Module(raw); out.validates=true;
  const inst=new WebAssembly.Instance(mod,{env:{phase:n=>out.phases.push(n)}});
  if (inst.exports.test) out.value=inst.exports.test(1);
 } catch (e) { out.error=String(e); }
 console.log(JSON.stringify(out));
}
