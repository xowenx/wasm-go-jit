"""Validate post-return counts independently of weak liveness, in three adapters."""

from control import append, read, run, write_rows
from products import LOWER, facts, shared


def plan(extended=True):
    for mode, size in zip(LOWER, (1_600_000, 5_000_000, 80_000_000), strict=True):
        for name in ("nodes", "explicit"):
            yield mode, "lifetime", name, ["normal"]
            yield mode, "lifetime", name, ["leak"]
            yield mode, "nest", name, []
        yield mode, "initfail", "startfail", []
        yield mode, "retain", "dense", []
        yield mode, "quota", "small", []
        yield mode, "cancelroot", "nodes", []
        for _ in range(3):
            yield mode, "drop", "spin", [size]
        if extended:
            for name, kind in (
                ("dirty", "dirty"),
                ("owned", "global"),
                ("owned", "pre"),
                ("slot", "sole"),
                ("branch", "sole"),
                ("paddedsize", "memory"),
                ("paddedgrow", "memory"),
                ("startphase", "startup"),
            ):
                yield mode, "edge", name, [kind]
            for name in ("startphase", "nodes"):
                yield mode, "absent", name, []


def validate(r):
    g = r["raw"]
    if r["action"] == "absent":
        assert g["rejection"] == "missing env.phase receiver" and g["callbacks_before_start"] == 0
        return "", "rejected before registration"
    if r["action"] == "edge" and r["args"] == ["memory"]:
        assert g["value"] == 1
        return "", "memory index zero recoded"
    totals = g["root_summary"]["counts"]
    assert totals["After"] == 0 and totals["Closed"] >= 1
    action = r["action"]
    obs = []
    flag = ""
    if action == "lifetime":
        leak = r["args"] == ["leak"]
        assert [x["phase"] for x in g["phases"]] == list(range(1, 7)) * (1 if leak else 2)
        for x in g["phases"]:
            assert x["roots"] == (x["phase"] <= 4) + int(leak)
            if x["roots"]:
                assert x["ring"] and min(x["weak"]) == 2
            else:
                obs.append(x["weak"][-1])
        if leak:
            assert g["negative_error"] == "unreleased handle on normal return"
            flag = "missed drop detected"
            obs.append(g["after_leak_cleanup"][-1])
        else:
            assert (totals["Allocations"], totals["Frames"], totals["Errors"]) == (1028, 515, 512)
            for n, x in zip(range(1, 513), g["traps"], strict=True):
                assert (x["n"], x["before"], x["after"], x["hash"]) == (n, 2, 0, 1295462523)
                assert "unreachable" in x["error"]
            obs.extend([g["after_traps"][-1], g["after_close"][-1]])
    elif action == "nest":
        assert "unreachable" in g["nested_trap"] and g["nested_callbacks"] > 0
        assert totals["Closed"] == 3 and totals["Errors"] == 1
        assert len(g["rejections"]) == 7 and all(g["rejections"])
    elif action == "initfail":
        assert g["globals_before"] == [1, 1] and g["globals_after"] == [0, 0]
        assert len(g["attempts"]) == 2
        for x in g["attempts"]:
            assert x["unpublished"] and "unreachable" in x["error"]
            obs.append(x["weak"][-1])
    elif action == "retain":
        assert totals["Allocations"] == 24576 and "null" in g["null_error"]
        assert g["while_active"][-1] >= 2
        obs.extend([g[key][-1] for key in ("overwritten", "released", "closed")])
        obs.append(g["while_active"][-1] - 2)
    elif action == "quota":
        assert "allocation limit at source offset 43" in g["zero"] and g["one"] == 42
        assert totals["Allocations"] == 1
    elif action == "cancelroot":
        x = g["cancel"]
        assert x["at_request"] == 1 and x["closed"] and x["after"] == 0 and "cancel" in x["error"]
        assert not g["registered_after_close"] and g["rebuilt"]
        if g["registered_on_cancel"]:
            assert "already been instantiated" in g["before_explicit_close"]
            flag = "explicit Close required"
        if x["at_exit"] != 1:
            flag += " no live slot on exit"
        obs.append(g["after"][-1])
    elif action == "drop":
        w = g["window"]
        assert w["inside"] == (0 < w["drop"] < w["request"] <= w["done"] < w["phase3"] < w["return"])
        assert min(g["active"]) == 1
        obs.extend([w["alive_at_3"], w["weak"][-1], g["after"][-1]])
        if not w["inside"]:
            flag = "no in-call GC window"
    elif action == "edge":
        kind = r["args"][0]
        if kind == "dirty":
            assert g["at_error"] == {"roots": 1, "globals": 1} and "unreachable" in g["start_error"]
        elif kind == "pre":
            assert (
                g["closed_on_return"]
                and g["globals_on_return"] == 0
                and "cancel" in g["error_on_cancel"]
            )
        elif kind == "sole":
            assert [(q["id"], q["roots"], q["globals"]) for q in g["events"]] == [(1, 1, 0), (2, 0, 0)]
            assert min(g["events"][0]["weak"]) == 1
            obs.append(g["events"][1]["weak"][-1])
        elif kind == "global":
            assert g["while_open"][-1] >= 1
            obs.append(g["while_open"][-1] - 1)
        elif kind == "startup":
            assert g["events"][0]["id"] == 1
        else:
            raise ValueError(kind)
        obs.append(g["after"][-1])
    else:
        raise ValueError(action)
    evidence = (
        ("unconfirmed" if any(obs) or flag == "no in-call GC window" else "observed") if obs else ""
    )
    return evidence, flag


def summarize(out, products, extended=True):
    results = []
    for item, r in zip(plan(extended), read(out / "events.jsonl"), strict=True):
        mode, action, name, args = item
        assert (r["mode"], r["action"], r["case"], r["args"]) == item
        g = r["raw"]
        evidence, flag = "", ""
        if g["status"] == "PASS":
            if r["action"] == "absent":
                assert g["output_sha256"] == products[name]["OutputSHA"] and g["shared"]
            else:
                shared(r, products)
            evidence, flag = validate(r)
        counts = g.get("root_summary", {}).get("counts", {})
        results.append(
            dict(
                mode=mode,
                action=action,
                source=name,
                arg=args[0] if args else "",
                status=g["status"],
                frames=counts.get("Frames", ""),
                allocations=counts.get("Allocations", ""),
                peak=counts.get("Peak", ""),
                pre_cleanup_on_error=counts.get("AtError", ""),
                after=counts.get("After", ""),
                closed=counts.get("Closed", ""),
                weak=evidence,
                note=flag,
                error=g.get("error", ""),
            )
        )
    return results


def measure(work, out, p18):
    out.mkdir(parents=True)
    for mode, action, name, args in plan():
        r = run(work, mode, action, name, *args, diagnostic=True)
        append(out / "events.jsonl", r)
        if r["raw"]["status"] != "PASS":
            print(mode, action, name, r["raw"].get("error", "")[:200])
    results = summarize(out, facts(p18))
    write_rows(out / "roots.csv", results)
    print(
        "P19",
        len(results),
        "records, failures",
        sum(r["status"] != "PASS" for r in results),
        "weak unconfirmed",
        sum(r["weak"] == "unconfirmed" for r in results),
        flush=True,
    )
