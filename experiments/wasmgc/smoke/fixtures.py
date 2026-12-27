"""Two small ordinary-Wasm controls, independent of the 322-byte fixture."""

HEADER = b"\0asm\x01\0\0\0"


def section(kind, body):
    # Every length in these controls fits a single unsigned LEB byte.
    if len(body) >= 128:
        raise ValueError("control section too long")
    return bytes([kind, len(body)]) + body


def code(body):
    return section(10, b"\x01" + bytes([len(body)]) + body)


def memory():
    # (memory (export "memory") 1) with no maximum. grow(n) returns the
    # previous page count or i32(-1), directly from memory.grow.
    return b"".join([
        HEADER,
        section(1, bytes.fromhex("01 60 01 7f 01 7f")),
        section(3, b"\x01\x00"),
        section(5, b"\x01\x00\x01"),
        section(7, b"\x02\x06memory\x02\x00\x04grow\x00\x00"),
        code(bytes.fromhex("00 20 00 40 00 0b")),
    ])


def exchange():
    # bridge.exchange and the guest export both take (i32, i64) and return
    # (i64, i32). Perturb both values on each side of the host call.
    return b"".join([
        HEADER,
        section(1, bytes.fromhex("01 60 02 7f 7e 02 7e 7f")),
        section(2, b"\x01\x06bridge\x08exchange\x00\x00"),
        section(3, b"\x01\x00"),
        section(7, b"\x01\x08exchange\x00\x01"),
        code(bytes.fromhex(
            "01 01 7f "          # local 2: i32
            "20 00 41 03 6a "    # x + 3
            "20 01 42 05 7c "    # y + 5
            "10 00 21 02 "       # call 0, save returned i32 in local 2
            "42 07 7c "          # returned i64 + 7
            "20 02 41 0b 6a 0b"  # returned i32 + 11
        )),
    ])


def wrap():
    # (func (export "wrap") (param i64) (result i32) local.get 0 i32.wrap_i64)
    return b"".join([
        HEADER,
        section(1, bytes.fromhex("01 60 01 7e 01 7f")),
        section(3, b"\x01\x00"),
        section(7, b"\x01\x04wrap\x00\x00"),
        code(bytes.fromhex("00 20 00 a7 0b")),
    ])


def inspect_memory(data):
    """Read the memory declaration from the pinned linear inputs, not their instances."""
    if not data.startswith(HEADER):
        raise ValueError("not a Wasm v1 binary")

    def u32(offset):
        value = 0
        for shift in range(0, 35, 7):
            if offset >= len(data):
                raise ValueError("truncated section")
            b = data[offset]
            value |= (b & 127) << shift
            offset += 1
            if b < 128 and value < 2**32:
                return value, offset
        raise ValueError("bad u32")

    offset = len(HEADER)
    while offset < len(data):
        kind = data[offset]
        size, start = u32(offset + 1)
        offset = start + size
        if offset > len(data):
            raise ValueError("section overrun")
        if kind == 5:
            count, cur = u32(start)
            flags, cur = u32(cur)
            minimum, cur = u32(cur)
            if (count, flags, minimum) != (1, 0, 1) or cur != offset:
                raise ValueError("expected one memory, min 1 page and no declared maximum")
            return {"section_payload_offset": start, "min": minimum, "max": None}
    raise ValueError("no memory section")
