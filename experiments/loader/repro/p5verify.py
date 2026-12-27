import re
from collections import Counter
from pathlib import Path

d = Path(__file__).resolve().parent / "logs"
ref = [r.split() for r in (d / "p5-oracle.log").read_text().splitlines() if r.startswith("ref ")]
assert len(ref) == len(set(r[3] for r in ref)) == 256
for label in ["sweep", "traced"]:
    p = (d / f"p5-{label}.log").read_text()
    sample = re.findall(
        "archive idx=(\\d+) k=(\\d+) layout=(\\d+) sha=(\\w+) bytes=(\\d+) ns=(\\d+)", p
    )
    assert len(sample) == 256 and len(set(re.findall("pid=(\\d+)", p))) == 1
    for n, (s, r) in enumerate(zip(sample, ref)):
        assert (n + 1, n // 2, n % 2, r[5], r[4]) == (int(s[0]), int(s[1]), int(s[2]), s[3], s[4])
    errors = Counter(re.findall("err=Wasm IR: (.*)", p))
    assert sorted(errors.values()) == [4] * 6
    print(label, "sha256_crosscheck", len(sample), "failures", dict(errors))
    print(p.splitlines()[-1])
trace = (d / "p5.strace").read_text()
ex = [l for l in trace.splitlines() if re.search(r"\b(execve|execveat|fork|vfork)\(", l)]
print("exec/fork", ex)
assert len(ex) == 1 and "testlab" in ex[0]
clones = [l for l in trace.splitlines() if re.search(r"\bclone3?\(", l)]
print("clone calls", len(clones), "nonthread", sum("CLONE_THREAD" not in s for s in clones))
assert all("CLONE_THREAD" in s for s in clones)
files = [
    l
    for l in trace.splitlines()
    if re.search(r"\b(openat|open|creat|unlink|unlinkat|readlink|readlinkat)\(", l)
]
print("file calls", len(files))
for x in files:
    print(x)
assert not any(
    re.search(
        r'guest\.go|\.a"|\.so"|\.wasm"|O_WRONLY|O_RDWR|O_CREAT|O_TRUNC|/bin/(go|gcc)|/go/pkg', x
    )
    for x in files
)
