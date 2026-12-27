"""Small independent Wasm test inputs. No WAT canonicalization of measured sources."""

from pathlib import Path

here = Path(__file__).resolve().parent
magic = b"\0asm\1\0\0\0"


def u(n):
    assert 0 <= n < 1 << 32
    return bytes([n]) if n < 128 else bytes([128 | (n & 127)]) + u(n >> 7)


def s(n):
    if -64 <= n < 64:
        return bytes([n & 127])
    return bytes([128 | (n & 127)]) + s(n >> 7)


def blob(data):
    return u(len(data)) + data


def items(*rows):
    return u(len(rows)) + b"".join(rows)


def sec(num, *rows):
    return u(num) + blob(items(*rows))


def export(name, i, kind=0):
    return blob(name.encode()) + u(kind) + u(i)


def body(code, *locals_):
    return blob(items(*locals_) + code + b"\x0b")


def sig(params, result):
    def vector(values):
        if isinstance(values, bytes):
            if any(v not in (0x7C, 0x7D, 0x7E, 0x7F) for v in values):
                raise ValueError("pass references as a tuple of complete value types")
            return blob(values)
        return items(*values)

    return b"\x60" + vector(params) + vector(result)


def h(raw):
    return bytes.fromhex(raw)


def dense():
    # type 0 = rec {struct{value: i32, next: mut ref null 0}}
    types = sec(
        1, h("4e 01 5f 02 7f 00 63 00 01"), sig(h("7f 7f"), h("7f")), sig(b"", h("7f")), sig(b"", b"")
    )
    funcs = sec(3, *(u(i) for i in [1, 2, 2, 3, 2]))
    globs = sec(6, h("63 00 01 d0 00 0b"), h("7f 01 41 00 0b"))
    names = ["churn", "peek", "allocs", "release", "nullread"]
    exports = sec(7, *(export(name, i) for i, name in enumerate(names)))
    # locals 0 n, 1 seed, 2 i, 3 sum, 4 A, 5 B. Only the final B is rooted globally.
    churn = b"".join(
        [
            h("02 40 03 40 20 02 20 00 4f 0d 01"),  # exit if i >= n (u32)
            h("20 01 20 02 6a d0 00 fb 00 00 21 04"),  # A = new(seed+i, null)
            h("20 01 20 02 6a 41 01 6a 20 04 fb 00 00 21 05"),  # B = new(seed+i+1,A)
            h("20 04 20 05 fb 05 00 01"),  # A.next = B
            h("20 04 fb 02 00 01 20 05 d3 45 04 40 00 0b"),  # require A.next == B
            h("20 05 fb 02 00 01 20 04 d3 45 04 40 00 0b"),  # require B.next == A
            h("20 05 24 00 23 01 41 02 6a 24 01"),
            h("d0 00 21 04 d0 00 21 05"),
            h("20 03 23 00 fb 02 00 00 6a 23 00 fb 02 00 01 fb 02 00 00 6a 21 03"),
            h("20 02 41 01 6a 21 02 0c 00 0b 0b 20 03"),
        ]
    )
    peek = h("23 00 d1 04 7f 41 7f 05 23 00 fb 02 00 00 23 00 fb 02 00 01 fb 02 00 00 6a 0b")
    code = sec(
        10,
        body(churn, h("02 7f"), h("02 63 00")),
        body(peek),
        body(h("23 01")),
        body(h("d0 00 24 00")),
        body(h("23 00 fb 02 00 00")),
    )
    return magic + types + funcs + globs + exports + code


def handoff():
    # idref returns a borrowed parameter through a local alias. The caller
    # keeps the returned object, mutates its field, then tests identity.
    node = h("4e 01 5f 01 7f 01")
    typed = sec(
        1,
        node,
        sig((h("63 00"),), (h("63 00"),)),
        sig(h("7f"), h("7f")),
        sig(b"", h("7f")),
        sig(b"", b""),
    )
    funcs = sec(3, u(1), u(2), u(3), u(4))
    globals_ = sec(6, h("63 00 01 d0 00 0b"))
    exports = sec(7, export("roundtrip", 1), export("read", 2), export("write_trap", 3))
    code = sec(
        10,
        body(h("20 00 21 01 d0 00 21 00 20 01"), h("01 63 00")),
        body(
            h(
                "20 00 fb 00 00 22 01 10 00 24 00 20 01 23 00 d3 45 04 40 00 0b "
                "20 01 20 00 41 01 6a fb 05 00 00 23 00 fb 02 00 00"
            ),
            h("01 63 00"),
        ),
        body(h("23 00 fb 02 00 00")),
        body(h("23 00 41 33 fb 05 00 00 00")),
    )
    return magic + typed + funcs + globals_ + exports + code


