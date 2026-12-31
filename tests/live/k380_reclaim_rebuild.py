"""K380: compare loss of the journal with normal replay in two stopped test stores.

A clean stop can finish physical deletion. Preserve the original fragment images
so both stopped stores can start with the same interrupted deletion, without a
crash or any change to the journal contents. Only member 5 loses its journal.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import k33_daemons as k

PAIR = (5, 6)


def fragments(node, ino):
    digits = f"{ino:020d}"
    return (node / "data/exports/1").joinpath(*(digits[i:i+4] for i in range(0, 20, 4)))


def usage(node, inodes):
    size = allocated = count = 0
    for ino in inodes:
        try:
            for p in fragments(node, ino).glob("*/*"):
                if p.name.startswith(".") or ".sum" in p.name or not p.is_file():
                    continue
                st = p.stat()
                size += st.st_size
                allocated += st.st_blocks * 512
                count += 1
        except FileNotFoundError:
            continue  # The physical deleter may have advanced.
    return count, size, allocated


def journaled(node):
    # reclaim.c rec_encode: 64-byte header, v3 records, kind 0 is INODE.
    found = set()
    for segment in (node / "meta/gc-journal").glob("*.seg"):
        try:
            data = segment.read_bytes()
        except FileNotFoundError:
            continue
        if int.from_bytes(data[8:12], "big") != 3:
            continue
        for off in range(64, len(data) - 127, 128):
            if data[off:off+5] == b"RRE2\x00" and int.from_bytes(data[off+8:off+12], "big") == 1:
                found.add(int.from_bytes(data[off+16:off+24], "big"))
    return found


def write_file(path, data):
    with path.open("xb") as f:
        written = f.write(data)
        assert written == len(data)
        f.flush()
        os.fsync(f.fileno())
        return os.fstat(f.fileno()).st_ino


def check_mount(m):
    r = subprocess.run(["findmnt", "-n", "-o", "FSTYPE", "--mountpoint", str(m.path)],
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip().startswith("fuse.efs"), (str(m.path), r.stdout, r.stderr)


def free(path):
    st = os.statvfs(path)
    return st.f_bfree * st.f_frsize


def scenario(c):
    for i in range(1, 7):
        c.start(i, join=None if i == 1 else 1)
        if i >= 3:
            c.wait_members(range(1, i + 1), i)
    for i in PAIR:
        assert c.node_id(i) == i, "unexpected member order"
    c.wait_voters((1, 2, 3), lambda i, v: v.get(0) == (1, 7))
    c.wait_voters((2, 3, 4), lambda i, v: v.get(2) == (1, 14))
    nodes = {i: c.store / f"n{i}" for i in PAIR}
    for i in PAIR:
        status = c.status(i)
        print("groups", i, status)
        assert status[0][0] == status[2][0] == 0, status

    m = k.Mount(c, 1, "client")
    check_mount(m)
    live = m.path / "live"
    data = os.urandom(4 << 20)
    keep = write_file(live, data)
    paths = [m.path / f"remove{j}" for j in range(2)]
    targets = {write_file(p, os.urandom(16 << 20)) for p in paths}
    print("live", keep, "targets", targets, "free written", free(m.path))
    copies = c.dir / "before-unlink"
    for i, node in nodes.items():
        print("written", i, usage(node, targets), "live", usage(node, {keep}))
        for ino in targets:
            assert usage(node, {ino})[1] > 0, (i, ino)
            shutil.copytree(fragments(node, ino), copies / str(i) / str(ino))
    check_mount(m)
    for p in paths:
        p.unlink()
    print("unlink 0", len(paths))
    # Stop both as soon as a common deletion is journaled, before segment retirement.
    until = time.monotonic() + 30 * k.SLOW
    while True:
        common = targets & journaled(nodes[5]) & journaled(nodes[6])
        if common:
            break
        c.check_alive()
        if time.monotonic() >= until:
            print("NOTRUN: no matching journal records on both members")
            sys.exit(77)
    # Unmount before stopping the servers.
    m.close()
    assert m.p.returncode == 0, m.text()[-1000:]
    procs = [c.procs.pop(i) for i in PAIR]
    for proc in procs:
        proc.terminate()
    exits = [proc.wait() for proc in procs]
    assert exits == [0, 0], exits
    chosen = targets & journaled(nodes[5]) & journaled(nodes[6])
    if not chosen:
        print("NOTRUN: no common journal record after clean shutdown")
        sys.exit(77)
    print("both journals", chosen)
    for i, node in nodes.items():
        print("stopped", i, usage(node, chosen))
        for ino in chosen:
            src = copies / str(i) / str(ino)
            dst = fragments(node, ino)
            for p in src.rglob("*"):
                q = dst / p.relative_to(src)
                if p.is_file() and not q.exists():
                    q.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(p, q)
        print("restart image", i, usage(node, chosen))
        assert usage(node, chosen)[1] > 0
        assert (node / ".efs-reclaim-state").is_file()
    (nodes[5] / "meta/gc-journal").rename(c.dir / "saved-journal-5")
    for i in PAIR:
        c.restart(i)
    c.wait_log(6, r"reclaim: journal .*records=[1-9]\d* replayed")
    c.wait_log(5, r"reclaim: journal verification FAILED")
    c.wait_log(5, r"reclaim: recovery complete,")
    for i in PAIR:
        assert c.node_id(i) == i
        print(i, [s for s in c.last_run(i).splitlines() if "reclaim:" in s][-5:])
    c.wait_members(range(1, 7), 6)
    until = time.monotonic() + 30 * k.SLOW
    while usage(nodes[6], chosen)[0]:
        c.check_alive()
        assert time.monotonic() < until, "control still holds deleted fragments"
    m = k.Mount(c, 1, "verify")
    check_mount(m)
    live = m.path / "live"
    for p in paths:
        p = m.path / p.name
        try:
            p.stat()
        except FileNotFoundError:
            continue
        raise AssertionError(f"{p} reappeared")
    assert live.read_bytes() == data
    print("live matched", len(data), "removed names ENOENT, free after", free(m.path))
    m.close()
    assert m.p.returncode == 0, m.text()[-1000:]
    for i, node in nodes.items():
        print("recovered", i, usage(node, chosen), "live", usage(node, {keep}))
    return usage(nodes[5], chosen), usage(nodes[6], chosen)


def main():
    c = k.Cluster(Path(os.environ["TMPDIR"]), "k380", tuple(range(1, 7)), dict(os.environ))
    try:
        rebuilt, replayed = scenario(c)
        assert replayed == (0, 0, 0), f"control did not finish deletion: {replayed}"
        assert rebuilt == replayed, f"K380 retained count, bytes, allocated: {rebuilt} vs {replayed}"
        print("PASS K380: both members reclaimed all removed data")
    finally:
        c.stop_all()


if __name__ == "__main__":
    if sys.platform != "linux" or os.getuid() == 0 or not k.fuse_ok():
        print("NOTRUN: needs Linux FUSE and a non-root user")
        sys.exit(77)
    sys.exit(main())
