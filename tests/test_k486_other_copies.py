#!/usr/bin/env python3
"""K486: once a running server has found one published copy missing, it checks
its other published copies too. Two files lose their copy on member 3; only the
first is read. The second copy must be found and rebuilt without being read."""
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tests"))
import k33_daemons as k

HELLO = struct.pack(">IB", 25, 165) + b'EFSP' + struct.pack('=IQQ', 33, 2, 0)  # EFS_PROTOCOL_VERSION


def exact(sock, n):
    b = b""
    while len(b) < n:
        part = sock.recv(n - len(b))
        assert part, "short reply"
        b += part
    return b


def get(c, ino, path):
    ci, fi, gen = map(int, path.name.split("."))
    body = struct.pack("=I4xQIIQ", 1, ino, ci, fi, gen)
    with socket.create_connection(("127.0.0.1", c.ports[3]), timeout=10) as sock:
        sock.sendall(HELLO)
        n = struct.unpack(">I", exact(sock, 4))[0]
        assert n == 17 and exact(sock, n)[0] == 166
        sock.sendall(struct.pack(">IB", len(body) + 1, 4) + body)
        reply = exact(sock, struct.unpack(">I", exact(sock, 4))[0])
    assert reply[0] == 5 and len(reply) >= 2, reply[:20]
    return reply[1]


def mounted(c, name, action):
    m = k.Mount(c, 1, name)
    try:
        r = subprocess.run(["findmnt", "-n", "-o", "FSTYPE", "--mountpoint", str(m.path)],
                           capture_output=True, text=True)
        assert r.returncode == 0 and r.stdout.strip().startswith("fuse.efs"), (str(m.path), r.stdout, r.stderr)
        return action(m.path)
    finally:
        m.close()


def fragments(c):
    out = set()
    for d, _, files in os.walk(c.store / "n3" / "data" / "exports"):
        out.update(Path(d) / f for f in files if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", f))
    return out


def main():
    if sys.platform != "linux" or os.getuid() == 0 or not k.fuse_ok():
        print("NOTRUN: needs Linux FUSE and a non-root user")
        return 77
    work = Path(tempfile.mkdtemp(prefix="k486-", dir=os.environ.get("TMPDIR")))
    env = {n: v for n, v in os.environ.items() if not n.startswith("EFS_FAULT_")}
    c = k.Cluster(work, "k486", (1, 2, 3), env)
    data = {n: k.payload(n, 70001) for n in ("first", "other", "control")}
    paths, inodes = {}, {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})

        def write(base):
            for n, content in data.items():
                before = fragments(c)
                with open(base / n, "wb") as f:
                    f.write(content)
                    f.flush()
                    os.fsync(f.fileno())
                new = fragments(c) - before
                assert len(new) == 1, (n, new)
                paths[n] = new.pop()
                parts = paths[n].relative_to(c.store / "n3" / "data" / "exports" / "1").parts
                inodes[n] = sum(int(parts[4 - g]) * (10000 ** g) for g in range(5))

        mounted(c, "writer", write)
        assert get(c, inodes["first"], paths["first"]) == 0
        control = paths["control"].read_bytes()
        saved = {}
        for n in ("first", "other"):
            saved[n] = work / (n + ".removed")
            paths[n].rename(saved[n])

        status = get(c, inodes["first"], paths["first"])
        assert status == 1, ("member 3 did not find the first copy missing", status)
        mounted(c, "reader", lambda base: check_read(base, "first", data["first"]))

        end = time.monotonic() + 10
        while time.monotonic() < end and not paths["other"].exists():
            time.sleep(.1)
        print("K486 member 3: first copy GET status=%d; first copy %s; unread other copy %s" %
              (status, "rebuilt" if paths["first"].exists() else "missing",
               "rebuilt" if paths["other"].exists() else "missing"), flush=True)
        assert paths["control"].read_bytes() == control, "intact control copy changed"

        def read_all(base):
            for n, content in data.items():
                check_read(base, n, content)
        mounted(c, "verify", read_all)
        print("K486 read(): first, other and control return the written bytes", flush=True)

        other = paths["other"].exists() and paths["other"].read_bytes() == saved["other"].read_bytes()
        assert other, "K486: member 3 found one copy missing but did not restore its other missing copy"
        print("PASS K486: other copy restored")
        return 0
    finally:
        c.stop_all()


def check_read(base, name, content):
    assert (base / name).read_bytes() == content, name


if __name__ == "__main__":
    sys.exit(main())
