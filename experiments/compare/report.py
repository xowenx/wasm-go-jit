"""Verify both backends against fixed V8 checked vectors and show medians."""
import hashlib
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

here = Path(__file__).resolve().parent
raw = Path(sys.argv[1]) if len(sys.argv) > 1 else here / 'results/raw.log'
digest = hashlib.sha256((here / 'mix.wasm').read_bytes()).hexdigest()
vectors = {1: (1000000, -1065617733), 256: (50000, -454799237), 1000000: (16, 834495611)}
setup = defaultdict(list)
warm = defaultdict(list)


def require(ok, reason):
    if not ok:
        raise SystemExit('FAIL ' + reason)


def fields(line):
    return dict(part.split('=', 1) for part in line.split()[1:])


blocks = raw.read_text().strip().split('round id=')[1:]
require(len(blocks) == 12, 'expected 12 runs')
for rid, block in enumerate(blocks, 1):
    lines = ('round id=' + block).strip().splitlines()
    require(len(lines) == 10 and lines[-1] == 'PASS', 'incomplete run')
    meta = fields(lines[0])
    require(int(meta['id']) == rid and meta['sha256'] == digest, 'input mismatch')
    names = ['wazero', 'go'] if rid % 2 else ['go', 'wazero']
    for j, name in enumerate(names):
        first = fields(lines[1+j])
        require(first['engine'] == name, 'unexpected order')
        stages = [int(first[k + '_ns']) for k in ('setup', 'compile', 'link', 'load_call', 'total')]
        require(sum(stages[:4]) == stages[4] > 0, 'bad first call timing')
        setup[name].append(stages)
        for row, (steps, (calls, want)) in enumerate(vectors.items()):
            z = fields(lines[3 + 2*row + j])
            require(z['engine'] == name and int(z['steps']) == steps, 'warm call order')
            require(int(z['result']) == want and int(z['calls']) == calls, 'batch checksum')
            require(int(z['total_ns']) > 0, 'warm timing')
            warm[name, steps].append(int(z['total_ns']) / calls)

print('12 fresh processes, alternating order. First result (ms), medians per column.')
print('engine      setup    compile       link  load+call      total')
for name in ('wazero', 'go'):
    values = [median(col)/1e6 for col in zip(*setup[name])]
    print(f'{name:8s}' + ''.join(f'{v:11.4f}' for v in values))
print('Repeated calls (ns per call). Median [min, max] across 12 batches.')
for steps in vectors:
    for name in ('wazero', 'go'):
        v = warm[name, steps]
        print(f'{name:8s} steps={steps:7d} {median(v):12.2f} [{min(v):.2f}, {max(v):.2f}]')
print('PASS')
