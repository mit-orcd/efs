#!/usr/bin/env python3
"""K435: a restarted server collects session certificates that existed at its
start and whose session FINISH is committed. Certificates without committed
FINISH and certificates written after the start remain. Replaying an old
session's upload is refused and stores nothing."""
import ctypes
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
sys.path.insert(0, str(root / "tests/live"))
import k33_daemons as k
import ticket_put

HELLO = struct.pack(">IB", 25, 165) + b'EFSP' + struct.pack('=IQQ', 35, 2, 0)  # EFS_PROTOCOL_VERSION


def exact(sock, n):
    b = b""
    while len(b) < n:
        part = sock.recv(n - len(b))
        assert part, "short reply"
        b += part
    return b


def put_status(c, ticket, fi):
    end = time.monotonic() + 30
    while True:
        port = c.ports[ticket.nodes[fi]]
        with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
            sock.sendall(HELLO)
            n = struct.unpack(">I", exact(sock, 4))[0]
            assert n == 17 and exact(sock, n)[0] == 166
            body = ticket.body(fi)
            sock.sendall(struct.pack(">IB", len(body) + 1, ticket_put.PUT_CHUNK) + body)
            reply = exact(sock, struct.unpack(">I", exact(sock, 4))[0])
        assert len(reply) == 28 and reply[0] == 7, reply
        if reply[1] != ticket_put.BUSY or time.monotonic() > end:
            return reply[1]
        time.sleep(.1)


def finish(c, ticket):
    for via in (1, 2, 3):
        r = subprocess.run([str(root / "efs-mgmt"), "raft-session", c.ep(via), "fence",
                            ticket.wire[:16].hex()], env=c.env, capture_output=True,
                           text=True, timeout=120)
        if r.returncode == 0:
            return
    raise AssertionError("session fence failed: " + r.stdout + r.stderr)


def repeat_finish(c, name):
    # Replay the exact FINISH. The management "fence" command would BEGIN
    # a different epoch and recreate its certificates.
    for via in (1, 2, 3):
        get = subprocess.run([str(root / "efs-mgmt"), "raft-session", c.ep(via), "get", name],
                             env=c.env, capture_output=True, text=True, timeout=30)
        if not get.returncode:
            break
    assert not get.returncode, (get.stdout, get.stderr)
    ssh, epoch, state = map(int, re.search(r"ssh=(\d+).*epoch=(\d+) state=(\d+)", get.stdout).groups())
    assert epoch >= 2 and state == 1
    group = 0 if ssh & 1 else 2
    for floor in (epoch, epoch + 1):
        payload = bytes((group, 9, 6)) + bytes.fromhex(name) + struct.pack(">I", floor)
        results = []
        for via in (1, 2, 3):
            with socket.create_connection(("127.0.0.1", c.ports[via]), timeout=10) as sock:
                sock.sendall(HELLO)
                assert exact(sock, struct.unpack(">I", exact(sock, 4))[0])[0] == 166
                sock.sendall(struct.pack(">IB", len(payload) + 1, 95) + payload)
                reply = exact(sock, struct.unpack(">I", exact(sock, 4))[0])
                assert reply[0] == 96
                results.append(struct.unpack_from("=i", reply, 1)[0])
            if results[-1] != -15:  # NOT_PRIMARY
                break
        print("K435 repeat FINISH", floor, results, flush=True)
        assert results[-1] == (0 if floor == epoch else -14), results


