"""Recount the recorded controls and distributions without rebuilding the hosts."""

import argparse
import csv
import gzip
import importlib.util
import itertools
import json
import os
import re
import shutil
import subprocess as sp
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

if not __debug__:
    sys.exit("Run with assertions enabled")
root = Path(__file__).resolve().parent
cli = argparse.ArgumentParser(description=__doc__)
cli.add_argument("--replay", type=Path, help="artifacts directory of a new run")
args = cli.parse_args()
out = (args.replay or root / "artifacts").resolve()
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
env.pop("PYTHONOPTIMIZE", None)


def rows(path):
    with path.open() as stream:
        return list(csv.DictReader(stream))


def unpack(path):
    return gzip.decompress(path.read_bytes()).decode()


def values(line):
    return dict(pair.split("=", 1) for pair in line.split() if "=" in pair)


def summary(k, workspace):
    # Run a copy to resolve ../artifacts against the chosen dataset, never the checkout.
    src = root / f"p{k}/summary.py"
    script = workspace / f"p{k}/summary.py"
    script.parent.mkdir(exist_ok=True)
    shutil.copyfile(src, script)
    assert (
        sp.check_output([sys.executable, script], env=env)
        == (out / f"p{k}/summary.txt").read_bytes()
    ), k


def eight():
    d = out / "p8"
    records = rows(d / "windows.csv")
    assert len(records) == 66
    hashes = {
        name: s for s, name in (x.split() for x in (d / "trace.sha256").read_text().splitlines())
    }
    assert len(hashes) == 4

    # Compose the affine loop over uint64, without relying on the measured answers.
    def affine(n):
        if not n:
            return 1, 0
        a, b = affine(n // 2)
        m = 1 << 64
        a, b = a * a % m, (a + 1) * b % m
        if n % 2:
            a, b = 6364136223846793005 * a % m, (6364136223846793005 * b + 1442695040888963407) % m
        return a, b

    a, b = affine(650000000)
    report = []
    for mode, reps in (("default", 5), ("off", 2), ("checkmark", 2), ("clobber", 2)):
        archive = f"p8-{mode}.trace.gz"
        assert sha256((d / archive).read_bytes()).hexdigest() == hashes[archive]
        log = (d / f"{mode}.log").read_text().splitlines()
        assert len(log) == 6 * reps + 2 and log[-1] == "PASS values identity release"
        section = [r for r in records if r["mode"] == mode]
        for line, r in zip(log[1:-1], section, strict=True):
            assert line.split()[1] == r["id"]
            assert all(r[k] == v for k, v in values(line).items() if k != "entry")
            kind, name, num = r["id"].split("_")
            assert int(r["answer"]) == (a * (7001 + int(num) * 3) + b) % (1 << 64)
            assert (r["identity"] == "true") == (name == "Hold") and 1 <= int(r["release"]) <= 8
            start, begin, end, post, returned = [
                int(r[k + "_ns"])
                for k in ("request", "mark_begin", "mark_end", "post_gc", "returned")
            ]
            assert 0 < start < begin < end < post
            pre, during, after = [int(r[k]) for k in ("before", "during", "after")]
            assert 0 <= int(r["in_mark"]) <= during
            hits = [
                tuple(map(int, re.fullmatch(r"(\d+)>(\d+):(\d+)", x).groups()))
                for x in r["raw_to_resume_offset_count"].split()
            ]
            assert (
                all(i + 1 == j and n > 0 for i, j, n in hits)
                and sum(n for i, j, n in hits) == pre + during + after
            )
            good = post < returned and r["pre"] == r["post"] == "true" and min(pre, after) > 0
            assert int(r["window"]) == int(good)
            if good and name == "Hold":
                assert r["live"] == "true"
            if mode in ("off", "checkmark"):
                assert not hits and not good
        for kind, name in itertools.product(("dynamic", "static"), ("Hold", "Drop", "Early")):
            trials = [r for r in section if r["id"].startswith(f"{kind}_{name}_")]
            assert sorted(r["id"] for r in trials) == [
                f"{kind}_{name}_{i:02d}" for i in range(reps)
            ]
            wins = [r for r in trials if int(r["window"])]
            if mode == "default" and not wins:
                sys.exit(f"P8 inconclusive: no GC/preemption overlap for {kind} {name}")

            def total(key):
                return sum(int(r[key]) for r in trials)

            report.append(
                f"{mode} {kind} {name} windows {len(wins)} / {reps} live_in_windows {sum(r['live'] == 'true' for r in wins)} preempt_before,during,after {total('before')} {total('during')} {total('after')} in_mark {total('in_mark')} max_release_rounds {max(int(r['release']) for r in trials)}"
            )
    assert report == (d / "summary.txt").read_text().splitlines()
    print("P8", report[0], "| 66 trials, four trace hashes")


def nine(tmp):
    d = out / "p9"
    for name, broken in [("original", True), ("direct", False)]:
        raw = (d / f"{name}.log").read_text()
        flag = str(broken).lower()
        assert "failure err=unresolve external:dyn/missing.Absent" in raw
        assert f"end saw_nil_deref={flag} recurring={flag} old=42 new=43" in raw
        states = [x for x in raw.splitlines() if x.startswith("state ")]
        for line, (stage, n) in zip(states, [("B", 1), ("missing", 1), ("C", 2)], strict=True):
            bad = broken and stage != "B"
            paid = n + bad
            assert line.startswith(
                f"state stage={stage} used={paid} bytes={paid * 8192} filled={n} registered={n} published={n} snap="
            )
            assert ("nil pointer dereference" in line) == bad
            assert bad or line.endswith('snap=""')
    raw = (d / "repair.log").read_text()
    assert re.findall(r"stage=missing-(\d+) slots=1 published=1 rx=4096 rw=4096", raw) == [
        f"{k:02}" for k in range(16)
    ]
    assert "stage=policy slots=3 published=2 rx=12288 rw=12288" in raw
    assert (
        "PASS preflight=1 missing=16 unmapped=32 policy=1 cap_rejections=1024 retained=128 published=127 old=102"
        in raw
    )
    for stage in ("receipt", "registered", "lostpin", "short"):
        raw = (d / f"{stage}.log").read_text()
        assert f"PASS stage={stage} charged=2 bytes=16384 blocked=true B=42" in raw
        if stage == "short":
            assert "unmap EINVAL code_absent=true data_still_mapped=true" in raw
    run = (d / "concurrent.log").read_text().splitlines()[-1]
    assert run.startswith("PASS old_result=42 new_result=43 escaped_77=102 ")
    assert min(int(values(run)[k]) for k in ("calls", "concurrent_gc", "samples_in_guest")) > 0
    assert run.endswith("denied=1024 retained=128 published=127")
    (tmp / "logs").mkdir()
    (tmp / "logs/p9-maps.log").write_text(unpack(d / "maps.log.gz"))
    assert (
        sp.check_output([sys.executable, root / "p9/check_calls.py"], env=dict(env, NEXT=str(tmp)))
        == (d / "calls.txt").read_bytes()
    )
    print("P9 quota failure, recovery, 4 stop conditions, 288 page mappings")


def abc(path):
    raw = path.read_text()
    assert re.findall(
        r"check label=(\w) result=(\d+) allocs_per_eval=(\d+) retained=(\w+) isolated=true null_trap=true wrap=true",
        raw,
    ) == [("A", "42", "0", "false"), ("B", "42", "1", "true"), ("C", "43", "1", "true")]
    assert "publish old_inflight_B=42 new_C=43 old_held=17 new_held=88" in raw
    assert "compiled=3 cache_hits=1 result=42 PASS" in raw


def ten():
    d = out / "p10"
    overlay = (d / "overlay.txt").read_text().splitlines()
    assert Counter(line.split()[0] for line in overlay) == {
        "modified": 10,
        "loader": 140,
        "facade": 5,
    }
    assert len({line.split()[1] for line in overlay}) == len(overlay)
    deps = set((d / "deps.txt").read_text().splitlines())
    assert {"cmd/compile/jitlab", "example.org/normalapp"} <= deps
    assert not deps & {"plugin", "runtime/cgo", "cmd/compile"}
    assert sum(x.startswith(("cmd/internal/", "cmd/compile/internal/")) for x in deps) == 64
    assert sum(x.startswith("cmd/labloader/") for x in deps) == 11
    report = (d / "summary.txt").read_text()
    assert "cmd/compile/jitlab is not in std" in report
    assert "not found function:runtime.lock" in (d / "stripped.log").read_text()
    assert "PASS API escaped_B=102" in (d / "api.log").read_text()
    for name in ("normal", "noinline"):
        abc(d / f"{name}.log")
    ref = [x.split() for x in (d / "reference.tsv").read_text().splitlines()]
    assert len(ref) == 256
    n = int(ref[0][1])
    assert f"mismatch k=0 j=0 len={n} ref={n} off={n - 1}" in (d / "mismatch.log").read_text()
    for name in ("trace", "sweep"):
        text = (d / f"{name}.log").read_text()
        records = [values(line) for line in text.splitlines() if line.startswith("archive ")]
        for i, (rec, key) in enumerate(zip(records, ref, strict=True)):
            assert [rec["idx"], rec["bytes"], rec["sha"]] == key
            assert [int(rec[k]) for k in ("idx", "k", "layout")] == [i + 1, i // 2, i % 2]
        assert sorted(Counter(re.findall("err=Wasm IR: (.*)", text)).values()) == [4] * 6
        assert "byte_identical=256 rejected=24 loaded=256" in text
    for name in ("normal", "trace"):
        lines = unpack(d / f"{name}.trace.gz").splitlines()
        assert 'execve("/app",' in lines[0]
        assert not any(re.search(r"\b(execve|execveat|fork|vfork)\(", x) for x in lines[1:])
        clones = [x for x in lines if re.search(r"\bclone3?\(", x)]
        assert clones and all("CLONE_THREAD" in x for x in clones)
        stats = [x for x in lines if "newfstatat(" in x]
        assert stats and all('AT_FDCWD, "."' in x or '/work/ten/rundir"' in x for x in stats)
        files = [
            x for x in lines if re.search(r"\b(open(at|at2)?|creat|unlink(at)?|readlink(at)?)\(", x)
        ]
        assert not any(
            re.search(
                r'guest\.go|\.a"|\.so"|\.wasm"|O_WRONLY|O_RDWR|O_CREAT|O_TRUNC|/bin/(go|gcc)|/go/pkg',
                x,
            )
            for x in files
        )
        assert [lines[0], *files] == (d / f"{name}-files.log").read_text().splitlines()
        assert (
            f"thread calls= {len(clones)} directory stats= {len(stats)} open/readlink/create/unlink calls= {len(files)}"
            in report
        )
    print("P10 overlay inventory, isolated app, A/B/C, 2 x 256 references and 48 rejections")


def eleven(tmp):
    d = out / "p11"
    logs = unpack(d / "hosts.log.gz")
    controls = (d / "controls.log").read_text()
    assert controls.count(" ABC=PASS") == 6 and controls.count(" execution_rejected") == 6
    assert "pie distinct_stdout_addresses 6" in controls
    assert len(set((d / "required.txt").read_text().splitlines())) == 41
    expected = set(
        itertools.product(
            ["full", "note"],
            ["different_build", "wrong_abi", "wrong_delta", "missing_required", "truncated", "pin"],
        )
    ) | {("full", "wrong_host_digest")}
    rejected = re.findall(r"^rejected (\S+) (\S+) ", controls, re.MULTILINE)
    assert len(rejected) == 13 and set(rejected) == expected
    modes = list(itertools.permutations(("elf", "full", "note")))
    orders = list(map("".join, itertools.permutations("ABC")))
    for idx, (r, block) in enumerate(
        zip(rows(d / "samples.csv"), re.split(r"(?m)^pair ", logs)[1:], strict=True)
    ):
        i, j = divmod(idx, 3)
        mode = modes[(i % 6 + i // 6) % 6][j]
        order = orders[i % 6]
        assert tuple(r.values())[:4] == (str(i), order, str(j), mode)
        assert block.startswith(
            f"{i} {order} {j} {mode}\nFIRST {order[0]} {43 if order[0] == 'C' else 42}\nINIT {r['init_ns']}\n"
        )
        assert "".join(re.findall("^MISS (.) ", block, re.MULTILINE)) == order
        fields = tuple(r.values())[6:]
        assert block.endswith("\nPASS\nSTAGES " + " ".join(fields) + "\n")
        assert (int(r["header_ns"]) > 0) == (mode != "elf")
        assert (int(r["host_hash_ns"]) > 0) == (mode == "full")
        assert 0 < sum(map(int, fields[:6])) <= int(r["init_ns"]) < int(r["cold_ns"])
        assert f"ELF_equal {r['names']} " in controls
    summary(11, tmp)
    print("P11 180 hosts, init breakdown, 13 index rejections and PIE address controls")


def twelve(tmp):
    d = out / "p12"
    modes = ("00", "01", "10", "11")
    for mode in modes:
        txt = (d / f"verify-{mode}.log").read_text()
        assert re.findall(r"^reject (\d+) Wasm IR:", txt, re.MULTILINE) == list("012345") * 4
        assert sorted(Counter(re.findall(r"reject \d Wasm IR: (.*)", txt)).values()) == [4] * 6
        verified, success = txt.splitlines()[-2:]
        counts = (
            [0, 256, 44800, 27520, 1792, 6144, 9984, 24]
            if mode[0] == "1"
            else [256, 0, 0, 0, 0, 0, 0, 24]
        )
        assert list(map(int, values(verified).values())) == counts
        flags = [str(bit == "1").lower() for bit in mode]
        assert success.startswith(
            f"PASS mode=verify12 direct={flags[0]} reuse={flags[1]} reused={251 * int(mode[1])} activated=256 "
        )
        for k in ("normal", "noinline"):
            abc(d / f"abc-{mode}-{k}.log")
    processes = rows(d / "processes.csv")
    assert [r["mode"] for r in processes if r["run"] == "bench12"] == list(
        itertools.chain.from_iterable(itertools.permutations(modes))
    )
    for r in rows(d / "samples.csv"):
        m = [int(x) for x in list(r.values())[-4:]]
        assert max(m) == min(m) == 0 if r["run"] == "bench12" else min(m) > 0
    summary(12, tmp)
    print("P12 4 x 256 activations, 96 rejections, 128 processes, 4096 samples")


def thirteen(tmp):
    d = out / "p13"
    seen = set()
    for line in (d / "boundary.log").read_text().splitlines():
        r = values(line)
        original = line.startswith("original ")
        n = int(r["n"])
        seen.add((original, n))
        assert int(r["text"]) == 96 * n
        expected = original and n in (128, 512, 2048)
        assert int(r["outside"]) == int(expected) and (int(r["excess"]) > 0) == expected
    assert seen == set(itertools.product([True, False], [1, 16, 128, 512, 2048, 10000]))
    groups = {(int(r["n"]), int(r["width"])) for r in rows(d / "sizes.csv")}
    assert groups == {(n, w) for n in (128, 512, 2048) for w in (1, 16, 128, n)} | {
        (10000, w) for w in (1, 16, 10000)
    }
    for r in rows(d / "trials.csv"):
        assert r["where"] in ("first", "last") and int(r["trial"]) in range(7)
        assert (r["stack0"], r["stack1"]) == ("2048", "8192")
    summary(13, tmp)
    print("P13 12 boundary controls, 42 hosts, 588 stack growth observations")


def fourteen(tmp):
    d = out / "p14"
    files = {
        "original/" + name: root / "../../syscall/wasm" / name
        for name in ("limits.mbt", "moon.mod", "moon.pkg")
    }
    files["trap/trap.mbt"] = root / "p14/trap.mbt.txt"
    for mod, n in (("original", 442), ("trap", 472)):
        f = d / f"{mod}.wasm"
        files[f.name] = f
        b = f.read_bytes()
        assert len(b) == n and b[:12] == b"\x00asm\x01\x00\x00\x00\x01\x22\x07\x5e"
    digests = {k: sha256(p.read_bytes()).hexdigest() for k, p in files.items()}
    assert digests == {
        name: s for s, name in (x.split() for x in (d / "inputs.sha256").read_text().splitlines())
    }
    # Recreate the integer oracle in a private tree.
    (tmp / "work/fourteen").mkdir(parents=True)
    (tmp / "vectors/p14").mkdir(parents=True)
    (tmp / "vectors/artifacts/p14").mkdir(parents=True)
    script = tmp / "vectors/p14/cases.py"
    shutil.copyfile(root / "p14/cases.py", script)
    sp.run([sys.executable, script], env=dict(env, NEXT=str(tmp)), check=True)
    assert (tmp / "vectors/artifacts/p14/cases.txt").read_bytes() == (d / "cases.txt").read_bytes()
    plan = json.loads((tmp / "work/fourteen/cases.json").read_text())
    assert Counter(r["name"] for r in plan["cases"]) == {"work": 30, "reserve": 522, "used": 1050}
    assert plan["worksum"] == -9675339504
    assert "h1:d+n3BY8vBha6uVRifOOovVcvQKtzISj6AX53s1LvRD8=" in (d / "wago.sum").read_text()
    front = (d / "frontend.log").read_text()
    assert "PASS rejected=2 old=42 new=43" in front
    ok = ["v8-default", "quick-compiler", "quick-interpreter", "wgc-interpreter", "wago-native"]
    rejected = ["wgc-compiler", "wazero-interpreter", "wazero-compiler"]
    blocks = re.split(r"(?m)^== ", (d / "engines.log").read_text())[1:]
    for (key, mod), block in zip(
        itertools.product(ok + rejected, ("original", "trap")), blocks, strict=True
    ):
        h = digests[mod + ".wasm"]
        assert block.startswith(f"{key} {mod}\n") and h in block
        assert (
            f'input={mod}.wasm hash={h} admission="unsupported input" compiler="Wasm IR: unsupported Wasm fixture" first_fixture_diff=9 expected=0x17 observed=0x22 type_count=7 first_type=0x5e old=42'
            in front
        )
        if key in rejected:
            reason = (
                "not supported by the optimizing compiler"
                if key == "wgc-compiler"
                else "0x5e != 0x60"
            )
            assert "REJECT compile" in block and reason in block and "PASS" not in block
            continue
        assert "PASS cases=1602 independent_instances=true" in block
        assert re.findall(r"^trap (-?\d+) ", block, re.MULTILINE) == (
            ["32", "-1"] if mod == "trap" else []
        )
        n = 4 + int(mod == "trap")
        if key.startswith("quick"):
            last = [s for s in block.splitlines() if s.startswith("jit ")][-1]
            assert ("stage=after_traps" if n == 5 else "stage=checked") in last
            st = values(last)
            assert (int(st["compiled"]), int(st["interpreted"])) == (
                (n, 0) if key == "quick-compiler" else (0, n)
            )
            assert st["instr_exits"] == "0" and st["refused"] == "map[]"
        if key == "v8-default":
            assert set(re.findall(r"#(\d+) using Liftoff", block)) == set(map(str, range(n)))
        if key == "wago-native":
            assert "Required:true Exact:true" in block and re.search("code_bytes=[1-9]", block)
            if mod == "trap":
                assert block.count("typed=TrapBuiltin") == 2
    blocks = re.split(r"(?m)^trial ", unpack(d / "hosts.log.gz"))[1:]
    for i, (r, block) in enumerate(zip(rows(d / "samples.csv"), blocks, strict=True)):
        t, j = divmod(i, 5)
        order = ok[t % 5 :] + ok[: t % 5]
        if t // 5 % 2:
            order.reverse()
        k = order[j]
        assert tuple(r.values())[:3] == (str(t), str(j), k)
        assert block.startswith(f"{t} position {j} {k}\n") and digests["original.wasm"] in block
        times = tuple(r.values())[3:9]
        assert block.endswith("TIME " + " ".join(times) + "\nPASS\n")
        assert sum(map(int, times[:3])) == int(times[3]) and min(map(int, times)) > 0
        if k.startswith("quick"):
            last = values(next(line for line in block.splitlines() if "stage=work_timed" in line))
            assert all(
                r[x] == last[x] for x in ("compiled", "interpreted", "instr_exits", "optimized")
            )
            assert r["instr_exits"] == "0" and (r["compiled"], r["interpreted"]) == (
                ("4", "0") if k == "quick-compiler" else ("0", "4")
            )
    linear = (d / "linear.log").read_text()
    source = (root / "../../syscall/wasm/limit.wasm").read_bytes()
    assert (
        len(source) == 2086
        and sha256(source).hexdigest()
        == "d237829c15962b74120af91574acd11593d41507dd11e3f12b29fcd4cdecfe2d"
    )
    assert sorted(re.findall(r"^== (.*)$", linear, re.MULTILINE)) == sorted(ok + rejected)
    assert linear.count(sha256(source).hexdigest()) == 9 and "REJECT" not in linear
    assert linear.count("PASS cases=1602 independent_instances=true") == 8
    assert (d / "wago.sum").read_bytes() == (root / "p14/wago.sum").read_bytes()
    summary(14, tmp)
    print(
        "P14 source and binary hashes, 1602 calls, 10 WasmGC passes, 6 rejections, 8 linear passes, 150 measured hosts"
    )


def fresh_baseline():
    # Use the original schedule and log checker against this run's independent data.
    spec = importlib.util.spec_from_file_location("p7_check", root.parent / "check.py")
    previous = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(previous)
    previous.DATA = out
    with TemporaryDirectory() as tmp:
        previous.check_pairs("fresh", Path(tmp))
    data = rows(out / "p7/fresh/samples.csv")
    for group, field in [("warm", "ready_ns"), ("first", "cold_ns")]:
        times = {}
        for row in data:
            if row["type"] == group:
                times.setdefault((row["pair"], row["input"]), {})[row["engine"]] = int(row[field])
        ratios = [t["plugin"] / t["mem"] for t in times.values()]
        assert len(ratios) == (120 if group == "warm" else 60)
        print(
            "P7 fresh",
            group,
            "wins",
            sum(v > 1 for v in ratios),
            "paired ratio",
            round(median(ratios), 3),
            field,
            "< 10ms",
            sum(t["mem"] < 10_000_000 for t in times.values()),
        )


if __name__ == "__main__":
    if not args.replay:
        assert (
            sp.check_output([sys.executable, root / "audit.py"], env=env)
            == (out / "baseline.txt").read_bytes()
        )
        print("P7 1440 baseline rows")
        fresh_baseline()
    with TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        (tmp / "artifacts").symlink_to(out, target_is_directory=True)
        eight()
        nine(tmp)
        ten()
        eleven(tmp)
        twelve(tmp)
        thirteen(tmp)
        fourteen(tmp)
    if (out / "p14/series.csv").exists() or (out / "p14/series.txt").exists():
        sp.check_output([sys.executable, root / "p14/series.py", out / "p14"], env=env)
        print("P14 new-module workloads, 14 cases x 30 pairs, 840 processes")
    print("P8-P14 records verified", flush=True)
    if not args.replay:
        # The first two experiments predated the series. Only the primary was
        # revisited. The clean replay includes it in the measurement sequence.
        for group in (out, out / "validation"):
            assert (group / "p14/series.csv").is_file()
        assert (
            sp.check_output([sys.executable, root / "p13/chart.py"], env=env)
            == (out / "p13/lookup.svg").read_bytes()
        )
        for name in ("repeat", "validation"):
            print(f"Checking {name}", flush=True)
            sp.run(
                [sys.executable, "-u", root / "check.py", "--replay", out / name],
                env=env,
                check=True,
            )
