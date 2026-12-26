"""Reparse archived traces with the Go tool version that produced them."""

import argparse
import gzip
import os
import shutil
import subprocess as sp
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

if not __debug__:
    sys.exit("Run with assertions enabled")
root = Path(__file__).resolve().parents[1]
cli = argparse.ArgumentParser(description=__doc__)
cli.add_argument("archive", nargs="?", type=Path, default=root / "artifacts/p8")
d = cli.parse_args().archive
assert sp.check_output(["go", "env", "GOVERSION"]).strip() == b"go1.27.5"
with TemporaryDirectory() as tmp:
    work = Path(tmp)
    logs = work / "logs"
    logs.mkdir()
    (work / "p8").mkdir()
    script = work / "p8/summarize.py"
    shutil.copyfile(root / "p8/summarize.py", script)
    for f in d.glob("p8-*.gz"):
        (logs / f.stem).write_bytes(gzip.decompress(f.read_bytes()))
    for mode in ("default", "off", "checkmark", "clobber"):
        shutil.copyfile(d / f"{mode}.log", logs / f"p8-{mode}.log")
        with (logs / f"p8-{mode}.events").open("wb") as stream:
            sp.run(
                ["go", "tool", "trace", "-d=parsed", logs / f"p8-{mode}.trace"],
                check=True,
                stdout=stream,
                env=dict(os.environ, GODEBUG=""),
            )
    summary = sp.check_output([sys.executable, script], env=dict(os.environ, NEXT=tmp))
    for name in ("loops.txt", "windows.csv"):
        assert (d / name).read_bytes() == (work / "artifacts/p8" / name).read_bytes(), name
    assert summary == (d / "summary.txt").read_bytes()
print("P8 trace, disassembly, 66 windows and summaries reproduced")
