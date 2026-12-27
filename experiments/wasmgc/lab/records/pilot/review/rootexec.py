import json,subprocess
for mode in ['L-I','L-C']:
 for case in ['owned','slot','branch','startfail']:
  for cond in ['normal','pre','during'] if case=='owned' else ['normal']:
   p=subprocess.run(['./vf',mode,'own','cases/'+case+'.wasm',cond],capture_output=True,timeout=2)
   d=json.loads(p.stdout)
   print(mode,case,cond,d['status'],d.get('error','').split('\n')[0],d.get('val'),d.get('runtimeClosed'),{k:v for k,v in d.items() if k in ['phase1','phase2','afterStart','afterCall','afterClear','failure','exit']})
