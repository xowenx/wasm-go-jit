"""Read just the P22 matching preconditions for the pinned corpus, not a Wasm validator."""

import argparse
import collections
import json
from pathlib import Path

from measure import HERE, LOCK, PROGRAMS, digest


class Reader:
    def __init__(self, blob):
        if blob[:8] != b"\0asm\1\0\0\0":
            raise ValueError("Wasm header")
        self.b = blob
        self.i = 8

    def byte(self):
        v = self.b[self.i]
        self.i += 1
        return v

    def leb(self):
        value = 0
        for shift in range(0, 70, 7):
            v = self.byte()
            value |= (v & 127) << shift
            if v < 128:
                return value
        raise ValueError("long LEB")

    def sections(self):
        while self.i < len(self.b):
            tag = self.byte()
            size = self.leb()
            end = self.i + size
            if end > len(self.b):
                raise ValueError("section length")
            yield tag, end
            self.i = end

    def value(self):
        tag = self.byte()
        return (tag, self.leb() if tag in (0x63, 0x64) else None)

    def declaration(self, types):
        kind = self.byte()
        if kind == 0x4E:
            for _ in range(self.leb()):
                self.declaration(types)
            return
        if kind in (0x4F, 0x50):
            for _ in range(self.leb()):
                self.leb()
            kind = self.byte()
        if kind == 0x60:
            for _ in range(2):
                for _ in range(self.leb()):
                    self.value()
            types.append((kind, []))
        elif kind in (0x5E, 0x5F):
            fields = [(self.value(), self.byte()) for _ in range(1 if kind == 0x5E else self.leb())]
            types.append((kind, fields))
        else:
            raise ValueError(f"type {kind:#x}")

    def instructions(self):
        size = self.leb()
        end = self.i + size
        for _ in range(self.leb()):
            self.leb()
            self.value()
        ops = []
        while self.i < end:
            at = self.i
            op = self.byte()
            n = 0
            if op == 0xFB:
                sub = self.leb()
                op = 0xFB00 + sub
                if sub in (0, 1, 6, 7, 11, 12, 13, 14, 16):
                    n = 1
                elif sub in (2, 3, 4, 5, 8, 9, 10, 17, 18, 19):
                    n = 2
                elif sub != 15:
                    raise ValueError(f"GC {sub} at {at}")
            elif op == 0xFC:
                sub = self.leb()
                n = {10: 2, 11: 1}[sub] if sub >= 8 else 0
            elif op in (
                2,
                3,
                4,
                12,
                13,
                16,
                18,
                20,
                21,
                32,
                33,
                34,
                35,
                36,
                37,
                38,
                63,
                64,
                65,
                66,
                208,
                210,
                213,
                214,
            ):
                n = 1
            elif op in (17, 19) or 40 <= op <= 62:
                n = 2
            elif op in (67, 68):
                self.i += 4 if op == 67 else 8
            elif op == 14:
                n = self.leb() + 1
            elif op not in (0, 1, 5, 11, 15, 26, 27, 209, 211, 212) and not 69 <= op <= 196:
                raise ValueError(f"opcode {op:#x} at {at}")
            ops.append((at, op, [self.leb() for _ in range(n)]))
        assert self.i == end
        return ops


def prefixes(p):
    r = Reader(p.read_bytes())
    types, offsets, fields, local = [], [], collections.Counter(), 0
    for sec, end in r.sections():
        if sec == 1:
            for _ in range(r.leb()):
                r.declaration(types)
            assert r.i == end
        if sec != 10:
            continue
        for _ in range(r.leb()):
            ops = r.instructions()
            for k, (_, op, args) in enumerate(ops):
                if op != 0xFB02:
                    continue
                ty, fld = args
                kind, fs = types[ty]
                assert kind == 0x5F
                code, idx = fs[fld][0]
                array = idx is not None and types[idx][0] == 0x5E
                elem = types[idx][1][0][0][0] if array else None
                if k and ops[k - 1][1] == 0x20 and elem == 0x7F:
                    local += 1
                if k >= 2 and ops[k - 2][1] == 0x23 and ops[k - 1][1] == 0xD4:
                    category = (
                        "i32_array"
                        if elem == 0x7F
                        else "ref_array"
                        if elem in (0x63, 0x64)
                        else "i32"
                        if code == 0x7F
                        else "other"
                    )
                    fields[category] += 1
                    if elem == 0x7F:
                        offsets.append(ops[k - 2][0])
        assert r.i == end
    return dict(
        sha256=digest(p),
        size=p.stat().st_size,
        global_prefix=fields,
        typed_offsets=offsets,
        local_i32_array=local,
    )


def identity(p):
    """Read start and export indices directly from the unmodified Wasm bytes."""
    r = Reader(p.read_bytes())
    out = dict(sha256=digest(p), size=p.stat().st_size, exports={})
    for tag, end in r.sections():
        if tag == 8:
            out["start"] = r.leb()
            assert r.i == end
        if tag == 7:
            for _ in range(r.leb()):
                n = r.leb()
                name = r.b[r.i : r.i + n].decode()
                r.i += n
                kind, idx = r.byte(), r.leb()
                if not kind:
                    out["exports"][name] = idx
            assert r.i == end
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", type=Path)
    parser.add_argument("build", type=Path)
    opts = parser.parse_args()
    ctl = HERE.parents[1] / "loader/next/artifacts/p14/original.wasm"
    assert digest(ctl) == "62654fabed8da8f73e235c2c20891a5f02e74ac496ebfb21a1988b5c7da30b7a"
    info = {"limits": prefixes(ctl)}
    for name in PROGRAMS:
        key = f"wasm-gc/{name}.wasm"
        assert digest(opts.inputs / key) == LOCK[key]
        info[name] = prefixes(opts.inputs / key)
    info["rules"] = identity(opts.build / "rules/wasm-gc/rules.wasm")
    print(json.dumps(info, indent=2))
