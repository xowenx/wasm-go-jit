"""Rejoin strace records per thread. Classify each pair in allocation order."""

import os
import re
from pathlib import Path

trace = Path(os.environ["NEXT"]) / "logs/p9-maps.log"
pending = {}
events = []
live = {}
for line in trace.read_text().splitlines():
    tid, body = line.split(maxsplit=1)
    if body.endswith("<unfinished ...>"):
        assert tid not in pending
        pending[tid] = body.split("<unfinished")[0].rstrip()
        continue
    if " resumed>" in body:
        body = pending.pop(tid) + body.split(" resumed>")[1]
    if "MAP_32BIT" in body:
        m = re.fullmatch(
            r"mmap\(NULL, 4096, PROT_READ\|PROT_WRITE, MAP_PRIVATE\|MAP_ANONYMOUS\|MAP_32BIT, 0, 0\)\s+= (0x\w+)",
            body,
        )
        assert m and m[1] not in live, body
        live[m[1]] = len(events)
        events.append("rw")
    elif m := re.fullmatch(
        r"(munmap|mprotect)\((0x\w+), 4096(, PROT_READ\|PROT_EXEC)?\)\s+= 0", body
    ):
        if m[2] not in live:
            continue
        i = live[m[2]]
        assert events[i] == "rw"
        if m[1] == "munmap":
            del live[m[2]]
            events[i] = "gone"
        else:
            events[i] = "rx"
assert not pending
pairs = list(zip(events[::2], events[1::2], strict=True))
assert pairs == [("rx", "rw")] + [("gone", "gone")] * 16 + [("rx", "rw")] * 127
assert len(live) == 256
print(
    "page_bytes=4096 allocated=",
    len(events),
    "released=",
    events.count("gone"),
    "RX=",
    events.count("rx"),
    "RW=",
    events.count("rw"),
)
print("pairs 1: RX RW | 2..17: both unmapped | 18..144: RX RW")
