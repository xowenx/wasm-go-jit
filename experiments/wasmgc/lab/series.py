"""Render paired order summaries for two independent complete runs."""

import csv
import sys

from bench import MAIN, OTHER, POINTS
from control import ROOT


class Series:
    def __init__(self, d):
        with (d / "paired.csv").open() as stream:
            self.r = {
                (
                    x["job"],
                    int(x["pairs"]),
                    int(x["tasks"]),
                    x["left"],
                    x["right"],
                    x["metric"],
                    x["order"],
                ): x
                for x in csv.DictReader(stream)
            }

    def point(self, job, n, t, pair, metric):
        return [self.r[(job, n, t, *pair, metric, order)] for order in ("all", "AB", "BA")]


def winner(cells):
    choices = []
    for x in cells[1:]:
        assert int(x["count"]) == int(x["required"]) == 15
        diff = float(x["delta_p50"])
        if diff > 0 and int(x["left_wins"]) >= 8:
            choices.append(x["left"])
        elif diff < 0 and int(x["right_wins"]) >= 8:
            choices.append(x["right"])
        else:
            choices.append("—")
    return choices[0] if len(set(choices)) == 1 else "—"


def us(ns):
    return f"{float(ns) / 1000:,.1f}"


def evidence(cells):
    all_, ab, ba = cells
    return f"{us(ab['delta_p50'])} / {us(ba['delta_p50'])} | {all_['left_wins']} / {all_['right_wins']}"


def stable(first, second):
    a, b = winner(first), winner(second)
    return a if a == b else "—"


