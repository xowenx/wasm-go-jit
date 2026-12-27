"""Verify the three archived invocations and reconstruct the full second run in scratch."""

import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from control import ROOT
from recheck import check, equal
from schedule import summarize

SAVED = ROOT / "records/replication"


def verify_files():
    digests = {}
    for line in (SAVED / "SHA256SUMS").read_text().splitlines():
        digest, filename = line.split()
        assert filename not in digests
        digests[filename] = digest
    assert set(digests) == {"full.tar.gz", "p15j.tar.gz", "p16.tar.gz", "check.log.gz"}
    for filename, digest in digests.items():
        assert hashlib.sha256((SAVED / filename).read_bytes()).hexdigest() == digest, filename


def restore(mode, target):
    with tarfile.open(SAVED / (mode + ".tar.gz")) as archive:
        names = set()
        for member in archive:
            name = Path(member.name)
            assert member.isfile() and not name.is_absolute() and ".." not in name.parts
            assert name not in names and not name.is_relative_to("lab/p21")
            names.add(name)
        archive.extractall(target, filter="data")
    status = (target / "progress.json").read_bytes()
    assert status == (SAVED / (mode + "-progress.json")).read_bytes()
    progress = json.loads(status)
    assert progress["mode"] == mode and progress["start"] < progress["end"]
    assert set(progress["steps"].values()) == {"completed"}
    assert (target / "run.log").stat().st_size
    if mode == "full":
        shutil.copytree(SAVED / "p21", target / "lab/p21")
    print("Restored", mode, len(names), "files,", len(progress["steps"]), "steps", flush=True)


def verify_run(mode, target):
    data = target / "lab"
    direct, smoke = target / "direct", target / "smoke"
    args = []
    if mode != "p16":
        args.extend(["--direct", direct])
    if mode != "p15j":
        args.extend(["--smoke", smoke])
    subprocess.run([sys.executable, "-B", ROOT / "early_audit.py", *args], check=True)
    subprocess.run(
        [sys.executable, "-B", ROOT.parent / "residency/summary.py", "--check", target / "residency"],
        check=True,
    )
    if mode == "full":
        check(data, direct, smoke)
    else:
        engines = ("J-I", "J-C") if mode == "p15j" else ("W-C",)
        equal(summarize(data / "schedule", engines), data / "schedule/summary.csv")


if __name__ == "__main__":
    verify_files()
    with TemporaryDirectory(prefix="verify-wasmgc-") as folder:
        for name in ("p15j", "p16", "full"):
            destination = Path(folder) / name
            restore(name, destination)
            verify_run(name, destination)
