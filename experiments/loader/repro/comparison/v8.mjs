// Same assertions as control.mjs, augmented with an explicit V8 GC before read.
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
console.log('Node',process.version,'V8',process.versions.v8)
for(const [name,add,keep] of [['A',25,false],['B',25,true],['C',26,true]]){
 const b=readFileSync(new URL('../src/target/experiments/compiler/fixtures/'+name+'.wasm',import.meta.url))
 assert(WebAssembly.validate(b))
 const m=new WebAssembly.Module(b)
 let pauses=0
 const make=()=>new WebAssembly.Instance(m,{env:{pause:()=>{pauses++}}}).exports
 const first=make()
 assert.throws(()=>first.read(),WebAssembly.RuntimeError)
 assert.equal(first.eval(17),17+add)
 global.gc()
 if(keep)assert.equal(first.read(),17)
 else assert.throws(()=>first.read(),WebAssembly.RuntimeError)
 const next=make()
 assert.throws(()=>next.read(),WebAssembly.RuntimeError)
 assert.equal(next.eval(-40),-40+add)
 if(keep){assert.equal(first.read(),17);assert.equal(next.read(),-40)}
 assert.equal(first.eval(2147483647),(2147483647+add)|0)
 assert.equal(pauses,3)
 console.log('PASS forcedGC',name,createHash('sha256').update(b).digest('hex'),17+add,keep?'17':'trap',pauses)
}
