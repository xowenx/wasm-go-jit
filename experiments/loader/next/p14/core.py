"""Optional offline comparison of the MoonBit core tarball with the GitHub release."""

import sys
import tarfile
from hashlib import sha256
from pathlib import Path


def files(filename):
    with tarfile.open(filename) as t:
        return {
            str(Path(*Path(m.name).parts[1:])): sha256(t.extractfile(m).read()).digest()
            for m in t
            if m.isfile()
        }


sdk, tag = map(Path, sys.argv[1:])
a, b = files(sdk), files(tag)
assert (
    sha256(sdk.read_bytes()).hexdigest()
    == "29b5deb23d0deee17dfac59f71a68e74df41d5c6fc3a94a8029a50404c88c5e8"
)
assert set(a) - set(b) == {"symbols.jsonl"} and not set(b) - set(a)
assert {k for k in b if a[k] != b[k]} == {"moon.mod"}
for name, path in [("SDK", sdk), ("GitHub", tag)]:
    print(name, sha256(path.read_bytes()).hexdigest())
print("Extra SDK file symbols.jsonl | different moon.mod")
for suffix in (".mbt", "moon.pkg"):
    names = sorted(k for k in b if k.endswith(suffix))
    print(
        "identical",
        suffix,
        len(names),
        sha256(b"".join(k.encode() + b"\0" + a[k] for k in names)).hexdigest(),
    )
