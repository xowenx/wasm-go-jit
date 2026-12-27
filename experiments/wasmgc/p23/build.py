"""Only add a new workload to the P21 host templates, never patch either engine."""

import shutil
import subprocess as sp
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent / "lab"


def build(work):
    work = work.resolve()
    src = work / "sources"
    for subtree in ("front", "roots", "host"):
        shutil.copytree(LAB / subtree, src / "lab" / subtree)
    for name in ("go.mod", "build.py"):
        shutil.copyfile(LAB / name, src / "lab" / name)
    (src / "direct").mkdir()
    shutil.copyfile(HERE.parent / "direct/instrument.py", src / "direct/instrument.py")
    shutil.copytree(HERE.parent / "direct/diagnostic", src / "direct/diagnostic")
    shutil.copyfile(HERE / "host.go.txt", src / "lab/host/program.go.txt")
    for backend in ("w", "j"):
        sp.run(["go", "mod", "download"], cwd=src / "lab/host" / backend, check=True)
    sp.run([sys.executable, "-B", src / "lab/build.py", work, "j", "jd", "w"], check=True)


if __name__ == "__main__":
    build(Path(sys.argv[1]))
