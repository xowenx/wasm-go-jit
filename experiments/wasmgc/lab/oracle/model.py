"""Observable semantics of the P20 workloads, independent of any Wasm engine."""


MAX = (1 << 31) - 1
MIN = -(1 << 31)


def i32(value):
    return ((value - MIN) & 0xFFFFFFFF) + MIN


def work(n, seed, factor=1664525):
    for _ in range(n):
        seed = (seed * factor + 1013904223) & 0xFFFFFFFF
    return i32(seed)


class Trap(Exception):
    pass


class Instance:
    def globals(self):
        return {}

    def call(self, name, args):
        return getattr(self, name)(*args)


class Book(Instance):
    def __init__(self, length=32, factor=1664525):
        self.cells = [0] * length
        self.factor = factor

    def used(self, index):
        return self.cells[index] if 0 <= index < len(self.cells) else -2

    def reserve(self, index, amount, limit):
        if not 0 <= index < len(self.cells) or amount <= 0 or limit < 0:
            return -2
        total = self.cells[index] + amount  # unbounded addition before limit check
        if total > limit:
            return -1
        self.cells[index] = total
        return total

    def trap_access(self, index):
        if not 0 <= index < len(self.cells):
            raise Trap("bounds")
        return self.cells[index]

    def work(self, count, seed):
        return work(count, seed, self.factor)


class Nodes(Instance):
    def __init__(self):
        self.hash = 123

    def globals(self):
        return {"hash": self.hash}

    def probe(self, n, fail):
        if n <= 0 or fail:
            raise Trap("unreachable")
        self.phase.extend(range(1, 7))
        self.hash = work(3 * n, self.hash)
        return 17 + 25


class Dense(Instance):
    def __init__(self):
        self.count = 0
        self.release()

    def churn(self, n, seed):
        # A_i = seed+i, B_i = A_i+1. Only B_(n-1) and its peer survive.
        if n:
            self.last = i32(seed + n)
            self.count = i32(self.count + 2 * n)
        return i32(n * (2 * seed + n))

    def allocs(self):
        return self.count

    def peek(self):
        return -1 if self.last is None else i32(2 * self.last - 1)

    def release(self):
        self.last = None

    def nullread(self):
        if self.last is None:
            raise Trap("null")
        return self.last


class Handoff(Instance):
    def __init__(self):
        self.ref = None

    def roundtrip(self, value):
        local = [value]
        self.ref = local
        local[0] = i32(value + 1)
        return self.read()

    def read(self):
        if self.ref is None:
            raise Trap("null")
        return self.ref[0]

    def write_trap(self):
        if self.ref is None:
            raise Trap("null")
        self.ref[0] = 0x33
        raise Trap("unreachable")


class Objects(Instance):
    def __init__(self):
        self.release()

    def globals(self):
        return {"size": self.size}

    def fill(self, n, save):
        if save:
            self.values.extend(range(self.size, self.size + n))
            self.size += n

    def check(self):
        remaining = self.size
        for value in reversed(self.values):
            remaining -= 1
            if remaining != value:
                raise Trap("unreachable")
        return remaining

    def release(self):
        self.size = 0
        self.values = []


class Numeric(Instance):
    def __init__(self):
        self.memory = bytearray(65536)

    def carry(self, p, value, n):
        if not 0 <= p <= len(self.memory) - 4:
            raise Trap("bounds")
        self.memory[p:p+4] = i32(value + n).to_bytes(4, "little", signed=True)
        return int.from_bytes(self.memory[p:p+4], "little", signed=True)


class Spin(Instance):
    def spin(self, n):
        local = (42,)
        self.phase.append(1)
        value = local[0]
        del local
        self.phase.extend([2, 3])
        return value


class Ping(Instance):
    def ping(self, n):
        self.phase.extend(range(n, 0, -1))
        return n - len(self.phase)


class Small(Instance):
    def one(self):
        pair = (42, 17)
        return pair[0]


class Cold(Instance):
    def call(self, name, args):
        (value,) = args
        return i32(value * 17 + int(name.removeprefix("f")))


class StartFailure(Instance):
    def __init__(self):
        self.ref = (42,)
        raise Trap("unreachable")


def simulate(factory, actions):
    instances = [None, None] if actions[0]["name"] == "@startfail" else [factory(), factory()]
    calls = []
    for action in actions:
        i, name = action["instance"], action["name"]
        result, trap, phase = [], "", []
        try:
            if name in ("@rebuild", "@startfail"):
                instances[i] = None
                instances[i] = factory()
            else:
                instances[i].phase = phase
                value = instances[i].call(name, action["args"])
                if value is not None:
                    result.append(value)
        except Trap as error:
            trap = str(error)
        visible = instances[i].globals() if instances[i] is not None else {}
        calls.append(dict(action, result=result, trap=trap, phase=phase, globals=visible))
    return calls
