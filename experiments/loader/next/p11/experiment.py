"""Check identity, relocation, full ELF equality and cold start in fresh processes."""

import csv
import hashlib
import itertools
import os
import re
import select
import shutil
import struct
import subprocess as sp
import time
from pathlib import Path

nextdir = Path(os.environ["NEXT"])
w = nextdir / "work/eleven"
out = Path(__file__).resolve().parents[1] / "artifacts/p11"
out.mkdir(exist_ok=True, parents=True)
logs = nextdir / "logs"
clock = time.perf_counter_ns
modes = ("elf", "full", "note")
env = {"GOMAXPROCS": "4", "PATH": "/nonexistent", "GOGC": "100", "LANG": "C"}


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def run(args, exe="host", mode="elf", idx=None, audit=False, pin=None, ok=True):
    idx = idx or w / (exe + ".idx")
    custom = dict(env, LAB_MODE=mode, LAB_INDEX=str(idx), LAB_PIN=pin or digest(idx.read_bytes()))
    if audit:
        custom["LAB_AUDIT"] = "1"
    p = sp.run(
        [w / exe, *args], env=custom, cwd=w, text=True, stdout=sp.PIPE, stderr=sp.STDOUT, timeout=20
    )
    if p.returncode != (0 if ok else 3):
        raise RuntimeError((exe, args, mode, p.stdout[-800:]))
    return p.stdout


tests = []


def record(*parts):
    msg = " ".join(str(x) for x in parts)
    tests.append(msg)
    print(msg, flush=True)


shutil.copyfile(w / "required.txt", out / "required.txt")
for exe in ("host", "pie"):
    binary = w / exe
    idx = (w / (exe + ".idx")).read_bytes()
    assert idx[:8] == b"LABIDX01" and idx[40:72].hex() == digest(binary.read_bytes())
    record(
        exe,
        "exe_bytes",
        binary.stat().st_size,
        "sha256",
        digest(binary.read_bytes()),
        "index_bytes",
        len(idx),
        "index_sha256",
        digest(idx),
    )
    bases = set()
    for mode in modes:
        for inline in ("normal", "noinline"):
            log = run(
                ["p7check", inline] if exe == "host" else ["indexcheck"], exe, mode, audit=True
            )
            if exe == "host":
                assert "compiled=3 cache_hits=1 result=42 PASS" in log
                assert (
                    "publish old_inflight_B=42 new_C=43" in log
                    and "allocs_per_eval=0" in log
                    and log.count("allocs_per_eval=1") == 2
                )
            else:
                assert "execution requires ET_EXEC build" in run(["api"], exe, mode, ok=False)
            base = re.search(r"EQUAL names=(\d+) base=(0x\w+)", log)
            assert base and int(base[1]) == struct.unpack_from("<I", idx, 104)[0]
            bases.add(base[2])
            (logs / f"p11-{exe}-{mode}-{inline}.log").write_text(log)
            record(
                exe,
                mode,
                inline if exe == "host" else "addresses_only",
                "ELF_equal",
                base[1],
                "ABC=PASS" if exe == "host" else "execution_rejected",
            )
    assert (len(bases) > 1) == (exe == "pie"), bases
    record(exe, "distinct_stdout_addresses", len(bases))
    # The elapsed cost includes starting the generator and writing the index, not fsync.
    creation = []
    for _ in range(11):
        t = clock()
        p = sp.run(
            [binary, "index", w / "again.idx"],
            env=env,
            cwd=w,
            stdout=sp.PIPE,
            check=True,
            timeout=12,
        )
        creation.append(clock() - t)
        assert (w / "again.idx").read_bytes() == idx, "sidecar is not relocatable or deterministic"
    record(exe, "generation_ns", *creation)
data = (w / "host.idx").read_bytes()


def fault(label, mode, payload, why, pin=None):
    f = w / "bad.idx"
    f.write_bytes(payload)
    text = run(["api"], "host", mode, f, pin=pin, ok=False)
    assert "rejected before load:" in text and why in text and "api A" not in text
    record("rejected", mode, label, why)


def altered(offset):
    modified = bytearray(data)
    modified[offset] ^= 1
    return modified


def pos(key):
    off = 108
    while off < len(data):
        size = struct.unpack_from("<H", data, off)[0]
        if data[off + 10 : off + 10 + size] == key:
            return off, off + 10 + size
        off += size + 10
    raise ValueError(key)


a, b = pos(b"runtime.lock")
missing = (
    data[:104]
    + struct.pack("<I", struct.unpack_from("<I", data, 104)[0] - 1)
    + data[108:a]
    + data[b:]
)
for mode in modes[1:]:
    fault("different_build", mode, (w / "pie.idx").read_bytes(), "stale build ID")
    fault("wrong_abi", mode, altered(72), "ABI mismatch")
    fault("wrong_delta", mode, altered(pos(b"os.Stderr")[0] + 2), "address mismatch for os.Stderr")
    fault("missing_required", mode, missing, "missing required symbol runtime.lock")
    fault("truncated", mode, data[:-1], "short name")
    fault("pin", mode, altered(140), "sidecar digest mismatch", digest(data))
fault("wrong_host_digest", "full", altered(40), "host hash mismatch")
(out / "controls.log").write_text("\n".join(tests) + "\n")
# Time to receipt of the first result. Do not include digest generation by the driver.
index = w / "host.idx"
pin = digest(data)
configs = {m: dict(env, LAB_MODE=m, LAB_INDEX=str(index), LAB_PIN=pin) for m in modes}


def sample(mode, order):
    cmd = [w / "host", "p7bench", order]
    start = clock()
    with sp.Popen(cmd, env=configs[mode], cwd=w, stdout=sp.PIPE, stderr=sp.STDOUT) as p:
        if not select.select([p.stdout], [], [], 20)[0]:
            p.kill()
            raise TimeoutError()
        line = p.stdout.readline()
        cold = clock() - start
        body = p.communicate(timeout=30)[0].decode()
        if (
            p.returncode
            or line.strip().decode() != f"FIRST {order[0]} {43 if order[0] == 'C' else 42}"
        ):
            raise RuntimeError((line, body[-400:]))
    assert "\nPASS\n" in body
    assert "".join(re.findall("^MISS (.) ", body, re.MULTILINE)) == order
    init = int(re.search(r"^INIT (\d+)$", body, re.MULTILINE)[1])
    numbers = list(map(int, re.search("^STAGES (.*)$", body, re.MULTILINE)[1].split()))
    assert (
        0 < sum(numbers[:6]) <= init < cold and numbers[6] == struct.unpack_from("<I", data, 104)[0]
    )
    assert (numbers[0] > 0) == (mode != "elf") and (numbers[1] > 0) == (mode == "full")
    return [cold, init, *numbers], line.decode() + body


orders = list(map("".join, itertools.permutations("ABC")))
perms = list(itertools.permutations(modes))
with (out / "samples.csv").open("w", newline="") as f, (logs / "p11-hosts.log").open("w") as log:
    tab = csv.writer(f, lineterminator="\n")
    tab.writerow(
        "pair order position mode cold_ns init_ns header_ns host_hash_ns symbols_ns cache_ns types_ns itabs_ns names final".split()
    )
    for m in modes:
        sample(m, "ABC")
    for i in range(60):
        order = orders[i % 6]
        for j, m in enumerate(perms[(i % 6 + i // 6) % 6]):
            row, raw = sample(m, order)
            tab.writerow([i, order, j, m, *row])
            log.write(f"pair {i} {order} {j} {m}\n" + raw)
        f.flush()
