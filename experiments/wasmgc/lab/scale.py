"""P21 supplemental short-only series, separate from the 14 P14 workloads."""

import argparse
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import bench
import build
import compare
from control import ROOT, fixtures, rows, run, write_rows
from execution import EXPECTED
from provenance import metadata

LONG = [
    ("timed", n, 0, a, b)
    for n in (2048, 4096, 8192, 16384)
    for a, b in (("J-C", "W-C"), ("L-C", "L-Q"))
]
CASES = [(mode, *point[:3]) for point in LONG for mode in point[3:]]


def validate(d, e):
    ok = set()
    stats = []
    # P16's real Wazevo listener establishes the export indices independently.
    with gzip.open(ROOT.parent / "smoke/records/logs/W-C-dispatch-limit.jsonl.gz") as f:
        indexes = {
            label: str(x["index"])
            for x in map(json.loads, f)
            if x["event"] == "listener"
            for label in x.get("exports") or []
        }
    for key in CASES:
        mode, job, n, tasks = key
        proof = compare.load_json(d / "probes" / (bench.identify(key) + ".json.gz"))
        observed = e.validate(proof, key, True)
        missing = e.reasons(mode, job)
        if observed != EXPECTED[mode]:
            missing.append("diagnostic: " + observed)
        if not missing:
            if mode == "W-C":
                listener = proof["raw"]["listener"]
                assert listener[indexes["used"]] == n + 1 and listener[indexes["reserve"]] == n
            if mode.startswith("L-"):
                assert proof["raw"]["root_summary"]["counts"]["Frames"] == 2 * n + 2
            ok.add(key)
        stats.append(
            dict(
                mode=mode,
                pairs=n,
                observed=observed,
                eligible=int(not missing),
                excluded=", ".join(missing),
            )
        )
    return stats, ok


def experiment(work, d):
    d.mkdir(parents=True)
    metadata(d, ["P21 supplemental short-only"])
    for key in ("j", "jd", "w", "q"):
        build.build(work, key, d / "build")
    fixtures(work)
    e = bench.Evidence(
        ROOT / "records/final", ROOT.parent / "direct/records", ROOT.parent / "smoke/records"
    )
    (d / "probes").mkdir()
    for key in CASES:
        mode, job, n, tasks = key
        r = run(work, mode, job, bench.guest(mode, job), n, tasks, diagnostic=True, as_gib=32)
        compare.save_json(d / "probes" / (bench.identify(key) + ".json.gz"), r)
    results, ok = validate(d, e)
    write_rows(d / "eligibility.csv", results)
    for which in ("first", "second"):
        (d / which).mkdir()
        bench.measure(work, d / which, e, ok, LONG)


def check(d):
    e = bench.Evidence(
        ROOT / "records/final", ROOT.parent / "direct/records", ROOT.parent / "smoke/records"
    )
    results, ok = validate(d, e)
    assert [{k: str(v) for k, v in row.items()} for row in results] == rows(d / "eligibility.csv")
    for which in ("first", "second"):
        bench.report(d / which, e, ok, False, LONG)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, help="new absolute directory; omit to verify archived evidence")
    opts = ap.parse_args()
    if opts.out:
        if not opts.out.is_absolute() or opts.out.exists():
            ap.error("choose a new absolute directory")
        with TemporaryDirectory(prefix="wasmgc-scale-") as tmp:
            experiment(Path(tmp), opts.out)
        check(opts.out)
    else:
        check(ROOT / "records/short-series")
