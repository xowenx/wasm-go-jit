"""Build a standalone chart from the primary P13 endpoint timings."""

import csv
from collections import defaultdict
from math import log10
from pathlib import Path
from statistics import median

data = Path(__file__).resolve().parents[1] / "artifacts/p13/trials.csv"
series = defaultdict(lambda: defaultdict(list))
with data.open() as stream:
    for row in csv.DictReader(stream):
        if row["where"] == "last":
            key = int(row["n"]), int(row["width"])
            series[key][row["round"]].append(float(row["lookup_ns"]))


def point(n, w):
    group = series[n, w]
    assert len(group) == 3 and all(len(v) == 7 for v in group.values())
    return median(median(v) for v in group.values())


def y(ns):
    return round(432 - 64 * (log10(ns) - 1), 2)


def fmt(ns):
    return f"{ns / 1000:,.2f} µs" if ns >= 1000 else f"{ns:,.2f} ns"


def label(x, h, s, size=17, fill="#435165", anchor="start", weight=400):
    print(
        f'<text x="{x}" y="{h}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{s}</text>'
    )


print("""<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="522" viewBox="0 0 1080 522" role="img" aria-labelledby="title description">
<title id="title">注册粒度与末端 FuncForPC 查询耗时</title>
<desc id="description">纵轴为对数轴。函数总数从 128 增至 10,000 时，逐函数注册的查询成本上升，整批注册的末端查询接近 12 纳秒。</desc>
<rect width="1080" height="522" fill="#fbfcfe" rx="14"/>
<g font-family="Inter, Arial, Noto Sans CJK SC, Microsoft YaHei, PingFang SC, sans-serif">""")
label(38, 46, "末端 FuncForPC 查询耗时", 28, "#13243a", weight=700)
label(38, 78, "首轮 · 纵轴为对数刻度 · 每档 3 个进程，各取 7 次测量的中位数后再取中位数", 17)
xs = [135, 335, 535, 735]
totals = [128, 512, 2048, 10000]
for i, unit in enumerate(["10 ns", "100 ns", "1 µs", "10 µs", "100 µs", "1 ms"]):
    h = y(10 ** (i + 1))
    print(f'<path d="M113 {h}H757" stroke="#dce3ed"/>')
    label(98, h + 6, unit, 16, anchor="end")
for x, n in zip(xs, totals, strict=True):
    print(f'<path d="M{x} 112V448" stroke="#dce3ed" stroke-dasharray="3 5"/>')
    label(x, 475, f"{n:,}", 17, anchor="middle")
label(435, 506, "函数总数", 17, anchor="middle")
for w, name, color, dash in [
    (1, "逐函数注册", "#b14022", "none"),
    (16, "每 16 个函数注册", "#1858ab", "10 5"),
    (None, "全部函数一次注册", "#057369", "3 4"),
]:
    costs = [point(n, w or n) for n in totals]
    coords = " ".join(f"{x},{y(t)}" for x, t in zip(xs, costs, strict=True))
    print(
        f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="3.5" stroke-dasharray="{dash}"/>'
    )
    for i, (x, t) in enumerate(zip(xs, costs, strict=True)):
        print(
            f'<circle cx="{x}" cy="{y(t)}" r="5" fill="{color}" stroke="white" stroke-width="1.5"><title>{name} · {totals[i]:,} · {fmt(t)}</title></circle>'
        )
        if w == 1 and i < 3:
            label(x + 2, y(t) - 16, fmt(t), 16, color, "middle", 600)
    h = y(costs[-1])
    print(f'<path d="M745 {h}H797" stroke="{color}" stroke-width="1.5"/>')
    label(811, h - 6, name, 18, color, weight=600)
    label(811, h + 22, fmt(costs[-1]), 22, "#13243a", weight=700)
print("</g></svg>")
