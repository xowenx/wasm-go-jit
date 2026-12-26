"""Tabulate observations and check the compiler's own dumps."""
from pathlib import Path
from statistics import median
import sys,re
root=Path(sys.argv[1])
for filename in ['default.log','asyncpreemptoff.log']:
    raw=(root/filename).read_text()
    assert raw.count('answer=42 hash=-1834864645')==5
    phase=[dict(v.split('=',1) for v in L.split()) for L in raw.splitlines() if L.startswith('stage=')]
    assert len(phase)==15
    assert all(p['alive']==('false/false' if p['stage']=='3' else 'true/true') for p in phase)
    med=[median(float(p[key]) for p in phase) for key in ('timer_ms','gc_end_ms','loop_ms')]
    count=sum(p['inside']=='true/true' for p in phase)
    print(filename,'Burn on stack at both samples:',str(count)+'/15',
          'timer, GC return, loop return in ms:',*med)
def dump(name):
    return next(root.glob(name)).read_text()
before=dump('Probe_*__opt.dump')
after=dump('Probe_*__writebarrier.dump')
asm=(root/'guest-assembly.txt').read_text()
burn,probe=asm.split('example.org/wasmbackend/guest.Probe STEXT')
assert 'Phi <int32>' in dump('Burn_*__opt.dump')
assert 'Store <mem> {*Node}' in before and 'runtime.writeBarrier' not in before
assert 'runtime.writeBarrier' in after and 'WBend' in after
assert 'runtime.gcWriteBarrier2' in probe and 'runtime.gcWriteBarrier1' in probe
assert 'FUNCDATA' in probe and 'PCDATA' in probe and 'CALL' not in burn
assert 'Probe stub ran' in (root/'stock.log').read_text()
assert 'answer=42 hash=1588070907' in (root/'static.log').read_text()
assert 'answer=43 hash=1588070907' in (root/'variant.log').read_text()
print('Phi, typed Store, write barrier, function metadata, call-free loop and controls verified.')
