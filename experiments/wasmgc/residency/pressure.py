"""A bounded, multi-unit diagnostic input built by extending ordinary Wasm.

The original functions and imports stay in place. The last function calls
every added arithmetic function. The extra export is checked by the host.
No compiler IR, entry addresses or assembly are produced here.
"""

FUNCTIONS = 640
ADDS = 400


def u32(v):
    if v < 0 or v >= 1 << 32:
        raise ValueError(v)
    b = bytearray()
    while v >= 128:
        b.append(128 | (v & 127))
        v >>= 7
    b.append(v)
    return bytes(b)


def read_u32(data, pos):
    x = 0
    for i in range(5):
        b = data[pos]
        pos += 1
        x |= (b & 127) << (7 * i)
        if b < 128 and x < 1 << 32:
            return x, pos
    raise ValueError("expected u32")


def sized(b):
    return u32(len(b)) + b


def extend(fixture, *, wrong_type=False):
    # Use the binary type vector, not normalized text numbering. Every
    # import in the locked P16 fixture is a function.
    pieces = {}
    pos = 8
    while pos < len(fixture):
        code = fixture[pos]
        n, pos = read_u32(fixture, pos + 1)
        end = pos + n
        if end > len(fixture) or code in pieces:
            raise ValueError("section")
        pieces[code] = fixture[pos:end]
        pos = end
    t = pieces[1]
    count, pos = read_u32(t, 0)
    matches = []
    for i in range(count):
        if t[pos] != 0x60:
            raise ValueError("expected function type")
        n, pos = read_u32(t, pos + 1)
        args = t[pos : pos + n]
        pos += n
        n, pos = read_u32(t, pos)
        results = t[pos : pos + n]
        pos += n
        if args == b"\x7f\x7f" and results == b"\x7f":
            matches.append(i)
    if len(matches) != 1 or pos != len(t):
        raise ValueError("missing or ambiguous type")
    type_id = 0 if wrong_type else matches[0]
    imported, _ = read_u32(pieces[2], 0)
    count, _ = read_u32(pieces[3], 0)
    first = imported + count
    extra = FUNCTIONS + 1
    body = sized(b"\x00\x20\x00" + b"\x20\x01\x6a" * ADDS + b"\x0b")
    wrapper = sized(
        b"\x00\x20\x00" + b"".join(b"\x20\x01\x10" + u32(first + i) for i in range(FUNCTIONS)) + b"\x0b"
    )
    for key, num, payload in [
        (3, extra, u32(type_id) * extra),
        (7, 1, sized(b"bulk") + b"\x00" + u32(first + FUNCTIONS)),
        (10, extra, body * FUNCTIONS + wrapper),
    ]:
        old, start = read_u32(pieces[key], 0)
        pieces[key] = u32(old + num) + pieces[key][start:] + payload
    return fixture[:8] + b"".join(bytes([k]) + sized(v) for k, v in pieces.items())
