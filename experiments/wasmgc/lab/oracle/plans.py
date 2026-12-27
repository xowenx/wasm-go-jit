"""The only inputs to the V8 replay are original bytes and these actions."""

import hashlib
import json
from functools import partial

import model
from model import MAX, MIN


def op(i, name, *args):
    return {"instance": i, "name": name, "args": list(args)}


def p14_actions(vectors):
    actions = [op(row["instance"], row["name"], *row["args"]) for row in vectors["cases"]]
    # Pin only the invocations from P14 cases.py, independently of its answers.
    payload = json.dumps(actions, sort_keys=True, separators=(",", ":")).encode()
    if vectors["seed"] != 140127 or len(actions) != 1602 or hashlib.sha256(payload).hexdigest() != (
        "49fa0d844c889068c9eff7a86c602ed02fde385c06055de1de51f7db514161f4"
    ):
        raise ValueError("P14 seed, parameters or order changed")
    return actions


def book(p14, bounds=False):
    actions = p14.copy()
    for cell, invalid in enumerate([32, -1]):
        if bounds:
            actions.append(op(0, "trap_access", invalid))
        actions.extend([op(0, "used", cell), op(0, "reserve", cell, 1, MAX),
                        op(0, "used", cell), op(1, "used", cell)])
        if bounds:
            actions.append(op(0, "trap_access", cell))
    sweep = [op(i, "used", cell) for cell in range(32) for i in (0, 1)]
    return actions + sweep + [op(0, "@rebuild")] + sweep + [
        op(0, "reserve", 0, 5, 5), op(0, "used", 0), op(1, "used", 0),
    ]


def nodes():
    first = op(0, "probe", 4096, 0)
    return [first] + [op(0, "probe", 5, 1) for _ in range(512)] + [
        first, op(1, "probe", 7, 0), op(0, "probe", 0, 0), op(0, "probe", -1, 0),
        op(0, "probe", 17, 0), op(1, "probe", 5, 1), op(0, "@rebuild"),
        first, op(1, "probe", 17, 0),
    ]


def dense():
    def observe(i):
        return [op(i, name) for name in ("allocs", "peek", "nullread")]

    return [
        *observe(0), op(0, "churn", 0, 8), *observe(0),
        op(0, "churn", 4096, 17), *observe(0), *observe(1),
        op(1, "churn", 7, -23), *observe(1), *observe(0),
        op(0, "churn", 0, -1), *observe(0),
        # Overflow makes peek() return -1 even though nullread() must succeed.
        op(0, "churn", 1, MAX), *observe(0),
        op(0, "release"), *observe(0), *observe(1),
        op(0, "churn", 31, MIN), *observe(0),
        op(0, "@rebuild"), *observe(0), *observe(1), op(1, "release"), *observe(1),
    ]


def plans(vectors):
    p14 = p14_actions(vectors)
    return {
        "original": (model.Book, book(p14)),
        "trap": (model.Book, book(p14, bounds=True)),
        "constant": (partial(model.Book, factor=16807), book(p14)),
        "length": (partial(model.Book, length=17), book(p14)),
        "renumber": (model.Book, book(p14)),
        "nodes": (model.Nodes, nodes()),
        "explicit": (model.Nodes, nodes()),
        "dense": (model.Dense, dense()),
        "handoff": (model.Handoff, [
            op(0, "read"), op(0, "write_trap"), op(0, "roundtrip", 7), op(0, "read"),
            op(1, "read"), op(1, "roundtrip", -3), op(0, "write_trap"),
            op(0, "read"), op(1, "read"), op(0, "roundtrip", MAX), op(0, "read"),
            op(0, "@rebuild"), op(0, "read"), op(1, "read"), op(0, "roundtrip", 17),
        ]),
        "spin": (model.Spin, [op(0, "spin", 4096), op(1, "spin", 1),
                              op(0, "@rebuild"), op(0, "spin", 67), op(1, "spin", 13)]),
        "ping": (model.Ping, [op(0, "ping", 17), op(1, "ping", 1),
                              op(0, "@rebuild"), op(0, "ping", 7), op(1, "ping", 4)]),
        "objects": (model.Objects, [
            op(0, "check"), op(0, "fill", 4096, 1), op(0, "check"), op(1, "check"),
            op(1, "fill", 17, 1), op(0, "fill", 512, 0), op(0, "check"),
            op(0, "fill", 9, 1), op(0, "check"), op(1, "check"),
            op(0, "release"), op(0, "check"), op(1, "check"),
            op(0, "fill", 7, 1), op(0, "@rebuild"), op(0, "check"),
            op(1, "check"), op(1, "release"), op(1, "check"),
        ]),
        "small": (model.Small, [op(0, "one"), op(1, "one"), op(0, "@rebuild"),
                                op(0, "one"), op(1, "one")]),
        "cold": (model.Cold, [
            *(op(i, f"f{k}", MAX - k if i else MIN + k) for k in range(24) for i in (0, 1)),
            op(0, "@rebuild"), op(0, "f23", -1), op(1, "f0", 17),
        ]),
        "startfail": (model.StartFailure, [op(0, "@startfail"), op(1, "@startfail")]),
        "numeric": (model.Numeric, [
            op(0, "carry", 0, MAX, 1), op(1, "carry", 1, MIN, 11),
            op(0, "carry", 65532, -1, 4096), op(0, "carry", 65533, 7, 1),
            op(0, "carry", 65532, MAX, 2), op(0, "carry", -1, 7, 1),
            op(0, "carry", 1, 23, 17), op(0, "@rebuild"),
            op(0, "carry", 0, -3, 5), op(1, "carry", 3, -4, 5),
        ]),
    }
