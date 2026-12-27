"""A small WasmGC input for matched paths, non-matches and the existing sched driver."""

from fixtures.build import body, export, h, magic, s, sec, sig, u


def witness():
    # 0: () -> i32, 1: mutable i32 array, 2: struct with two nullable array fields.
    i, ii = h("7f"), h("7f 7f")
    types = sec(
        1, sig(b"", i), h("5e 7f 01"), h("5f 02 63 01 01 63 01 01"), sig(ii, i), sig(b"", b""), sig(i, i)
    )
    globals_ = sec(6, h("7f 01 41 00 0b"), h("63 02 01 d0 02 0b"))
    box = h("23 01 d4")
    a, b = (box + h("fb 02 02") + u(f) for f in (0, 1))
    get, store = h("fb 0b 01"), h("fb 0e 01")
    index, zero = h("20 00"), h("41 00")
    init = b"\x41" + s(1013904223)
    # The two fields alias. 'swap' replaces only field 1 and returns index 0.
    # 'during' must consume the old array even when no field references it any more.
    fs = {
        "reset": (4, body(init + h("41 02 fb 06 01 22 00 20 00 fb 00 02 24 01"), h("01 63 01"))),
        "swap": (0, body(h("23 00 41 01 6a 24 00") + box + h("23 00 41 01 fb 06 01 fb 05 02 01 41 00"))),
        "get": (5, body(b + index + get)),
        "other": (5, body(a + index + get)),
        "len": (0, body(b + h("fb 0f"))),
        "equal": (0, body(a + b + h("d3"))),
        "put": (3, body(b + index + h("20 01") + store + a + index + get)),
        "during": (0, body(b + h("10 01") + get)),
        "div": (0, body(b + h("41 01 41 00 6d") + get)),
        "clear": (4, body(box + h("d0 01 fb 05 02 01"))),
        "dropbox": (4, body(h("d0 02 24 01"))),
        # Same affine recurrence as lab/host/schedule.go.txt. The increment
        # comes from the GC array on every iteration, including GC stress.
        "work": (
            3,
            body(
                h("03 40 20 01 41")
                + s(1664525)
                + h("6c")
                + b
                + zero
                + get
                + h("6a 21 01 20 00 41 01 6b 22 00 0d 00 0b 20 01")
            ),
        ),
    }
    prefix = magic + types + sec(3, *(u(t) for t, _ in fs.values())) + globals_
    prefix += sec(7, *(export(name, n) for n, name in enumerate(fs))) + h("08 01 00")
    payload = b"".join(code for _, code in fs.values())
    raw = prefix + sec(10, *(code for _, code in fs.values()))
    pos = len(raw) - len(payload)
    offset = {}
    for name, (_, code) in fs.items():
        offset[name] = pos
        pos += len(code)

    def at(name, op):
        code = fs[name][1]
        return offset[name] + code.index(op)

    # Host receives only the stimulus. Expectations stay in the verifier.
    cases = [
        ("equal", [], [1]),
        ("get", [0], [1013904223]),
        ("put", [0, 77], [77]),
        ("other", [0], [77]),
        ("put", [2, 10], "bounds", at("put", store)),
        ("get", [-1], "bounds", at("get", get)),
        ("get", [0], [77]),
        ("during", [], [77]),
        ("equal", [], [0]),
        ("get", [0], [1]),
        ("during", [], [1]),
        ("get", [0], [2]),
        ("other", [0], [77]),
        ("len", [], [1]),
        ("div", [], "other"),
        ("clear", [], []),
        ("len", [], "null", at("len", h("fb 0f"))),
        ("get", [0], "null", at("get", get)),
        ("other", [0], [77]),
        ("dropbox", [], []),
        ("div", [], "null", at("div", h("d4"))),
        ("get", [0], "null", at("get", h("d4"))),
        ("reset", [], []),
        ("equal", [], [1]),
        ("len", [], [2]),
        ("get", [0], [1013904223]),
    ]
    return raw, cases
