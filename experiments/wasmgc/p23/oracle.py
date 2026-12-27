"""Independent oracle for the JSON workload. Inputs may be invalid on purpose."""

import json

from measure import CASES


def unique(pairs):
    out = dict(pairs)
    if len(pairs) != len(out):
        raise ValueError("duplicate key")
    return out


def numeric(value):
    return type(value) in (int, float)


def equal(a, b):
    if numeric(a) and numeric(b):
        return a == b
    if type(a) != type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(equal(a[k], b[k]) for k in a)
    return a == b


def predicate(rule):
    match rule:
        case {"all": list(xs)}:
            children = [predicate(item) for item in xs]
            return lambda event: all(f(event) for f in children)
        case {"any": list(xs)}:
            children = [predicate(item) for item in xs]
            return lambda event: any(f(event) for f in children)
        case {"not": x}:
            child = predicate(x)
            return lambda event: not child(event)
        case {"field": str(k), "eq": value}:
            return lambda event: k in event and equal(event[k], value)
        case {"field": str(k), "gte": threshold} if numeric(threshold):
            return lambda event: numeric(event.get(k)) and event[k] >= threshold
        case _:
            raise ValueError("rule")


def evaluate(doc):
    try:
        obj = json.loads(doc, object_pairs_hook=unique)
    except ValueError:
        return -1
    match obj:
        case {"events": list(events), "rule": rule} if len(events) <= 30:
            if any(not isinstance(event, dict) for event in events):
                return -2
            try:
                check = predicate(rule)
            except ValueError:
                return -2
            return sum(1 << i for i, event in enumerate(events) if check(event))
        case _:
            return -2


def expected():
    return [evaluate(doc) for doc in json.loads(CASES.read_text())]


if __name__ == "__main__":
    print(expected())
