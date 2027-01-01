"""K435. A finished mount's seal should be collectible at a clean restart."""
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import k33_daemons as k


def seals(cluster):
    directory = cluster.store / "n3/meta/put-session"
    return {p.name for p in directory.glob("*")
            if re.fullmatch("[0-9a-f]{32}", p.name) and p.is_file()}


def main():
    ids = (1, 2, 3)
    c = k.Cluster(Path(os.environ["TMPDIR"]), "k435", ids, dict(os.environ))

    def ready():
        c.wait_voters(ids, lambda i, v: v == {0: (1, 7), 2: (1, 7)})

    try:
        for i in ids:
            c.start(i, join=None if i == 1 else 1)
        ready()
        assert not seals(c), "expected a fresh member"
        m = k.Mount(c, 1, "client")
        os.stat(m.path)
        m.close()
        assert m.p.returncode == 0, m.text()[-1000:]
        before = seals(c)
        assert len(before) == 1, f"expected a finished session, got {before}"
        member = c.procs[3]
        c.stop(3)
        assert member.returncode == 0, member.returncode
        c.restart(3)
        ready()
        after = seals(c)
        assert after < before, f"K435 member 3: {len(before)} seals before, {len(after)} after restart"
        print("PASS K435: restart collected the finished session")
    finally:
        c.stop_all()


if __name__ == "__main__":
    main()
