"""Focused P20 invariants and two deliberately failing differential comparisons."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import model
import run
from plans import op, p14_actions, plans


def require(ok, reason):
    if not ok:
        raise AssertionError(reason)


def control(source, factory, actions):
    expected = dict(sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                    calls=model.simulate(factory, actions))
    raw = subprocess.check_output(["node", run.REPLAY, source],
                                  input=run.dump(actions).encode(), timeout=45)
    actual = json.loads(raw)
    run.check_v8(expected, actual)
    return expected, actual


def detect(label, expected, actual, ordinal):
    try:
        run.compare(expected, actual)
    except ValueError as error:
        diff = json.loads(str(error))
        require(diff["ordinal"] == ordinal, diff)
        print(run.dump(dict(test=label, first_difference=diff)))
        return
    raise AssertionError("missed " + label)


def verify(inputs):
    vectors = json.loads((inputs / "cases.json").read_bytes())
    specs = plans(vectors)
    books = {}
    for name in ("original", "trap", "renumber", "constant", "length"):
        factory, actions = specs[name]
        calls = books[name] = model.simulate(factory, actions)
        require(actions[:1602] == p14_actions(vectors), name)
        if name in ("original", "trap", "renumber"):
            run.check_p14(vectors, calls)
        rebuilt = actions.index(op(0, "@rebuild"))
        sweep = [op(i, "used", j) for j in range(32) for i in (0, 1)]
        require(actions[rebuilt-64:rebuilt] == actions[rebuilt+1:rebuilt+65] == sweep, name)
        for old, new in zip(calls[rebuilt-64:rebuilt], calls[rebuilt+1:rebuilt+65]):
            if old["instance"] == 1:
                require(old == new, (name, old, new))
            else:
                invalid = name == "length" and old["args"][0] >= 17
                require(new["result"] == ([-2] if invalid else [0]), (name, new))
    require([c["args"] for c in books["trap"] if c["trap"] == "bounds"] == [[32], [-1]],
            "unguarded bounds probes")
    for name, funcs in (("constant", {"work"}), ("length", {"reserve", "used"})):
        changed = {c["name"] for c, base in zip(books[name], books["original"]) if c != base}
        require(changed == funcs, (name, changed))
    vectors["cases"][0], vectors["cases"][1] = vectors["cases"][1], vectors["cases"][0]
    try:
        p14_actions(vectors)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted reordered P14 calls")

    for name in ("nodes", "explicit"):
        factory, actions = specs[name]
        expected, actual = control(inputs / f"{name}.wasm", factory, actions)
        calls = expected["calls"]
        for index, value in ((0, 1295462523), (513, -1100062597)):
            row = calls[index]
            require(row["result"] == [42] and row["phase"] == list(range(1, 7))
                    and row["globals"] == {"hash": value} and not row["trap"], row)
        for row in calls[1:513]:
            require(row["instance"] == 0 and row["args"] == [5, 1]
                    and row["trap"] == "unreachable" and not row["phase"] and not row["result"]
                    and row["globals"] == calls[0]["globals"], row)
        calls[513]["globals"]["hash"] ^= 1
        detect(name + "_wrong_hash", expected, actual, 514)

    # Omit only release, preserving the initial allocation and both reads in V8.
    # peek() collides with its null sentinel here. The next read must expose it.
    actions = [op(0, "churn", 1, model.MAX), op(0, "release"), op(0, "peek"), op(0, "nullread")]
    expected, _ = control(inputs / "dense.wasm", model.Dense, actions)
    del actions[1]
    del expected["calls"][1]
    _, actual = control(inputs / "dense.wasm", model.Dense, actions)
    require(expected["calls"][-1]["trap"] == "null"
            and actual["calls"][-1]["result"] == [model.MIN], "release control")
    detect("omitted_release", expected, actual, 3)
    print("P20 oracle checks passed")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python3 -B oracle/test_oracle.py INPUTS")
    verify(Path(sys.argv[1]))
