"""Create shared stateful test vectors with a plain integer reference model."""

import json
import os
import random
from pathlib import Path

out = Path(__file__).resolve().parents[1] / "artifacts/p14"
w = Path(os.environ["NEXT"]) / "work/fourteen"
seed = 140127
rng = random.Random(seed)
data = []
books = [[0] * 32, [0] * 32]
INT_MAX = (1 << 31) - 1


def signed(v):
    return (v + (1 << 31)) % (1 << 32) - (1 << 31)


def work(n, s):
    for _ in range(n):
        s = signed(s * 1664525 + 1013904223)
    return s


def add(instance, name, *args):
    book = books[instance]
    if name == "reserve":
        a, q, limit = args
        if not 0 <= a < 32 or q <= 0 or limit < 0:
            result = -2
        elif book[a] + q > limit:
            result = -1
        else:
            book[a] += q
            result = book[a]
    elif name == "used":
        (a,) = args
        result = book[a] if 0 <= a < 32 else -2
    else:
        result = work(*args)
    data.append(dict(instance=instance, name=name, args=args, want=result))


for a in [-1, 0, 31, 32, INT_MAX, -INT_MAX - 1]:
    add(0, "used", a)
for a, q, cap in [
    (0, 7, 9),
    (0, 3, 9),
    (0, 2, 9),
    (0, 1, 1),
    (0, 0, 9),
    (31, INT_MAX, INT_MAX),
    (31, 1, INT_MAX),
    (32, 2, 4),
    (-1, 7, 9),
    (3, 4, -1),
]:
    add(0, "reserve", a, q, cap)
    add(0, "used", a)
    add(1, "used", a)
for n in (-1, 0, 1, 33, 4096, 65537):
    for value in (0, -1, 123456789, INT_MAX, -INT_MAX - 1):
        add(1, "work", n, value)
for _ in range(512):
    who = rng.randrange(2)
    a = rng.randint(-2, 33)
    add(who, "reserve", a, rng.randint(-3, 80), rng.choice([INT_MAX, 1000, 100, 1, -1]))
    add(who, "used", a)
    add(1 - who, "used", a)
perf = sum(work(4096, k + 57) for k in range(32))
payload = dict(seed=seed, cases=data, worksum=perf)
(w / "cases.json").write_text(json.dumps(payload, separators=(",", ":")))
(out / "cases.txt").write_text(
    f"seed={seed} calls={len(data)} error_minus_1={sum(d['name'] == 'reserve' and d['want'] == -1 for d in data)} error_minus_2={sum(d['name'] != 'work' and d['want'] == -2 for d in data)} hot_work_sum={perf}\n"
)
