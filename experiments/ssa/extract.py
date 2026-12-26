from pathlib import Path
import sys,re,shutil
src=Path(sys.argv[1]); dst=Path(sys.argv[2]); dst.mkdir(exist_ok=True)
ln=(src/'compiler.log').read_text().splitlines()
def body(name):
    key='example.org/wasmbackend/guest.'+name+' STEXT'
    a=next(i for i,l in enumerate(ln) if l.startswith(key))
    b=next(i for i,l in enumerate(ln) if i>a and ' STEXT ' in l)
    return '\n'.join(ln[a:b])
out=body('Burn')+'\n'+body('Probe')+'\n'
out=re.sub(r'\([^()]*?/guest/guest.go:',r'(guest/guest.go:',out)
(dst/'guest-assembly.txt').write_text(out)
(dst/'frontend.log').write_text('\n'.join(x for x in ln if x.startswith('WASMGC-SSA '))+'\n')
for f in src.glob('*.dump'): shutil.copyfile(f,dst/f.name)
