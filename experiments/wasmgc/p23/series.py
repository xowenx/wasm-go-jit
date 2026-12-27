"""Independent timed samples. No diagnostic, heap or cancellation probes."""

import argparse
import gzip
import json
from pathlib import Path

from measure import PROGRAMS, job


def paired(opts, run):
    groups = [(p, m) for p in (*PROGRAMS, "rules") for m in ("J-I", "W-C")]
    for block in range(30):
        for slot in range(len(groups)):
            i = (block * 7 + slot + run * 5) % len(groups)
            name, other = groups[i]
            ab = (block + i + run) % 2 == 0
            order = ("J-C", other) if ab else (other, "J-C")
            for pos, mode in enumerate(order):
                yield job(
                    opts,
                    name,
                    mode,
                    "custom" if name == "rules" else "smoke",
                    "timed",
                    0 if name == "soli" else 4,
                    run=run,
                    block=block,
                    slot=slot,
                    order="AB" if ab else "BA",
                    position=pos,
                    other=other,
                )


def full(opts):
    modes = ("J-C", "J-I", "W-C")
    for block in range(3):
        for i, name in enumerate(PROGRAMS):
            for pos in range(3):
                yield job(
                    opts, name, modes[(pos + block + i) % 3], "full", "timed", block=block, position=pos
                )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("inputs", type=Path)
    ap.add_argument("build", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--timeout", type=int, default=900)
    a = ap.parse_args()
    for name, rows in [("first", paired(a, 0)), ("second", paired(a, 1)), ("large", full(a))]:
        with gzip.open(a.out / (name + ".jsonl.gz"), "xt", compresslevel=6) as dest:
            for i, row in enumerate(rows, 1):
                print(json.dumps(row, separators=(",", ":")), file=dest)
                if i % 96 == 0 or name == "large":
                    dest.flush()
                    print(name, i, row["program"], row["mode"], row.get("exit"), flush=True)
        print(name, "done", i, flush=True)
