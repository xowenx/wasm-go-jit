import re
import subprocess
from collections import Counter
from pathlib import Path

d = Path(__file__).resolve().parent / "logs"
values = Counter()
for label in ["main", "repeat", "single", "checkmark"]:
    raw = (d / f"p6-{label}.log").read_text()
    data = subprocess.check_output(
        ["go", "tool", "pprof", "-raw", str(d / f"p6-{label}.pprof")], text=True
    )
    lines = [row for row in data.splitlines() if "wasmjitlab/v" in row]
    (d / f"p6-{label}.pcs").write_text("\n".join(lines) + "\n")
    names = set(re.findall(r"wasmjitlab/(v[0-9a-f]+)\.Eval\b", data))
    assert len(names) > 0
    end = raw.splitlines()[-1]
    assert end.startswith("PASS ")
    row = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", end)}
    assert row["retained"] == 128 and row["published"] == 127 and row["denied"] == 1024
    values.update(row)
    addr, lo, hi = [
        int(x, 16)
        for x in re.search(
            "saved_func_ptr=(0x[0-9a-f]+) old_rw=\\[(0x[0-9a-f]+),(0x[0-9a-f]+)\\)", raw
        ).groups()
    ]
    assert lo <= addr < hi and hi - lo == 4096
    points = [
        {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", l)}
        for l in raw.splitlines()
        if l.startswith("resident")
    ]
    assert [p["slots"] for p in points] == [0, 1, 2, 8, 32, 64, 96, 128, 128]
    assert all(p["slots"] * 4096 == p["rx"] == p["rw"] for p in points)
    last = points[-1]
    print(
        label,
        "profile_distinct_Eval",
        len(names),
        "warm_to_retired_heap_delta",
        last["liveheap"] - points[0]["liveheap"],
        "retired_heap",
        last["liveheap"],
        "rss",
        last["rss"],
        "VmHWM",
        last["highwater"],
        "pcln",
        last["pcln_in_rw"],
    )
    print(end)
print(
    "sums across processes; counts only:",
    {k: values[k] for k in ["allstacks", "concurrent_gc", "calls", "denied"]},
)
