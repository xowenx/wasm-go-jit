"""Produce verified P20 vectors or recheck their saved model and V8 records."""

import argparse
import hashlib
import json
import subprocess
import sys
from itertools import zip_longest
from pathlib import Path

import model
from plans import plans


REPLAY = Path(__file__).resolve().with_name("replay.mjs")


def dump(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def check_p14(vectors, calls):
    for ordinal, (row, call) in enumerate(zip(vectors["cases"], calls), 1):
        if call["result"] != [row["want"]] or call["trap"]:
            raise ValueError(f"P14 #{ordinal} expected {row}, got {call}")
    head = [c for c in calls[:1602] if c["name"] != "work"]
    counts = [sum(c["result"] == [v] for c in head) for v in (-1, -2)]
    if counts != [147, 258]:
        raise ValueError(f"P14 reserve/argument errors {counts}")
    if sum(model.work(4096, k + 57) for k in range(32)) != vectors["worksum"]:
        raise ValueError("P14 work checksum mismatch")


def compare(expected, actual):
    if expected["sha256"] != actual["sha256"]:
        raise ValueError(f'SHA-256 {expected["sha256"]} != {actual["sha256"]}')
    for ordinal, (want, got) in enumerate(zip_longest(expected["calls"], actual["calls"]), 1):
        if dump(want) != dump(got):
            errors = [e for e in actual.get("errors", []) if e["ordinal"] == ordinal]
            raise ValueError(dump(dict(ordinal=ordinal, expected=want, actual=got, errors=errors,
                                       failure=actual.get("failure"))))


def check_v8(expected, actual):
    compare(expected, actual)
    if "failure" in actual:
        raise ValueError(actual["failure"])
    starts = []
    if expected["calls"][0]["name"] != "@startfail":
        starts.extend([dict(ordinal=0, instance=i, ok=True) for i in (0, 1)])
    traps = []
    for ordinal, call in enumerate(expected["calls"], 1):
        if call["name"] in ("@rebuild", "@startfail"):
            starts.append(dict(ordinal=ordinal, instance=call["instance"], ok=not call["trap"]))
        if call["trap"]:
            traps.append((ordinal, call["instance"]))
    if starts != actual["starts"]:
        raise ValueError(f'expected starts {starts}, got {actual["starts"]}')
    if traps != [(e["ordinal"], e["instance"]) for e in actual["errors"] if e["message"]]:
        raise ValueError("missing or misplaced raw V8 trap diagnostics")


def replay(source, actions, target):
    with target.open("xb") as output:
        proc = subprocess.run(["node", REPLAY, source], input=dump(actions).encode(),
                              stdout=output, stderr=subprocess.PIPE, timeout=45)
    if proc.stderr:
        target.with_suffix(".stderr").write_bytes(proc.stderr)
    return proc.returncode


def run(inputs, out):
    raw = out / "raw"
    if inputs is not None:
        if not inputs.is_absolute():
            raise ValueError("expected an absolute input directory")
        out.mkdir(parents=True)
        raw.mkdir()
        (raw / "cases.json").write_bytes((inputs / "cases.json").read_bytes())
        (raw / "python.txt").write_text(sys.version + "\n")
    vectors = json.loads((raw / "cases.json").read_bytes())
    failed = []
    for name, (factory, actions) in plans(vectors).items():
        model_path = raw / f"{name}.model.json"
        v8_path = raw / f"{name}.v8.json"
        verified = out / f"{name}.json"
        try:
            calls = model.simulate(factory, actions)
            if inputs is not None:
                source = inputs / f"{name}.wasm"
                sha = hashlib.sha256(source.read_bytes()).hexdigest()
                expected = dict(sha256=sha, calls=calls)
                model_path.write_text(dump(expected) + "\n")
                status = replay(source, actions, v8_path)
            else:
                saved = json.loads(model_path.read_bytes())
                expected = dict(sha256=saved["sha256"], calls=calls)
                compare(expected, saved)
            if name in ("original", "trap", "renumber"):
                check_p14(vectors, calls)
            actual = json.loads(v8_path.read_bytes())
            check_v8(expected, actual)
            if inputs is not None:
                if status:
                    raise ValueError(f"V8 exit {status}")
                verified.write_bytes(model_path.read_bytes())
            compare(expected, json.loads(verified.read_bytes()))
            print(f'{name}: calls={len(calls)} traps={len(actual["errors"])} sha256={expected["sha256"]}')
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as err:
            failed.append(name)
            print(f"{name}: {err}", file=sys.stderr)
            if inputs is not None:
                (raw / f"{name}.failure.txt").write_text(str(err) + "\n")
    if failed:
        raise SystemExit(f"failed: {', '.join(failed)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify saved records offline")
    parser.add_argument("inputs", type=Path, nargs="?")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.check != (args.inputs is None):
        parser.error("pass INPUTS OUT or --check OUT")
    run(args.inputs, args.out)
