"""Rejection controls. V8 validates in a separate process, never instantiates them."""

from build import blob, body, export, h, magic, sec, sig, u


def cases():
    i32 = h("7f")
    void = sig(b"", b"")
    int_fn = sig(b"", i32)

    def fn(code, ty=int_fn):
        return magic + sec(1, ty) + sec(3, u(0)) + sec(10, body(h(code)))

    def imported(mod, name):
        return magic + sec(1, void) + sec(2, blob(mod) + blob(name) + h("00 00"))

    return {
        "ok": {
            "equiv-ref": magic + h("01 05 02 5f 00 5f 00 06 07 01 63 01 00 d0 00 0b"),
            "equiv-rec": magic
            + h("0110035f016300004e015f01630100600000030201020a0e010c00d000fb0000fb0201001a0b"),
            "equiv-object": magic
            + h("010d035f017f005f017f006000017f030201020a0d010b004103fb0000fb0201000b"),
            "equiv-arr": magic
            + h("010b035e7f015e7f016000017f030201020a10010e0041034101fb06004100fb0b010b"),
            "padded-index": fn("02 80 00 0b", void),
            "empty": magic,
            "empty-sections": magic + b"".join(sec(i) for i in [1, 2, 3, 4, 5, 6, 7, 9, 12, 10, 11]),
            "custom": magic + h("00 03 01 78 00") + sec(1, int_fn) + h("00 01 00"),
            "padded-count": magic + h("01 05 80 80 80 80 00"),
            "min-i32": fn("41 80 80 80 80 78"),
            "max-i32": fn("41 ff ff ff ff 07"),
            "nonminimal": fn("41 ff ff ff ff 7f"),
            "min-i64": fn("42 80 80 80 80 80 80 80 80 80 7f", sig(b"", h("7e"))),
            "max-i64": fn("42 ff ff ff ff ff ff ff ff ff 00", sig(b"", h("7e"))),
            "branch-value": fn("02 7f 41 01 0c 00 0b"),
            "empty-locals": fn("01", void),
        },
        "malformed": {
            "ref-unknown": magic + sec(1, sig((h("63 7f"),), ())),
            "global-packed": magic + sec(6, h("78 00 41 01 0b")),
            "block-packed": fn("02 78 0b 41 00"),
            "bad-heap-minus": fn("d0 40 1a 41 00"),
            "pad-block": fn("02 ff 7f 41 00 0b"),
            "pad-i64-block": fn("02 fe 7f 42 00 0b", sig(b"", h("7e"))),
            "bad-heap": fn("d0 7f 1a", void),
            "i8-parameter": magic + h("01 05 01 60 01 78 00"),
            "too-short": magic[:7],
            "section-length": magic + h("01 04 00"),
            "section-order": magic + sec(3) + sec(1),
            "data-count-order": magic + sec(10) + sec(12),
            "duplicate": magic + sec(1) + sec(1),
            "unsigned-overflow": magic + h("01 80 80 80 80 10"),
            "overlong": magic + h("01 06 80 80 80 80 80 00"),
            "signed-overflow": fn("41 80 80 80 80 08"),
            "signed-underflow": fn("41 ff ff ff ff 77"),
            "truncated-code": fn("41 01")[:-1],
            "count-mismatch": magic + sec(1, int_fn) + sec(3, u(0)),
            "bad-custom-name": magic + h("00 02 01 ff"),
            "bad-opcode": fn("ff"),
        },
        "invalid": {
            "distinct-mutable": magic
            + h("010d035f017f005f017f016000017f030201020a0d010b004103fb0000fb0201000b"),
            "forward-ref": magic + sec(1, h("5f 01 63 01 00"), h("5f 00")),
            "function-index": fn("10 02"),
            "local-index": fn("20 01"),
            "global-index": fn("23 01"),
            "type-index": magic + sec(1, void) + sec(3, u(1)) + sec(10, body(b"")),
            "export-index": magic + sec(7, export("no", 1)),
            "wrong-start": magic
            + sec(1, int_fn)
            + sec(3, u(0))
            + h("08 01 00")
            + sec(10, body(h("41 01"))),
            "branch-arity": fn("02 7f 0c 00 0b"),
            "branch-type": fn("02 7f 42 01 0c 00 0b"),
            "branch-depth": fn("0c 09"),
            "no-else": fn("41 01 04 7f 41 01 0b"),
            "missing-memory": fn("41 00 28 02 00"),
            "fake-handle": magic
            + sec(1, h("5f 01 7f 00"), int_fn)
            + sec(3, u(1))
            + sec(10, body(h("41 01 fb 02 00 00"))),
            "immutable": magic
            + sec(1, h("5f 01 7f 00"), void)
            + sec(3, u(1))
            + sec(10, body(h("d0 00 41 01 fb 05 00 00"))),
            "bad-field": magic
            + sec(1, h("5f 01 7f 00"), int_fn)
            + sec(3, u(1))
            + sec(10, body(h("d0 00 fb 02 00 01"))),
        },
        "unsupported": {
            "abstract-heap": fn("d0 6e 1a", void),
            "multi-memory-encoding": magic
            + sec(1, int_fn)
            + sec(3, u(0))
            + sec(5, h("00 01"))
            + sec(10, body(h("41 00 28 42 00 00"))),
            "reexport-env": magic
            + sec(1, sig(h("7f"), b""))
            + sec(2, blob(b"env") + blob(b"phase") + h("00 00"))
            + sec(7, export("test", 0)),
            "namespace": imported(b"__gc_lab", b"copy"),
            "user-import": imported(b"external", b"x"),
            "f32": magic + sec(1, sig(h("7d"), b"")),
            "array-i64": magic + sec(1, h("5e 7e 01")),
            "multi-rec": magic + sec(1, h("4e 02 5f 00 5f 00")),
            "data": magic + h("0c 01 01") + sec(11, h("01 00")),
            "multi-result": magic + sec(1, sig(b"", h("7f 7f"))),
            "export-ref": magic
            + sec(1, h("5f 01 7f 00"), sig(b"", (h("63 00"),)))
            + sec(3, u(1))
            + sec(7, export("ref", 0))
            + sec(10, body(h("d0 00"))),
        },
    }


if __name__ == "__main__":
    import json

    print(
        json.dumps(
            {
                key: {"class": category, "hex": data.hex()}
                for category, group in cases().items()
                for key, data in group.items()
            },
            sort_keys=True,
        )
    )
