"""Compare both collections without pooling processes or picking the faster run."""
import csv
import io
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(path):
    with (path / "paired.csv").open() as f:
        rows = [r for r in csv.DictReader(f) if r["order"] == "all"]
    result = {}
    for r in rows:
        key = r["name"], r["other"], r["metric"]
        first = result.setdefault(key, {"winner": r["winner"]})
        assert first["winner"] == r["winner"]
        first[r["round"]] = (float(r["JC_p50_ns"]), float(r["other_p50_ns"]))
    assert len(result) == 30 and len(rows) == 60
    return result


def main():
    a, b = [read(HERE / k) for k in ("records", "replica")]
    assert a.keys() == b.keys()
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["program", "other", "metric", "original", "replica", "both",
                "JC_min_ms", "JC_max_ms", "other_min_ms", "other_max_ms"])
    freq = Counter()
    for k in sorted(a):
        x, y = a[k], b[k]
        decision = x["winner"] if x["winner"] == y["winner"] else "?"
        freq[k[1], k[2], decision] += 1
        pairs = [d[r] for d in (x, y) for r in ("1", "2")]
        times = [round(f(values) / 1e6, 4) for values in zip(*pairs) for f in (min, max)]
        w.writerow([*k, x["winner"], y["winner"], decision, *times])
    dest = HERE / "directions.csv"
    if "--write" in sys.argv:
        with dest.open("x") as f:
            f.write(buf.getvalue())
    else:
        assert buf.getvalue() == dest.read_text()
    for key in sorted(freq):
        print(*key, freq[key])


if __name__ == "__main__":
    main()
