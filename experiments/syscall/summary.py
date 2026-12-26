from pathlib import Path
import sys,statistics

source=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent / 'results'
print('Medians. Timer and timeout P=1. Pause, full work, short call P=2. CPU/wall P=1.')
print('mode         timer_ms  return_ms  closed   pause_ms    full_ms   short_ns  cpu/wall')
for name in ('stable-off','enter','block','pr-off','pr-on','stable-on'):
    rows={}
    for line in (source/(name+'.txt')).read_text().splitlines()[1:]:
        cols=line.split()
        r=dict(v.split('=',1) for v in cols[1:])
        rows.setdefault(cols[0],[]).append(r)
    assert rows['bounce'][0]['result']=='42' and rows['bounce'][0]['memory']=='131072'
    assert len(rows['gc'])==5 and all(r['gc_count']=='1' for r in rows['gc'])
    assert len(rows['short'])==5
    one=[r for r in rows['timer'] if r['p']=='1']
    assert len(one)==5
    def median(rs,k): return statistics.median(float(x[k]) for x in rs)
    count=sum(r['closed']=='true' for r in one)
    c='-' if 'load' not in rows else format(median(rows['load'],'cpu_wall'),'.2f')
    print(f"{name:<12} {median(one,'first_ms'):8.2f}  {median(one,'work_ms'):9.2f}  {count:4d}/5 {median(rows['gc'],'pause_ms'):10.4f}  {median(rows['gc'],'work_ms'):9.2f}  {median(rows['short'],'ns'):9.2f} {c:>8}")
