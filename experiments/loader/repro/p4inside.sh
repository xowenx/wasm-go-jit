#!/bin/bash
set -eu
cd "$(dirname "$0")"
source env.sh
mkdir -p work/lab/p4inside
cp work/lab/p4/loop.a work/lab/p4inside/
python3 - <<'PY'
from pathlib import Path
s=Path('work/lab/p4/main.go').read_text()
s=s.replace('"fmt"', '"fmt"\n "bytes"\n "context"')
s=s.replace('type pair struct{ begin, end time.Time }','''type pair struct{begin,end time.Time;duringBefore,duringAfter bool}
func inside(name string)bool{
 var data [16384]byte
 n:=runtime.Stack(data[:],true)
 Check(n<len(data),"stack sample truncated")
 return bytes.Contains(data[:n],[]byte("\\n"+name+"("))
}''')
s=s.replace('a := time.Now()\n		runtime.GC()\n		done <- pair{a, time.Now()}','''a := time.Now()
        name:="dyn/spin.Loop"
        if kind=="static" {name="probe.local/lab/spin.Loop"}
        pre:=inside(name)
        runtime.GC()
        b:=time.Now()
        trace.Log(context.Background(),"postGC",kind)
        post:=inside(name)
        done <- pair{a,b,pre,post}''')
s=s.replace('close(stop)','trace.Log(context.Background(),"returned",kind);close(stop)').replace('begin := time.Now()','trace.Log(context.Background(),"entering",kind);begin := time.Now()')
s=s.replace('n := uint64(180000000)','n,err:=strconv.ParseUint(os.Getenv("N"),10,64);Must(err)')
s=s.replace('fmt.Printf("result %s','fmt.Printf("inside %s %d pre=%v post=%v\\n",kind,k,gc.duringBefore,gc.duringAfter)\n fmt.Printf("result %s')
assert 'pre:=inside' in s
Path('work/lab/p4inside/main.go').write_text(s)
PY
cd work/lab
gofmt -w p4inside/main.go
go build -o ../testp4inside ./p4inside
export GOMAXPROCS=1
for row in '180000000 default 5' '650000000 default 5' '180000000 off 3'; do
    read -r N mode samples <<<"$row"
    export N
    unset GODEBUG
    if [ "$mode" == off ]; then export GODEBUG=asyncpreemptoff=1; fi
    prefix="../../logs/p4-cross-$N-$mode"
    timeout -k 2s 50s ../testp4inside "$samples" "$prefix.trace" >"$prefix.log" 2>&1
    go tool trace -d=parsed "$prefix.trace" >"$prefix.events"
    grep '^inside ' "$prefix.log"
done
