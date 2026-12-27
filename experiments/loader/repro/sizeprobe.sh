#!/bin/bash
set -eu
cd "$(dirname "$0")"
source env.sh
mkdir -p work/sizeprobe
cat >work/sizeprobe/stack.go <<'GO'
// Additional read-only test instrumentation, only for this run.
package runtime

//go:nosplit
func LabCurrentStackSize() uintptr {
 g:=getg()
 return g.stack.hi-g.stack.lo
}
GO
python3 - <<'PY'
from pathlib import Path
import os,json
base=Path('work/sizeprobe').resolve()
changes={str(Path(os.environ['GOROOT'])/'src/runtime/lab_stacksize.go'):str(base/'stack.go')}
for k in ['p2','p3']:
 src=Path('work/lab/'+k+'/main.go').resolve()
 out=base/(k+'.go')
 body=src.read_text()
 if k=='p2':
  body=body.replace('s.a = stackAddr(&mark)','beforeBytes:=runtime.LabCurrentStackSize(); s.a = stackAddr(&mark)').replace('s.pan = recover()','s.pan = recover(); afterBytes:=runtime.LabCurrentStackSize(); fmt.Printf("confirmed %s stackBytes=%d->%d\\n",prefix,beforeBytes,afterBytes); Check(afterBytes>beforeBytes,"did not grow")')
 else:
  body=body.replace('before := addr(&marker)','small:=runtime.LabCurrentStackSize();before := addr(&marker)').replace('after := addr(&marker)','after := addr(&marker); big:=runtime.LabCurrentStackSize();fmt.Printf("confirmed %s stackBytes=%d->%d\\n",want,small,big);Check(big>small,"did not grow")')
 assert 'LabCurrentStackSize' in body
 changes[str(src)]=str(out)
 out.write_text(body)
(base/'overlay.json').write_text(json.dumps({'Replace':changes},indent=2))
PY
cd work/lab
for k in p2 p3; do
    go build -overlay=../sizeprobe/overlay.json -o ../sizeprobe/$k ./$k
    GODEBUG=gcshrinkstackoff=1,asyncpreemptoff=1 timeout -k 2s 40s ../sizeprobe/$k >../../logs/$k-stacksize.log 2>&1
    grep '^confirmed' ../../logs/$k-stacksize.log | sort | uniq -c
done
