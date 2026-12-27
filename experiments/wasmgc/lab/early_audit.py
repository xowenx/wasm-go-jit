"""从 P15-J 和 P16 的原始日志复核分派、对象寿命和调用边界。仅读取文件。

默认检查两个归档。显式传入 --direct 或 --smoke 时仅检查指定的 records 目录。
补充各组原有的汇总程序，不使用其 CSV 或成功标志代替逐项验收。
"""

import argparse
from collections import Counter
from functools import cache
import gzip
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
MASK = (1 << 32) - 1
BUSINESS = Counter(used=1050, reserve=522, work=30)


class AuditError(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise AuditError(message)


def fields(row, **expected):
    for key, value in expected.items():
        if key not in row or row[key] != value:
            seq = next((row[k] for k in ("case", "call", "ordinal", "attempt", "stage") if k in row), "-")
            raise AuditError(f"{row['event']} #{seq} {key} 期望 {value!r}，实得 {row.get(key, '缺失')!r}")


def read(path):
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rb") as stream:
        return [json.loads(line) for line in stream]


def events(rows, name):
    return [r for r in rows if r["event"] == name]


def one(rows, name):
    found = events(rows, name)
    require(len(found) == 1, f"{name} 期望 1 条，实得 {len(found)} 条")
    return found[0]


def must_reject(check, rows, reason):
    # Callers alter copies only. An unrelated exception must fail the self-test.
    try:
        check(rows)
    except AuditError as exc:
        require(reason in str(exc), f"负对照未在 {reason} 处检出，实得 {exc}")
        return
    raise AuditError(f"漏检负对照 {reason}")


@cache
def step(n, seed):
    for _ in range(n):
        seed = (1664525 * seed + 1013904223) & MASK
    return seed if seed < 1 << 31 else seed - (1 << 32)


def business(calls, reference):
    """Replay the logged operations. A work result of -1 is a regular integer."""
    require(Counter(c["name"] for c in calls) == BUSINESS, "业务调用数")
    books = [[0] * 32, [0] * 32]
    low = invalid = 0
    for i, c in enumerate(calls):
        op, args, side = c["name"], c["args"], c["instance"]
        require(side in (0, 1), f"业务 #{i} 实例")
        book = books[side]
        if op == "work":
            require(-1 <= args[0] <= 65537, f"业务 #{i} 循环次数超出 P14 范围")
            value = step(*args)
        elif op == "used":
            k, = args
            value = book[k] if 0 <= k < 32 else -2
        else:
            k, amount, limit = args
            if not 0 <= k < 32 or amount <= 0 or limit < 0:
                value = -2
            elif book[k] + amount > limit:
                value = -1
                low += 1
            else:
                book[k] += amount
                value = book[k]
        invalid += op != "work" and value == -2
        fields(c, case=i, want=value, got=value)
        identity = (side, op, args)
        require(reference.setdefault(i, identity) == identity, f"业务 #{i} 跨组输入不一致")
    require((low, invalid) == (147, 258), "业务错误分类")
    return books


def releases(rows, expected, active):
    seen = events(rows, "release")
    require([r["stage"] for r in seen] == expected, f"release 顺序或数量不符，期望 {expected}")
    for r in seen:
        fields(r, active=active, unverified=0)
        lifetime(r["weak_live_after_each_gc"], 1 if r["stage"] == "failed-start" else 2)


def lifetime(series, bound, *, initial=False):
    # watch() stops on zero or after 12 GCs. The trap series also has a pre-GC sample.
    require(1 <= len(series) - int(initial) <= 12 and series[-1] == 0 and
            all(0 <= n <= bound for n in series) and series == sorted(series, reverse=True),
            f"弱引用存活数与释放窗口不符 {series}")


def dispatch(rows, expected, *, starts=0):
    """Check actual Go dispatches for the default-budget runs, including J-I."""
    samples = events(rows, "sample")
    final = samples[-1]
    fields(final, stage="closed")
    mode = rows[0]["mode"]
    path = "Interpreter" if mode == "J-I" else "Native"
    layout = one(rows, "exports")
    exports = layout["functions"]
    require(set(exports) == expected.keys(), "导出函数集合")
    previous = {}
    for s in samples:
        entries = s["entries"]
        require(s["jit_available"] and previous.keys() <= entries.keys(), f"{s['stage']} 分派缺失")
        for idx, c in entries.items():
            count = c["Dispatch"]
            require(count == c[path] == c["Native"] + c["Interpreter"] and
                    count >= previous.get(idx, 0) and not (c["OSR"] or c["Instr"] or c["DroppedBefore"]),
                    f"{s['stage']} 函数 {idx} 分派与 {mode} 不符")
            exits = sum(c[k] for k in ("Return", "Trap", "Poll", "TierUp", "Alloc", "Op", "Instr", "Other"))
            require(exits == c["Native"] + c["Resumed"], f"{s['stage']} 函数 {idx} 原生退出数")
            previous[idx] = count
    for name, count in expected.items():
        actual = previous.get(str(exports[name]))
        require(actual == count, f"{name} 分派期望 {count}，实得 {actual}")
    internal = layout["body_offsets"].keys() - {str(i) for i in exports.values()}
    if starts:
        require(len(internal) == 1 and previous.get(next(iter(internal))) == starts, "start 分派次数")
    if "probe" in expected and path == "Interpreter":
        # Native calls can go directly from probe to burn without another Go dispatch.
        require(len(internal) == 1 and previous.get(next(iter(internal))) == 2, "burn 解释分派次数")
    if "work" in expected:
        mid = [s for s in samples if s["stage"] == "model-complete"]
        require(len(mid) == 1, "model-complete 快照")
        for name, count in BUSINESS.items():
            observed = mid[0]["entries"].get(str(exports[name]), {}).get(path)
            require(observed == count + (2 if name == "used" else 0), f"{name} 业务分派数")


def check_books(rows, trap, diagnostic, reference):
    books = business(events(rows, "model"), reference)
    fields(one(rows, "business"), cells=books, low=147, invalid=258, counts=BUSINESS)
    faults = [r for r in rows if r["event"] in ("bounds", "recovery")]
    require([r["event"] for r in faults] == (["bounds", "recovery"] * 2 if trap else []),
            "bounds 与 recovery 顺序")
    right = books[1]
    for i, idx in enumerate((32, -1) if trap else ()):
        fields(faults[2*i], ordinal=i, index=idx, instance=1, type="*wasm.RuntimeError",
               error="array element access out of bounds", func=3, offset=351)
        cell = next(k for k in range(i, 32) if right[k] < (1 << 31) - 1)
        right[cell] += 1
        fields(faults[2*i+1], bounds_index=idx, cells_checked=64, wrote=cell, new_value=right[cell])
    fields(one(rows, "rebuild"), fresh=[7] + [0] * 31, survivor=right)
    if diagnostic:
        fields(one(rows, "book"), left=2, right=2, global_roots=1, array_length=32)
        releases(rows, ["left-retired"], 2)
        # Two initial reads, nine full book reads and one write around replacement.
        counts = BUSINESS + Counter(used=2 + 9 * 32, reserve=1)
        if trap:
            counts.update(used=2 * 64, reserve=2, trap_access=2 * (1 + 32 + 1))
        dispatch(rows, counts, starts=3)


def check_nodes(rows, offset, diagnostic):
    calls = [r for r in rows if r["event"] in ("normal", "trap")]
    require(len(calls) == 514, "nodes 调用数")
    h = 123
    for i, r in enumerate(calls):
        if i in (0, 513):
            h = step(3 * 4096, h)
            fields(r, event="normal", call=i, result=42, hash=h, phases=6)
        else:
            fields(r, event="trap", call=i, error="unreachable", type="*wasm.RuntimeError",
                   func=2, offset=offset, phases=0, hash=h)
        if diagnostic:
            fields(r, active_slots=0, backing_slots=len(r["slot_targets"]))
    phases = events(rows, "phase")
    require([(r["call"], r["phase"]) for r in phases] ==
            [(i, p) for i in (0, 513) for p in range(1, 7)], "nodes 回调序列")
    fields(one(rows, "rebuild"), initial_hash=123)
    if diagnostic:
        require(all(r["live"] == 2 for r in phases if r["phase"] <= 4), "nodes 保活")
        releases(rows, ["normal-0", "normal-513"], 0)
        window = one(rows, "trap-window")
        fields(window, distinct_cycles=512, peak_backing_slots=max(r["backing_slots"] for r in calls[1:-1]))
        lifetime(window["weak_before_then_after_gc"], 1024, initial=True)
        dispatch(rows, {"probe": len(calls)})


def check_dense(rows, diagnostic):
    q = one(rows, "overlap")
    inside = [w for w in q["windows"] if q["start_ns"] < w["RequestNS"] < w["DoneNS"] < q["end_ns"]]
    require(len(inside) == q["inside"] > 0, "dense GC 重叠")
    n, seed = 500000, 23
    value = n * (2 * seed + n) & MASK
    fields(one(rows, "dense"), n=n, seed=seed, result=value, want=value,
           allocs=2 * (n + 1), last=2 * (seed + n) - 1, other=1803)
    fields(one(rows, "null"), error="dereferencing a null pointer", func=4, offset=289)
    if diagnostic:
        cleared = [w["DoneNS"] for w in inside if w["PriorLive"] == 0]
        require(cleared and cleared[0] == q["prior_cleared_inside_ns"], "dense 调用内旧环释放")
        releases(rows, ["overwritten", "host-slot-cleared", "peer-released"], 2)
        fields(one(rows, "hold-one"), guest_roots=0, weak_live=2, other_live=2)
        dispatch(rows, dict(churn=4, allocs=4, peek=7, release=2, nullread=1))


def check_direct(rows, case, diagnostic, reference):
    fields(rows[-1], event="end", status="checked")
    final = events(rows, "sample")[-1]
    fields(final, stage="closed", jit_available=True)
    st = final["stats"]
    if rows[0]["mode"] == "J-I":
        require(st["Interpreted"] > 0 and st["Compiled"] == st["Optimized"] == 0, "J-I 计数器")
    else:
        require(st["Compiled"] > 0 and st["Interpreted"] == 0 and not st["Refused"], "J-C 计数器")
    require(st["OSR"] == st["InstrExits"] == 0, "默认配置意外混合执行")
    if case in ("original", "trap"):
        check_books(rows, case == "trap", diagnostic, reference)
    elif case in ("nodes", "explicit"):
        check_nodes(rows, 167 if case == "nodes" else 169, diagnostic)
    elif case in ("dense", "pressure"):
        check_dense(rows, diagnostic)
    elif case == "startfail":
        errors = events(rows, "start-rejected")
        require(len(errors) == 2, "start 失败重试")
        for i, r in enumerate(errors):
            fields(r, attempt=i, error="unreachable", func=0, offset=46)
        if diagnostic:
            releases(rows, ["failed-start", "failed-start"], 0)
            dispatch(rows, {}, starts=2)


def direct_controls(case, rows, check):
    if case == "original":
        work = str(one(rows, "exports")["functions"]["work"])
        missing = [dict(r, entries={k: v for k, v in r["entries"].items() if k != work})
                   if r["event"] == "sample" else r for r in rows]
        must_reject(check, missing, "work 分派")
        must_reject(check, [r for r in rows if r["event"] != "book"], "book")
    elif case == "trap":
        wrong = [dict(r, error="unreachable") if r["event"] == "bounds" else r for r in rows]
        must_reject(check, wrong, "bounds #0 error")
        must_reject(check, [r for r in rows if r["event"] != "recovery"], "recovery")
    else:
        must_reject(check, [r for r in rows if r["event"] != "release"], "release")


def audit_direct(folder, reference):
    inputs = json.loads((folder / "inputs.json").read_bytes())
    require(not json.loads((folder / "failures.json").read_bytes()), "direct 驱动记录了失败")
    commands = {r["log"]: r for r in read(folder / "commands.jsonl") if r["log"]}
    cases = ("original", "trap", "nodes", "explicit", "dense", "pressure", "startfail")
    for build in ("plain", "diag"):
        for mode in ("J-I", "J-C"):
            for case in cases:
                log = f"raw/{build}-{mode}-{case}.jsonl.gz"
                try:
                    cmd = commands[log]
                    require(cmd["rc"] == 0 and cmd["env"].get("GOGC") == ("10" if case == "pressure" else None),
                            "宿主退出状态或 GC 配置")
                    rows = read(folder / log)
                    diagnostic = build == "diag"
                    fields(rows[0], event="begin", mode=mode, diagnostic=diagnostic, object_limit=0,
                           code_limit=0, wasm_jit="", exits="", **inputs["dense" if case == "pressure" else case])
                    check_direct(rows, case, diagnostic, reference)
                    if diagnostic:
                        direct_controls(case, rows, lambda data: check_direct(data, case, True, reference))
                except (ValueError, KeyError, IndexError, TypeError) as exc:
                    raise AuditError(f"{log} {exc}") from exc
    print("P15-J 补充复核通过，两种构建和模式共 28 份日志，分派、恢复与释放负对照均检出")


def check_probes(rows, bindings=False):
    # Results are emitted on return. Both inner calls finish before outer call 515.
    order = list(range(10)) if bindings else [*range(515), 516, 517, 515, 518, 519]
    require([r["case"] for r in events(rows, "probe")] == order, "probe 调用顺序")
    hashes = {}
    callbacks = 0
    prefix = "new put new put link"
    for r in rows:
        event = r["event"]
        if event == "instantiate":
            require(r["instance"] not in hashes, "实例重建前未关闭")
            hashes[r["instance"]] = 123
        elif event == "close":
            del hashes[r["instance"]]
        elif event == "nested":
            fields(r, outer="left", inner="right", outer_hash=hashes["left"], inner_hash=hashes["right"])
        elif event == "isolation":
            fields(r, **hashes, callbacks=callbacks, reuse=True)
        elif event == "probe":
            i = r["case"]
            name = "live" if bindings else "right" if i in (514, 516, 517, 519) else "left"
            fields(r, instance=name, allocations=2, peak=2, roots_after=0)
            if not bindings and (1 <= i <= 512 or i == 516):
                fields(r, args=[5, 1], ops=prefix, roots_at_return=2)
                require(not r["phases"] and not r["result"] and
                        r["error"].partition("\n")[0] == "wasm error: unreachable", f"probe #{i} trap")
            else:
                hashes[name] = step(3 * 4096, hashes[name])
                fields(r, args=[4096, 0], ops=prefix + " put next put put value next value put",
                       phases=[1, 2, 3, 4, 5, 6], phase_after_ops=[6, 6, 9, 9, 13, 13],
                       phase_roots=[1, 1, 1, 1, 0, 0], result=[42], error="", roots_at_return=0)
                require(len(r["weak_live"]) == 6 and r["weak_live"][:4] == [2] * 4,
                        f"probe #{i} 弱引用保活")
            fields(r, hash=hashes[name], want_hash=hashes[name])
            callbacks += len(r["ops"].split()) + len(r["phases"] or [])
    require(not hashes, "probe 未关闭实例")
    if bindings:
        fields(one(rows, "bindings"), live_calls=len(order), callbacks=callbacks)
    else:
        fields(one(rows, "sequence"), calls=514, traps=512, callbacks=2 * 19 + 512 * 5)
        one(rows, "nested")
        fields(one(rows, "isolation"), callbacks=callbacks)


def check_bindings(rows):
    check_probes(rows, bindings=True)
    preflight = events(rows, "negative")
    links = events(rows, "link-control")
    controls = ["missing", "module", "name", "params", "results", "version", "swap"]
    require([r["control"] for r in preflight] == controls, "绑定预检反例集合")
    require([r["control"] for r in links] == [c for c in controls if c != "version"], "链接反例集合")
    for r in preflight:
        fields(r, callbacks=0, old_callbacks=0)
        require(r["error"] not in ("", "<nil>"), f"{r['control']} 绑定未拒绝")
    for r in links:
        swap = r["control"] == "swap"
        fields(r, linked=swap, callbacks=0)
        require(bool(r["error"]) and (r["error"] == "<nil>") == swap, f"{r['control']} 链接结果")
    misbound = one(rows, "swap-control")
    fields(misbound, ops="new put new put link put value put".split(), roots_at_return=1, roots_after=0)
    require(misbound["error"].startswith("invalid slot assignment 17 to 2"), "错绑未在实际 helper 检出")
    require([r["module"] for r in events(rows, "host") if not r["registered"]] == ["env", "heap"],
            "重复注册拒绝记录")


def check_roundtrip(rows):
    pairs = events(rows, "exchange")
    callbacks = events(rows, "callback")
    require([r["instance"] for r in pairs] == ["inner", "outer"] and len(callbacks) == 2,
            "双向调用实例顺序")
    for call, cb in zip(pairs, callbacks):
        x, y = call["args"]
        params = [(x + 3) & MASK, (y + 5) & ((1 << 64) - 1)]
        result = [params[1] ^ 0x61bf142c839da075, params[0] ^ 0xa50319c7]
        fields(cb, instance=call["instance"], params=params, results=result)
        require(cb["gc_after"] >= cb["gc_before"] + 2, "双向调用 GC 轮数")
        want = [(result[0] + 7) & ((1 << 64) - 1), (result[1] + 11) & MASK]
        fields(call, decoded=want, want=want, callbacks=1, root_cleared=True)
        u64, i32_slot = call["result"]
        require([u64, i32_slot & MASK] == want, "双向调用返回位宽")
    inner, outer = callbacks
    require(outer["gc_before"] < inner["gc_before"] < inner["gc_after"] < outer["gc_after"],
            "外层 GC 窗口未覆盖内层回调")


def check_linear(rows, reference):
    left, right = business(events(rows, "business-call"), reference)
    require([(r["stage"], r["instance"], r["values"]) for r in events(rows, "cells")] == [
        ("before-close", "left", left), ("before-close", "right", right),
        ("fresh", "left", [0] * 32), ("after-write", "left", [7] + [0] * 31),
        ("after-rebuild", "right", right)], "W-C 关闭重建或存量单元不符")
    require(Counter(r["export"] for r in events(rows, "dispatcher")) == dict.fromkeys(BUSINESS, 3),
            "W-C 导出分派缺失")
    if rows[0]["task"] == "dispatch":
        require({20, 21, 22, 23} <= {r["index"] for r in events(rows, "listener")}, "W-C listener")


def audit_smoke(folder, reference):
    inputs = json.loads((folder / "inputs.json").read_bytes())
    require(not json.loads((folder / "problems.json").read_bytes()), "smoke 驱动记录了失败")
    trials = read(folder / "trials.jsonl")
    expected = [("W-C", "business", 0), ("W-C", "business", 256), ("W-C", "dispatch", 0)]
    expected += [(m, t, 0) for m in ("L-I", "L-C", "L-Q") for t in ("probe", "bindings", "roundtrip")]
    engines = {"W-C": "*wazevo.callEngine", "L-C": "*wazevo.callEngine",
               "L-I": "*interpreter.callEngine", "L-Q": "*wasm.function"}
    wazevo = ("wazevo.(*callEngine).callWithStack",)
    frames = {"W-C": wazevo, "L-C": wazevo, "L-I": ("interpreter.(*callEngine).callGoFunc",),
              "L-Q": ("rt.Xhostcall", "rt.Yhostcall", "module.ssa.", "qbe.(*Function).CallABI0")}
    for mode, task, pages in expected:
        trials_for_task = [t for t in trials if (t["mode"], t["task"], t["pages"]) == (mode, task, pages)]
        require(len(trials_for_task) == 1, f"{mode} {task} {pages} 试验记录缺失或重复")
        trial = trials_for_task[0]
        try:
            require(trial["status"] == 0, "宿主退出状态")
            rows = read(folder / trial["stdout"])
            file = "limit.wasm" if mode == "W-C" else "exchange.wasm" if task == "roundtrip" else "lowered.wasm"
            fields(rows[0], event="input", mode=mode, task=task, limit_pages=pages, file=file, **inputs[file])
            fields(rows[-1], event="closed", runtime=True, compiled=True)
            require({r["type"] for r in events(rows, "dispatcher")} == {engines[mode]}, "分派引擎")
            if mode != "W-C" or task == "dispatch":
                stack = one(rows, "stack")
                fields(stack, mode=mode, error="<nil>")
                require(all(frame in stack["stack"] for frame in frames[mode]), "缺少实际后端调用栈")
            if task == "probe":
                check_probes(rows)
                leaked = [dict(r, roots_after=1) if r.get("case") == 516 else r for r in rows]
                must_reject(check_probes, leaked, "probe #516 roots_after")
            elif task == "bindings":
                check_bindings(rows)
            elif task == "roundtrip":
                check_roundtrip(rows)
            else:
                check_linear(rows, reference)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise AuditError(f"{trial['stdout']} {exc}") from exc
    print("P16 补充复核通过，3 份 W-C 业务日志与 9 份 L 调用边界日志，嵌套 trap 漏清负对照均检出")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--direct", type=Path, help="P15-J records 目录")
    parser.add_argument("--smoke", type=Path, help="P16 records 目录")
    args = parser.parse_args()
    if args.direct is None and args.smoke is None:
        args.direct, args.smoke = ROOT / "direct/records", ROOT / "smoke/records"
    reference = {}
    try:
        if args.direct is not None:
            audit_direct(args.direct, reference)
        if args.smoke is not None:
            audit_smoke(args.smoke, reference)
    except (OSError, ValueError, KeyError, IndexError, TypeError, EOFError) as exc:
        sys.exit(f"复核失败，{exc}")


if __name__ == "__main__":
    main()