def fuse(path):
    r = subprocess.run(["findmnt", "-n", "-o", "FSTYPE", "--mountpoint", str(path)],
                       capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip().startswith("fuse.efs"), (str(path), r.stdout, r.stderr)


def mount_session(c, name, write=False):
    m = k.Mount(c, 1, name)
    try:
        fuse(m.path)
        if write:
            with open(m.path / "k435", "wb") as f:
                f.write(b"k435" * 1024)
                f.flush()
                os.fsync(f.fileno())
        else:
            os.stat(m.path)
    finally:
        m.close()
    assert m.p.returncode == 0, m.p.returncode


def fragments(c, ino):
    out = set()
    shard = "".join("%04d" % ((ino // (10000 ** g)) % 10000) + "/" for g in range(4, -1, -1)).rstrip("/")
    base = Path(c.store) / "n3/data/exports/1" / shard
    if base.exists():
        for d, _, files in os.walk(base):
            out.update(os.path.join(d, f) for f in files)
    return out


def main():
    if sys.platform != "linux" or os.getuid() == 0 or not k.fuse_ok():
        print("NOTRUN: needs Linux FUSE and a non-root user")
        return 77
    work = Path(tempfile.mkdtemp(prefix="k435-", dir=os.environ.get("TMPDIR")))
    c = k.Cluster(work, "k435", (1, 2, 3), dict(os.environ))
    directory = Path(c.store) / "n3/meta/put-session"

    def seals():
        return {p.name for p in directory.glob("*")
                if re.fullmatch("[0-9a-f]{32}", p.name) and p.is_file()}

    def ready():
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})

    try:
        helper = ticket_put.build_helper(root, work / "client-put-ticket")
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        ready()
        assert not seals(), seals()

        mount_session(c, "first", write=True)
        mounted = seals()
        assert len(mounted) == 1, mounted
        first = next(iter(mounted))

        kw = dict(members=3, env=c.env)
        ino = ticket_put.create(helper, c.ports[1], "k435-ended", **kw)
        rc, ended = ticket_put.admit(helper, c.ports[1], ino, work / "ended.bin", **kw)
        assert rc == 0, rc
        fi = list(ended.nodes).index(3)
        finish(c, ended)
        ended_name = ended.wire[:16].hex()
        assert ended_name in seals(), seals()
        assert put_status(c, ended, fi) == ticket_put.STALE

        live_ino = ticket_put.create(helper, c.ports[1], "k435-live", **kw)
        rc, live = ticket_put.admit(helper, c.ports[1], live_ino, work / "live.bin", **kw)
        assert rc == 0, rc

        member = c.procs[3]
        c.stop(3)
        assert member.returncode == 0, member.returncode

        before = seals()
        # A certificate for the still-active session, at a floor for which no
        # FINISH has been committed. It was present when the server starts.
        helper_src = work / "k435cert.c"
        helper_src.write_text(chr(10).join([
            '#include "efs/checksum.h"',
            '#include <stdio.h>',
            '#include <string.h>',
            'int main(int argc,char **argv){',
            ' if(argc!=3)return 2;',
            ' unsigned char b[56]={0}; memcpy(b,"EPF1",4);',
            ' for(int i=0;i<16;i++){unsigned v;if(sscanf(argv[2]+2*i,"%2x",&v)!=1)return 2;b[4+i]=(unsigned char)v;}',
            ' b[23]=9; efs_hash(b,24,b+24);',
            ' FILE *f=fopen(argv[1],"wb"); if(!f)return 1;',
            ' if(fwrite(b,1,sizeof(b),f)!=sizeof(b))return 1;',
            ' return fclose(f)?1:0;',
            '}',
        ]))
        cert_helper = work / "k435cert"
        subprocess.run(["cc", "-I" + str(root / "include"), str(helper_src), str(root / "libefs.a"),
                        "-pthread", "-lm", "-ldl", "-libverbs", "-o", str(cert_helper)], check=True)
        live_name = live.wire[:16].hex()
        live_cert = directory / live_name
        subprocess.run([str(cert_helper), str(live_cert), live_name], check=True)
        live_bytes = live_cert.read_bytes()

        before_fragments = fragments(c, ended.ino)
        c.restart(3)
        ready()
        end = time.monotonic() + 10
        while time.monotonic() < end and (first in seals() or ended_name in seals()):
            time.sleep(.1)
        after = seals()
        print("K435 member 3: seals before restart=%d, after=%d; mounted session %s, ticketed session %s" %
              (len(before) + 1, len(after), "kept" if first in after else "collected",
               "kept" if ended_name in after else "collected"), flush=True)

        # No volatile knowledge or files left on a majority or on the third voter.
        for member_id in (2, 1):
            c.stop(member_id)
            c.restart(member_id)
            ready()
        certs = [Path(c.store) / f"n{i}/meta/put-session" / ended_name for i in (1, 2, 3)]
        end = time.monotonic() + 10
        while time.monotonic() < end and any(p.exists() for p in certs):
            time.sleep(.1)
        assert not any(p.exists() for p in certs), certs
        repeat_finish(c, ended_name)
        assert not any(p.exists() for p in certs)
        statuses = [put_status(c, ended, i) for i in range(3)]
        print("K435 old upload replay statuses:", statuses, flush=True)
        assert statuses == [ticket_put.STALE] * 3, statuses
        assert fragments(c, ended.ino) == before_fragments, "old upload stored a fragment"
        assert live_cert.is_file() and live_cert.read_bytes() == live_bytes, "certificate without committed FINISH was collected"

        known = seals()
        mount_session(c, "second")
        later = seals() - known
        assert len(later) == 1, (known, seals())
        m = k.Mount(c, 1, "reader")
        try:
            fuse(m.path)
            assert (m.path / "k435").read_bytes() == b"k435" * 1024
        finally:
            m.close()
        assert later <= seals(), "a certificate written after startup was collected before the next restart"
        print("K435 controls: certificate without FINISH and later certificate kept; old upload refused", flush=True)

        assert first not in after and ended_name not in after, (
            "K435: restart kept certificates of finished sessions: mounted=%s, ticketed=%s" %
            (first in after, ended_name in after))
        print("PASS K435: finished sessions collected; other certificates and refusals kept")
        return 0
    finally:
        c.stop_all()


if __name__ == "__main__":
    sys.exit(main())