def render(first, rep):
    a, b = Series(first), Series(rep)
    text = [
        "# P21 · 两轮配对统计",
        "",
        "每轮每点 30 对独立进程，AB 和 BA 各 15 对。两轮不合池，主表为 runtime 已创建后接收原件到完整负载结束。单位为 µs，保留一位小数。每对时间差按 B − A 计算，正值表示 A 更快。AB、BA 两列给出各自的配对差中位数。胜数按 A / B 合并两个顺序，平局另见 CSV。只有两轮、两种顺序的中位差同向且每组胜过半，才填入方向列。横线表示证据不足以给出一致方向。",
        "",
        "[首轮 p50、p95、胜数](records/final/p21/paired.csv) · [第二轮同口径结果](records/replication/p21/paired.csv) · [执行模式](records/final/p21/eligibility.csv) · [计时边界](README.md#如何读计时数据) · [决策](../REPORT.md)",
        "",
        "p50 按通常中位数计算，p95 取最近秩。每序 15 对时 p95 即最大值，尾部差异不宜外推。配对差中位数与两列时间中位数之差可能不同。未做显著性检验，AB/BA 顺序轮转，不将顺序间的差异解释为因果效应。",
        "",
        "## 按业务负载点汇总",
        "",
        "每格分别计两轮均支持 A、均支持 B、未确认方向的点数。进程冷启动和 runtime 首次结果均截至第一次 `used(0)`。每个进程独立启动，后续工作量相同并不意味着启动差异来自后续调用。",
        "",
        "| A / B | 完整负载 | 进程冷启动 | runtime 首次结果 |",
        "|---|---:|---:|---:|",
    ]
    for pair in MAIN:
        values = []
        for metric in ("total_ns", "cold_ns", "first_ns"):
            outcomes = [
                stable(a.point("timed", *point, pair, metric), b.point("timed", *point, pair, metric))
                for point in POINTS
            ]
            values.append(" / ".join(str(outcomes.count(k)) for k in (*pair, "—")))
        text.append("| " + " / ".join(pair) + " | " + " | ".join(values) + " |")
    for pair in MAIN:
        text.extend(
            [
                "",
                f"## A 为 {pair[0]}，B 为 {pair[1]}",
                "",
                "| 短操作对数 | 计算数 | 首轮 A / B p50 | 首轮差 AB / BA | 首轮胜数 | 第二轮差 AB / BA | 第二轮胜数 | 方向 |",
                "|---:|---:|---:|---:|---:|---:|---:|---|",
            ]
        )
        for n, t in POINTS:
            x, y = [s.point("timed", n, t, pair, "total_ns") for s in (a, b)]
            text.append(
                f"| {n} | {t} | {us(x[0]['left_p50'])} / {us(x[0]['right_p50'])} | {evidence(x)} | {evidence(y)} | {stable(x, y)} |"
            )
    text.extend(
        [
            "",
            "## 单项与热调用",
            "",
            "下列时间不包含首次编译和完整启动。空回调含 guest 循环，陷阱只计 512 次异常调用。缓存行将应用层重用 compiled module 到首结果与再次调用编译 API 分开。",
            "",
            "| 项目 | A / B | 首轮 A / B p50 | 首轮差 AB / BA | 首轮胜数 | 第二轮差 AB / BA | 第二轮胜数 | 方向 |",
            "|---|---|---:|---:|---:|---:|---:|---|",
        ]
    )
    for job, n, t, metric, label in [
        ("warm", 1024, 64, "hot_short_ns", "热短操作 × 1,024"),
        ("warm", 1024, 64, "hot_work_ns", "热 work × 64"),
        ("cache", 0, 0, "app_hit_first_ns", "命中到首次结果"),
        ("cache", 0, 0, "engine_repeat_ns", "再次 CompileModule"),
        ("dense", 0, 4096, "batch_ns", "成环 × 4,096"),
        ("trap", 0, 512, "batch_ns", "trap × 512"),
        ("ping", 0, 16384, "batch_ns", "空回调 × 16,384"),
    ]:
        for pair in MAIN if job in ("warm", "cache") else OTHER:
            x, y = [s.point(job, n, t, pair, metric) for s in (a, b)]
            text.append(
                f"| {label} | {pair[0]} / {pair[1]} | {us(x[0]['left_p50'])} / {us(x[0]['right_p50'])} | {evidence(x)} | {evidence(y)} | {stable(x, y)} |"
            )
    extra = ROOT / "records/short-series"
    one, two = [Series(extra / key) for key in ("first", "second")]
    text.extend(
        [
            "",
            "## 附录 · 只增加短操作对数",
            "",
            "追加实验与主表分开。每轮 480 个进程，四点均不调用 `work`。沿用完整负载的计时边界、配对及判断方法。两轮复用同一批独立诊断，样本中的 `proof` 相对于附录目录。",
            "",
            "[诊断与纳入条件](records/short-series/eligibility.csv) · [首轮](records/short-series/first/paired.csv) · [第二轮](records/short-series/second/paired.csv) · [复跑入口](scale.py)",
            "",
            "| A / B | 短操作对数 | 首轮 A / B p50 | 首轮差 AB / BA | 首轮胜数 | 第二轮 A / B p50 | 第二轮差 AB / BA | 第二轮胜数 | 方向 |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for pair in (("J-C", "W-C"), ("L-C", "L-Q")):
        for n in (2048, 4096, 8192, 16384):
            x, y = [s.point("timed", n, 0, pair, "total_ns") for s in (one, two)]
            text.append(
                f"| {pair[0]} / {pair[1]} | {n} | {us(x[0]['left_p50'])} / {us(x[0]['right_p50'])} | {evidence(x)} | {us(y[0]['left_p50'])} / {us(y[0]['right_p50'])} | {evidence(y)} | {stable(x, y)} |"
            )
    return "\n".join(text) + "\n"


if __name__ == "__main__":
    rendered = render(ROOT / "records/final/p21", ROOT / "records/replication/p21")
    if sys.argv[1:] == ["--check"]:
        assert rendered == (ROOT / "SERIES.md").read_text()
    elif not sys.argv[1:]:
        sys.stdout.write(rendered)
    else:
        raise SystemExit("expected no arguments or --check")
