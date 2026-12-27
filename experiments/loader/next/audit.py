"""Recalculate the baseline metrics independently, pairing by input and process."""

import csv
from pathlib import Path
from statistics import median as med

artifacts = Path(__file__).resolve().parents[1] / "artifacts/p7"
for folder in ("primary", "repeat", "guard", "validation"):
    rows = list(csv.DictReader((artifacts / folder / "samples.csv").open()))
    assert len(rows) == 360
    for group, n in [("warm", 120), ("first", 60)]:
        duration = "ready_ns" if group == "warm" else "cold_ns"
        pairs = {}
        for row in rows:
            if row["type"] != group:
                continue
            assert sum(int(row[k + "_ns"]) for k in ("compile", "link", "register")) == int(
                row["ready_ns"]
            )
            pair = pairs.setdefault((int(row["pair"]), row["input"]), {})
            assert row["engine"] not in pair
            pair[row["engine"]] = row
        assert len(pairs) == n
        mem, plugin = [], []
        for pair in pairs.values():
            assert (
                set(pair) == {"mem", "plugin"} and pair["mem"]["order"] == pair["plugin"]["order"]
            )
            mem.append(int(pair["mem"][duration]))
            plugin.append(int(pair["plugin"][duration]))
        print(
            folder,
            group,
            "pairs",
            n,
            "wins",
            sum(m < p for m, p in zip(mem, plugin)),
            "mem_ms",
            med(mem) / 1e6,
            "plugin_ms",
            med(plugin) / 1e6,
            "ratio",
            round(med(p / m for m, p in zip(mem, plugin)), 4),
        )
        if group == "warm":
            for key, field in [("plugin", "link_ns"), ("mem", "compile_ns")]:
                print(
                    key,
                    field,
                    "share",
                    round(
                        100
                        * sum(int(pair[key][field]) for pair in pairs.values())
                        / sum(int(pair[key]["ready_ns"]) for pair in pairs.values()),
                        3,
                    ),
                )
            print(
                "mem link+reg ms",
                med(int(p["mem"]["link_ns"]) + int(p["mem"]["register_ns"]) for p in pairs.values())
                / 1e6,
                "ready < 10ms",
                sum(x < 10**7 for x in mem),
            )
