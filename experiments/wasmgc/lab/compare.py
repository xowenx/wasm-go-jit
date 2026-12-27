"""P20. Compare each call with an independently generated model and V8 run."""

import gzip
import json
import re
import shutil
import subprocess as sp
import sys
from itertools import zip_longest
from pathlib import Path

from control import ROOT, GC, dump, run, sha, trace_check, write_rows
from products import CASES, LOWER, facts, shared


def save_json(path, obj):
    path.write_bytes(gzip.compress(json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode(),mtime=0))


def load_json(path):
    return json.loads(gzip.decompress(path.read_bytes()))


def oracle(work,out):
    out.mkdir(parents=True)
    with (out/"oracle.log").open("wb") as log:
        sp.run([sys.executable,"-B",ROOT/"oracle/run.py",work/"inputs",work/"oracle"],check=True,stdout=log,stderr=sp.STDOUT)
    with (out/"negative.log").open("wb") as log:
        sp.run([sys.executable,"-B",ROOT/"oracle/test_oracle.py",work/"inputs"],check=True,stdout=log,stderr=sp.STDOUT)


def record(work,out):
    for f in (work/"oracle").rglob("*"):
        if not f.is_file(): continue
        dest=out/f.relative_to(work)
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.with_suffix(dest.suffix+".gz").write_bytes(gzip.compress(f.read_bytes(),mtime=0))


def replay(out,work):
    for f in (out/"oracle").rglob("*.gz"):
        dest=work/f.relative_to(out).with_suffix("")
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(gzip.decompress(f.read_bytes()))
    sp.run([sys.executable,"-B",ROOT/"oracle/run.py","--check",work/"oracle"],check=True,stdout=sp.DEVNULL)


def plan():
    for diag in (False,True):
        for name in CASES:
            for mode in GC:
                yield name,mode,diag
        yield "linear","W-C",diag


def inputs(work):
    for name in [*CASES,"linear"]:
        orig="original" if name=="linear" else name
        model=json.loads((work/"oracle"/(orig+".json")).read_bytes())
        data=work/"inputs"/(name+".wasm")
        checksum=sha(data.read_bytes())
        if name!="linear":assert model["sha256"]==checksum
        calls=model["calls"]
        actions={"SHA":checksum,"Watch":sorted(set(k for v in calls for k in v["globals"])),
                 "Phase":any(t["phase"] for t in calls),
                 "Calls":[{k:t[k] for k in ("name","args","instance")} for t in calls]}
        assert all("result" not in c and "trap" not in c for c in actions["Calls"])
        dump(work/"inputs"/(name+".plan"),actions)


def ident(name,mode,diag):
    return f"{name}-{mode}-"+("diag" if diag else "plain")


def collect(work,out):
    inputs(work)
    raw=out/"raw"
    raw.mkdir()
    traces=out/"trace"
    traces.mkdir()
    for name,mode,diag in plan():
        key=ident(name,mode,diag)
        trace=traces/(key+".log") if not diag and name in ("original","explicit","linear") else None
        item=run(work,mode,"compare",name,name+".plan",diagnostic=diag,trace=trace,timeout=25)
        if trace:
            item["trace"]=trace.name
            item["process_check"]=trace_check(trace)
        save_json(raw/(key+".json.gz"),item)
        g=item["raw"]
        if g["status"]!="PASS":print(key,g.get("stage"),g.get("error",item.get("stop",""))[:150],flush=True)
