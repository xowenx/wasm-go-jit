import subprocess, json
from pathlib import Path
for loop in ('L-I','L-C'):
 for f in sorted(Path('cases').glob('*.wasm')):
  tests=['with','without'] if 'phase' in f.stem or f.stem in ('direct','wrapped') else ['with']
  for a in tests:
   cmd=['./vf',loop,'probe',str(f),a]+([] if f.stem=='startphase' else ['test']+(['1'] if f.stem=='direct' else []))
   p=subprocess.run(cmd,capture_output=True,timeout=2)
   d=json.loads(p.stdout)
   print(loop,f.stem,a,d['status'],d.get('stage'),d.get('val'),d.get('phase'),d.get('error','').split('\n')[0], d.get('root_summary',{}).get('callbacks'))
