#!/usr/bin/env python3
"""D173: every efs-mgmt namespace, session, lock, expiry and membership call against metadata-only members.

usage: d173_meta_mgmt.py WORKDIR BASE [6]   (under EFS_STORE_ROOT)
3 members (default), or 6: members 4-6 join after formation; member 1 and member 4 then host one group each.
Checks: the reply's status and, where the call changes something, a read of the change.
Not covered: efs-mgmt raft-flock/raft-fcntl (they cannot send a lock: K191 page); d173_meta_lock sends the locks."""
import concurrent.futures
import os
import re
import socket
import struct
import subprocess
import sys
import time

from d173_cluster import TREE, Cluster
from expiry_lifecycle import declare, exact

SIZE = int(sys.argv[3]) if len(sys.argv) > 3 else 3
BASE = int(sys.argv[2])
lo, hi = map(int, os.environ['EFS_EVIDENCE_PORTS'].split('-'))
assert SIZE in (3, 6) and lo <= BASE and BASE + max(4, SIZE) - 1 <= hi
c = None


def run(command, *args, member=1, absent=False):
    """efs-mgmt, every status= and rc= in the reply 0 (absent: status=1, not found)."""
    end, at = time.monotonic() + 90, member
    while True:
        rc, out = c.mgmt(command, c.ep(at), *args)
        codes = re.findall(r"\b(?:status|rc)=(-?\d+)\b", out)
        if rc == 0 and (codes and codes[0] == "1" if absent else not any(int(x) for x in codes)):
            print("ok", command, *args, flush=True)
            return out
        named = re.search(r"\b(?:primary|leader_hint|hint)=([1-9])\b", out)
        assert time.monotonic() < end, f"{command} {args}: rc={rc}\n{out}"
        at = int(named.group(1)) if named and int(named.group(1)) <= SIZE else at % SIZE + 1
        time.sleep(0.2)


def refused(command, *args):
    """A call this unprivileged user may not make: the member answers EACCES."""
    rc, out = c.mgmt(command, c.ep(1), *args)
    assert "rc=-16 " in out, f"{command} {args}: rc={rc}\n{out}"
    print("refused", command, *args, flush=True)


def ino(parent, name):
    return int(re.search(r"ino=(\d+)", run("raft-lookup", parent, name)).group(1))


def create(parent, name, mode="0100644", *more):
    run("raft-create", parent, name, mode, *more)
    return ino(parent, name)


def expiry_rpc(tag, node, extra=b""):
    """The raw request tests/live/expiry_lifecycle.py sends: a folder policy is the operator's (uid 0)."""
    payload = bytes((0 if node & 1 else 2, tag)) + struct.pack(">QQ", node, 1) + extra
    end = time.monotonic() + 60
    while True:
        for member in range(SIZE):
            with socket.create_connection(("127.0.0.1", BASE + member), timeout=15) as s:
                declare(s)
                s.sendall(struct.pack(">IB", len(payload) + 1, 95) + payload)
                reply = exact(s, struct.unpack(">I", exact(s, 4))[0])
            rc, _, revision, _, _ = struct.unpack("=iiQQQ", reply[1:])
            if rc == 0:
                return revision
            assert rc in (-13, -15), (tag, node, rc)
        assert time.monotonic() < end, ("expiry request made no progress", tag, node, rc)
        time.sleep(0.1)


def voters(member=1):
    out = c.mgmt("raft-status", c.ep(member))[1]
    return {int(g): int(v, 16) for g, v in re.findall(r"group (\d) hosted=\d .*? voters=(0x[0-9a-f]+)", out)}


