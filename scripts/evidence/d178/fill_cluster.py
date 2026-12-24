"""D178 plan: 3 metadata-only members on one host, 32 loaders each in its own directory, then the member roots by file.
usage, from the root of a built tree of claude/vigilant-margulis-0c2dd7 (732a3da94; it has tests/live/d173_cluster.py),
with scripts/evidence/d178/load0.c built to ./load0 (cc -std=gnu11 -D_GNU_SOURCE -I. -Iinclude FILE libefs.a -pthread -lm
-ldl -libverbs): EFS_TRANSPORT=tcp EFS_STORE_ROOT=.. python3 fill_cluster.py WORKDIR PORT FILES"""
import os, pathlib, re, subprocess, sys, time, collections
TREE = pathlib.Path.cwd()
sys.path.insert(0, str(TREE / "tests/live"))
from d173_cluster import Cluster
work, base, files = pathlib.Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
c = Cluster(work, base)
try:
    dirs = []
    for i in range(32):
        rc, out = c.mgmt("raft-create", c.ep(1), "1", f"d{i}", "040700")
        m = re.search(r"status=0 .*ino=(\d+)", out)
        assert rc == 0 and m, out
        dirs.append(m[1])
    each = files // 32
    t = time.monotonic()
    ps = [subprocess.Popen([str(TREE / "load0"), str(base), d, str(each)], stdout=subprocess.DEVNULL) for d in dirs]
    assert not any(p.wait(timeout=1500) for p in ps)
    t = time.monotonic() - t
    print(f"CREATES {each * 32} in {t:.1f} s = {each * 32 / t:.0f}/s, 32 loaders, 32 directories")
    time.sleep(5)
finally:
    print("stop:", c.stop())
for n in (1, 2, 3):
    kinds = collections.Counter()
    for p in (work / f"n{n}").rglob("*"):
        if p.is_file():
            kinds[re.sub(r"[-.]?\d+", "", p.name) or p.suffix] += p.stat().st_blocks * 512
    print(f"n{n}", sum(kinds.values()), dict(kinds.most_common(8)))
