"""Record the pre-backend decoder and validate input classifications independently."""

import gzip
import json
import subprocess as sp
import sys
from pathlib import Path

from control import ROOT, dump, fixtures, sha, write_rows
from fixtures.build import EDGES

CORE = [
    "original",
    "trap",
    "nodes",
    "explicit",
    "dense",
    "handoff",
    "spin",
    "numeric",
    "ping",
    "objects",
    "small",
    "cold",
    "startfail",
]


def measure(work, out):
    out.mkdir(parents=True)
    sp.run([sys.executable, "-B", ROOT / "fixtures/build.py"], check=True)
    source = work / "inputs"
    inspect = work / "bin/inspect"
    inspect.parent.mkdir(exist_ok=True)
    sp.run(["go", "build", "-trimpath", "-o", inspect, "./cmd/inspect"], cwd=ROOT, check=True)
    neg = json.loads(sp.check_output([sys.executable, "-B", ROOT / "fixtures/negative.py"]))
    names = {name: {"class": "ok"} for name in [*CORE, *EDGES]}
    if (source / "renumber.wasm").exists():
        names.update({name: {"class": "ok"} for name in ["constant", "length", "renumber"]})
    for name, item in neg.items():
        assert name not in names
        (source / (name + ".wasm")).write_bytes(bytes.fromhex(item["hex"]))
        names[name] = item
    data = [source / (k + ".wasm") for k in names]
    guest = sp.check_output([inspect, *data], timeout=20)
    (out / "ir.jsonl.gz").write_bytes(gzip.compress(guest, mtime=0))
    reference = sp.check_output(["node", ROOT / "fixtures/validate.mjs", *data], timeout=20)
    (out / "v8.jsonl").write_bytes(reference)
    dump(out / "inputs.json", neg)
    rows = []
    for meta, v8, (key, item), path in zip(
        guest.splitlines(), reference.splitlines(), names.items(), data, strict=True
    ):
        result = json.loads(meta)
        js = json.loads(v8)
        issue = result["issue"] or {}
        assert sha(path.read_bytes()) == result["sha256"] and js["file"] == result["file"] == path.name
        rows.append(
            dict(
                name=key,
                bytes=result["length"],
                sha256=result["sha256"],
                want=item["class"],
                actual=issue.get("Category", "ok"),
                offset=issue.get("Offset", ""),
                error=issue.get("Detail", ""),
                v8_valid=int(js["ok"]),
            )
        )
    write_rows(out / "acceptance.csv", rows)
    for row in rows:
        assert row["actual"] == row["want"], row
        assert row["v8_valid"] == int(row["want"] in {"ok", "unsupported"}), row
    print("P17", len(rows), "input classifications agree, including", len(neg), "controls")


if __name__ == "__main__":
    w = Path(sys.argv[1]).resolve()
    fixtures(w)
    measure(w, w / "p17")