def split():
    """Members 4-6 join a formed cluster. Placement gives group 2 to members 2-4, so member 1 and member 4 each
    host one group. (A raft-change to other voters is undone by placement within seconds, so none is made.)"""
    for i in range(4, 7):
        c.start(i, seed=4 if i == 5 else 1)  # member 4 hosts no group 0: it forwards the join of member 5
        c.listening(i)
        c.wait(f"member {i} joined", lambda: c.mgmt("raft-status", c.ep(i))[0] == 0)

    def status(i):
        return c.mgmt("raft-status", c.ep(i))[1]

    c.wait("group 2 on members 2-4", lambda: voters(4).get(2) == 0xe and re.search(r"group 2 hosted=1 .*retired=1", status(1))
           and re.search(r"group 2 hosted=1 .*joint=0", status(4)))
    assert "group 0 hosted=1" not in status(4), status(4)


def namespace():
    d = create(1, "d", "040755")
    run("raft-setattr", d, 6, 0, os.getuid(), os.getgid())
    names = [f"f{i}" for i in range(16)]
    files = {n: create(d, n) for n in names}
    for n in names:
        run("raft-lookup-path", f"/d/{n}")
    listed = run("raft-readdir", d)
    assert all(n in listed for n in names), listed
    run("raft-create", d, "s", "0120777", "f0")
    assert "target=f0" in run("raft-readlink", ino(d, "s"))
    run("raft-setattr", files["f0"], 48, 1700000000, 1700000001)
    assert "mtime=1700000000" in run("raft-getattr", files["f0"])
    run("raft-rights-holder", files["f0"])
    # Root directories land in both groups: rename and link between them are transactions.
    dirs = [create(1, f"r{i}", "040755") for i in range(8)]
    for i, other in enumerate(dirs):
        run("raft-rename", d, f"f{i + 1}", other, "moved")
        run("raft-link", files["f0"], other, "linked")
        ino(other, "moved")
        run("raft-lookup", d, f"f{i + 1}", absent=True)
    # Two renames of one name race: one commits, the other is aborted or finds nothing.
    for i, other in enumerate(dirs):
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            done = list(pool.map(lambda k: c.mgmt("raft-rename", c.ep(k % SIZE + 1), other, "moved",
                                                   dirs[(i + 1 + k) % len(dirs)], f"raced{i}"), range(8)))
        assert any(re.search(r"status=0 ", out) for _, out in done), done
        run("raft-lookup", other, "moved", absent=True)
    for other in dirs:
        run("raft-unlink", other, "linked")
        run("raft-lookup", other, "linked", absent=True)
    run("raft-unlink", d, "s")  # a symlink: no unlink guard
    run("raft-lookup", d, "s", absent=True)
    for i, other in enumerate(dirs):  # one name, one link, its inode in another directory's group
        create(d, f"far{i}")
        run("raft-rename", d, f"far{i}", other, "far")
        run("raft-unlink", other, "far")
        run("raft-lookup", other, "far", absent=True)
    victim = create(1, "gone", "040755")
    run("raft-rmdir", 1, "gone")
    run("raft-lookup", 1, "gone", absent=True)
    for i in range(8):  # CMD_RMDIR needs the directory's inode in the parent's group: one of several is
        create(1, f"gone{i}", "040755")
        run("raft-rmdir", 1, f"gone{i}")
    large = create(1, "large", "040755")
    for i in range(8):
        create(large, f"e{i}")
    create(large, "own")
    run("raft-unlink", large, "own")
    run("raft-lookup", large, "own", absent=True)
    for step in ("begin", "migrate", "finish"):
        run("raft-dir", large, step)
    for i in range(8):
        ino(large, f"e{i}")
    return victim


def sessions():
    for n in range(8):
        uuid = f"{n:02d}112233445566778899aabbccddee{n:02d}"
        shard = 1 + n % 2
        run("raft-session", "create", uuid, 1)
        run("raft-session", "register", uuid, shard, 1)
        run("raft-session", "establish", uuid, shard, 1)
        run("raft-session", "get", uuid, shard)
        run("raft-session", "fence", uuid)
        run("raft-session", "termination-status", uuid, 1)
        run("raft-session", "cleanup-leases", uuid, 1, shard)
        rc, out = c.mgmt("raft-session", c.ep(1), "cleanup-appends", uuid, 1, shard)  # appends are file bytes
        assert rc and "metadata-only cluster: request is not available" in out, out