def numeric():
    # The loop carries the running value as its block parameter and returns it.
    # The i32 store and load cover the memory path, including an OOB on bad p.
    types = sec(1, sig(h("7f"), h("7f")), sig(h("7f 7f 7f"), h("7f")))
    code = h("20 00 20 01 03 00 41 01 6a 20 02 41 01 6b 22 02 0d 00 0b 36 02 00 20 00 28 02 00")
    return (
        magic
        + types
        + sec(3, u(1))
        + sec(5, h("01 01 02"))
        + sec(7, export("carry", 0))
        + sec(10, body(code))
    )


def ping():
    types = sec(1, sig(h("7f"), b""), sig(h("7f"), h("7f")))
    imports = sec(2, blob(b"env") + blob(b"phase") + h("00 00"))
    code = h("03 40 20 00 10 00 20 00 41 01 6b 22 00 0d 00 0b 20 00")
    return magic + types + imports + sec(3, u(1)) + sec(7, export("ping", 1)) + sec(10, body(code))


def spin_drop():
    # Publish a root, observe it in phase 1, drop it and burn CPU in the
    # *same* call before phase 3. The outer observer requests GC in the gap.
    ty = sec(1, h("5f 01 7f 00"), sig(h("7f"), b""), sig(h("7f"), h("7f")))
    im = sec(2, blob(b"env") + blob(b"phase") + h("00 01"))
    code = h(
        "41 2a fb 00 00 21 01 41 01 10 00 20 01 fb 02 00 00 21 02 d0 00 21 01 "
        "41 02 10 00 03 40 20 00 41 01 6b 22 00 0d 00 0b 41 03 10 00 20 02"
    )
    return (
        magic
        + ty
        + im
        + sec(3, u(2))
        + sec(7, export("spin", 1))
        + sec(10, body(code, h("01 63 00"), h("01 7f")))
    )


# Independent review witnesses. These exercise ownership across real
# operand-stack returns and a failed start with both a live local and global.
def edge(name):
    phase, void, one = sig(h("7f"), b""), sig(b"", b""), sig(b"", h("7f"))
    node = h("5f 01 7f 01")
    im = sec(2, blob(b"env") + blob(b"phase") + h("00 00"))
    if name in ("owned", "dirty"):
        types = sec(1, phase, void, node, one)
        glob = sec(6, h("63 02 01 d0 02 0b"))
        create = h("41 15 fb 00 02 24 00")
        extra = h("41 2a fb 00 02 21 00 00") if name == "dirty" else b""
        work = h("41 2a fb 00 02 21 00 41 01 10 00 41 02 10 00 20 00 fb 02 02 00")
        return (
            magic
            + types
            + im
            + sec(3, u(1), u(3))
            + glob
            + sec(7, export("test", 2))
            + h("08 01 01")
            + sec(10, body(create + extra, h("01 63 02")), body(work, h("01 63 02")))
        )
    if name in ("slot", "branch"):
        ref = (h("64 01"),)
        types = sec(1, phase, node, sig(ref if name == "slot" else b"", ref), one)
        callee = body(h("20 00 0f") if name == "slot" else h("41 2a fb 00 01 41 01 0d 00"))
        construct = h("41 2a fb 00 01") if name == "slot" else b""
        caller = body(construct + h("10 01 41 01 10 00 fb 02 01 00 41 02 10 00"))
        return (
            magic
            + types
            + im
            + sec(3, u(2), u(3))
            + sec(7, export("test", 2))
            + sec(10, callee, caller)
        )
    if name == "startphase":
        return (
            magic
            + sec(1, phase, void, h("5f 00"))
            + im
            + sec(3, u(1))
            + h("08 01 01")
            + sec(10, body(h("fb 00 02 1a 41 01 10 00")))
        )
    if name in ("paddedgrow", "paddedsize"):
        code = h("3f 80 00" if name == "paddedsize" else "41 00 40 80 00")
        return (
            magic
            + sec(1, one)
            + sec(3, u(0))
            + sec(5, h("00 01"))
            + sec(7, export("test", 0))
            + sec(10, body(code))
        )
    raise ValueError(name)


EDGES = ["owned", "dirty", "slot", "branch", "startphase", "paddedgrow", "paddedsize"]

BUILDERS = {"dense": dense, "handoff": handoff, "numeric": numeric, "ping": ping, "spin": spin_drop}


BUILDERS.update({key: (lambda name=key: edge(name)) for key in EDGES})

if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--write", action="store_true", help="regenerate checked-in fixtures")
    opts = p.parse_args()
    for name, fn in BUILDERS.items():
        f = here / (name + ".wasm")
        if opts.write:
            f.write_bytes(fn())
        if f.read_bytes() != fn():
            raise SystemExit("binary mismatch: " + name)
        print(name, len(fn()))
