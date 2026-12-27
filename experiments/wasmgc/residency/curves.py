"""Deterministic resource curves. No charting dependency in a clean checkout."""

import math


COLORS = {
    "J-I": ("#7a4ca0", "5 4"),
    "J-C": ("#174ca4", ""),
    "W-C": ("#bb432f", ""),
    "L-I": ("#977239", "7 3 2 3"),
    "L-C": ("#d38909", "8 5"),
    "L-Q": ("#097263", ""),
}


def ticks(values):
    lo = min(*values, 0)
    hi = max(*values, 1)
    target = (hi - lo) / 5
    scale = 10 ** math.floor(math.log10(target))
    step = next(k * scale for k in (1, 2, 2.5, 5, 10) if k * scale >= target)
    return [step * k for k in range(math.floor(lo / step), math.ceil(hi / step) + 1)]


def render(stages):
    groups = {}
    for row in stages:
        if row["scenario"] == "distinct" and row["workers"] == 1 and row["Stage"] in ("host", "load"):
            groups.setdefault((row["mode"], row["n"]), []).append(row)
    n = max(k[1] for k in groups)
    series = {mode: groups[mode, n] for mode in COLORS if (mode, n) in groups}
    svg = [
        '<svg width="1120" height="770" viewBox="0 0 1120 770" xmlns="http://www.w3.org/2000/svg">',
        '<rect width="1120" height="770" fill="#fff"/>',
        '<g fill="#243348" font-family="Noto Sans CJK SC, sans-serif">',
    ]

    def label(x, y, text, size=14, anchor="start"):
        svg.append(
            f'<text font-size="{size}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{text}</text>'
        )

    def line(x, y, end_x, end_y):
        svg.append(f'<path d="M{x:.1f},{y:.1f} L{end_x:.1f},{end_y:.1f}" stroke="#dae2ec"/>')

    label(50, 40, f"连续加载 {n} 份不同常量的模块", 24)
    label(50, 71, "保留已加载模块与实例，纵轴相对活实例对照。横轴从完成 host 注册后起算。", 15)
    for i, mode in enumerate(series):
        color, dash = COLORS[mode]
        pos = 62 + i * 150
        svg.append(
            f'<path d="M{pos},103 h40" stroke="{color}" stroke-dasharray="{dash or "none"}" stroke-width="3"/>'
        )
        label(pos + 52, 108, mode, 16)

    w, h = 432, 192
    metrics = (
        ("ExecAnonDelta", "匿名可执行映射 / KiB", 1024),
        ("HeapDelta", "Go HeapAlloc / KiB", 1024),
        ("RSSDelta", "进程 RSS / KiB", 1024),
        ("TotalAllocDelta", "累计 Go 分配 / KiB", 1024),
    )
    for i, (key, title, divisor) in enumerate(metrics):
        x, y = 96 + (i % 2) * 534, 167 + (i // 2) * 288
        label(x, y - 16, title, 17)
        levels = ticks([r[key] / divisor for rows in series.values() for r in rows])
        low, high = levels[0], levels[-1]
        for level in levels:
            v = y + h - h * (level - low) / (high - low)
            line(x, v, x + w, v)
            label(x - 9, v + 5, f"{level:g}", 12, "end")
        for j in range(5):
            v = x + j * w / 4
            line(v, y, v, y + h)
            label(v, y + h + 21, str(j * n // 4), 13, "middle")
        label(x + w / 2, y + h + 44, "模块数", 13, "middle")
        for mode, rows in series.items():
            color, dash = COLORS[mode]
            points = []
            for row in rows:
                vx = x + w * row["Step"] / n
                vy = y + h - h * (row[key] / divisor - low) / (high - low)
                points.append(f"{vx:.2f},{vy:.2f}")
            path = " ".join(points)
            svg.append(
                f'<polyline points="{path}" stroke="{color}" fill="none" '
                f'stroke-width="2" stroke-dasharray="{dash or "none"}"/>'
            )
    label(50, 734, "各曲线取自独立进程。HeapAlloc 与 RSS 为阶段采样，含诊断和调用开销。", 14)
    label(
        50,
        757,
        "J 与 W 使用同源的不同编译目标，L 使用 322 B 夹具。每种输入的不同版本只改变代码中的递推常量。",
        14,
    )
    return ("\n".join(svg + ["</g>", "</svg>"]) + "\n").encode()