def expiry():
    d = create(1, "scratch", "040755")
    run("raft-setattr", d, 6, 0, os.getuid(), os.getgid())
    plain = create(d, "plain")
    run("raft-setattr", plain, 6, 0, os.getuid(), os.getgid())
    run("expiry-policy", "cluster", "set", "on", 0)
    c.wait("expiry clock", lambda: "healthy=yes" in c.mgmt("expiry-clock", c.ep(1), "get")[1])
    run("expiry-id", d)
    run("expiry-policy", "get", d, 1)
    refused("expiry-policy", "set", d, 1, 0, "--expire-after", "40s", "--renewal-limit", "120s", "--flags", 3)
    refused("expiry-clock", "reset")
    revision = expiry_rpc(60, d)
    expiry_rpc(58, d, struct.pack(">IQQQB", 0, revision, 40 * 10**9, 120 * 10**9, 3))
    born = create(d, "born")
    run("raft-setattr", born, 6, 0, os.getuid(), os.getgid())
    shown = run("expiry", "show", "/scratch/born")
    assert "expires in" in shown, shown
    assert "future_file_policy: enabled" in run("expiry", "show", "/scratch")
    record = run("expiry", "get", born, 1)
    rev = int(re.search(r"revision=(\d+)", record).group(1))
    run("expiry", "renew", born, 1, rev, time.time_ns() + 45 * 10**9)
    run("expiry-enable", plain, 1, d, "plain", time.time_ns() + 30 * 10**9)
    for name in ("born", "plain"):
        c.wait(f"expiry deletes {name}", lambda: "status=1 " in c.mgmt("raft-lookup", c.ep(1), d, name)[1], 180)
    print("ok expiry deleted both files", flush=True)


def cluster_calls():
    run("raft-change", 0, 0x7)
    run("commands-policy", "set", 1, 0)
    assert "mask=1 " in run("commands-policy", "get")
    assert "expiry=on" in run("expiry-policy", "cluster", "get")
    rc, out = c.mgmt("settings", c.ep(1))
    assert rc == 0 and "direct-io" in out, out
    groups = voters(1)
    for member in range(1, SIZE + 1):
        status = c.mgmt("raft-status", c.ep(member))[1]
        leaders = re.search(r"leaders group0=node(\d) group2=node(\d)", status)
        follower = next((g for g in (0, 2) if re.search(rf"group {g} hosted=1 role=FOLLOWER", status)), None)
        if follower is not None:
            run("raft-resync", follower, member=member)
            return
    raise AssertionError(("no follower to resync", groups, leaders))


def build(name):
    tool = c.work / name
    subprocess.run([os.environ.get("CC", "cc"), "-I", "include", f"tests/live/{name}.c", "libefs.a",
                    "-pthread", "-lm", "-ldl", "-libverbs", "-o", str(tool)], cwd=TREE, check=True, timeout=300)
    return tool


def client():
    subprocess.run([str(build("d173_meta_client")), str(BASE), str(SIZE), "from-libefs"], check=True, timeout=120)


def locks():
    tool = build("d173_meta_lock")
    subprocess.run([str(tool), str(BASE), "7100001"], check=True, timeout=120)


if __name__ == "__main__":
    import pathlib
    c = Cluster(pathlib.Path(sys.argv[1]), BASE)
    try:
        if SIZE == 6:
            split()
        for part in (namespace, sessions, client, locks, expiry, cluster_calls):
            part()
            print("PART", part.__name__, "PASS", flush=True)
        assert all(p.poll() is None for p in c.members.values()), "a member exited"
    finally:
        codes = c.stop()
    assert not any(codes), codes
    # The sweep opened, shared, closed, unlinked and reaped files, and the libefs client created one.
    stores = sorted(str(p) for p in c.work.glob("n*/**/kv") if p.is_dir())
    assert len(stores) == SIZE, stores
    subprocess.run([str(build("d173_meta_scan")), *stores], check=True, timeout=300)
    print(f"D173 efs-mgmt calls against {SIZE} metadata-only members PASS")
