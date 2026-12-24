#!/usr/bin/env python3
"""K387: one write()+fsync() of a mount that a member lets hold one (K387_CAP=1) or two (2) connections.

A mount dials through proxies; after 40 s idle each proxy closes a new dial once it holds K387_CAP live ones.
K387_BOTH=1 puts both metadata leaders on member 1. Prints the leaders, write()+fsync(), degraded and down-mark
totals and the delegation polls a second (all, and those asked without parking). Needs
tests/test_k484_mount_full.py (claude/fix-k484) for the proxy and the connect() shim. Not in make test."""
import errno, os, re, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, fuse_ok, payload, place_leaders  # noqa: E402
from test_k484_mount_full import Proxy, SHIM, wait_start  # noqa: E402
from test_mount_silent_member import start, stop_mount  # noqa: E402

CAP = int(os.environ.get('K387_CAP', '1'))
NEXT = b'\x00\x00\x00\x2f\x5f'  # frame header of a delegation query: 46 payload bytes, EFS_MSG_RAFT_MKFS


class Capped(Proxy):
    """cap: close a new dial while this many are live. polls/unparked: delegation polls seen."""
    cap, polls, unparked = 0, 0, 0

    def accept(self):
        import socket
        import threading
        while True:
            a, _ = self.s.accept()
            with self.lock:
                self.dials += 1
                shut = bool(self.cap) and self.live >= self.cap
                if shut:
                    self.closed += 1
                else:
                    self.live += 1
            if shut:
                a.close()
                continue
            b = socket.create_connection(('127.0.0.1', self.port))
            threading.Thread(target=self.up, args=(a, b), daemon=True).start()
            threading.Thread(target=self.down, args=(a, b), daemon=True).start()

    def up(self, a, b):
        tail = b''
        try:
            while True:
                d = a.recv(65536)
                if not d:
                    break
                b.sendall(d)
                tail += d
                at = tail.find(NEXT)
                while at >= 0 and at + 51 <= len(tail):
                    body = tail[at + 5:at + 51]
                    if body[1] == 108 and body[30:38] != b'\xff' * 8:  # DELEGATION_NEXT, not the unmount's kick
                        self.polls += 1
                        self.unparked += body[30:38] == bytes(8) and int.from_bytes(body[38:46], 'big') == 1
                    at = tail.find(NEXT, at + 51)
                tail = tail[-50:] if at < 0 else tail[at:]
        except OSError:
            pass
        import socket
        for x in (a, b):
            try:
                x.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        with self.lock:
            self.live -= 1


def main():
    if not fuse_ok():
        print('NOTRUN (FUSE unavailable)')
        return 77
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    with tempfile.TemporaryDirectory(prefix='k387c-') as d:
        work = Path(d)
        (work / 'c').mkdir()
        c = Cluster(work / 'c', 'k387c', [1, 2, 3], env)
        mount = None
        try:
            c.start(1)
            c.start(2, join=1)
            c.start(3, join=1)
            for n in (1, 2, 3):
                c.wait_log(n, r'raft-host: formed: 3 members')
            c.wait_members([1, 2, 3], 3)
            if os.environ.get('K387_BOTH'):
                place_leaders(c, 1, groups=tuple(c.leader_placement(1)))
            proxies = [Capped(c.ports[n]) for n in (1, 2, 3)]
            (work / 'shim.c').write_text(SHIM)
            subprocess.run(['gcc', '-shared', '-fPIC', '-O1', '-o', str(work / 'shim.so'), str(work / 'shim.c'), '-ldl'],
                           check=True)
            menv = dict(env, LD_PRELOAD=str(work / 'shim.so'),
                        K484_PORTS=','.join(f'{x.port}:{x.front}' for x in proxies))
            p, mnt, text = start(work, 'a', [f'127.0.0.1:{proxies[0].port}'], menv, foreground=True)
            mount = (p, mnt, text)
            assert wait_start(p, mnt, text), 'the mount did not come up'
            time.sleep(40)  # past the idle reap
            for x in proxies:
                x.cap = CAP
            print(f'cap={CAP} leaders={c.leader_placement(1)} held={[x.live for x in proxies]}', flush=True)
            t = time.monotonic()
            err, took, rate = None, 0, (0, 0)
            try:
                with open(mnt / 'w', 'wb') as h:
                    h.write(payload('w', 4 << 20))
                    h.flush()
                    os.fsync(h.fileno())
                    took = time.monotonic() - t
                    # the watcher polls only while the mount holds rights on a file: count with the file open
                    before = sum(x.polls for x in proxies), sum(x.unparked for x in proxies)
                    time.sleep(10)
                    rate = ((sum(x.polls for x in proxies) - before[0]) / 10,
                            (sum(x.unparked for x in proxies) - before[1]) / 10)
            except OSError as e:
                err, took = errno.errorcode.get(e.errno, str(e.errno)), time.monotonic() - t
            log = text()
            print(f'write+fsync {took:.1f} s error={err} degraded={log.count("degraded acknowledgement")} '
                  f'down_marks={len(re.findall("(?<!not )marked down", log))} held={[x.live for x in proxies]} '
                  f'open-file polls/s={rate[0]} unparked/s={rate[1]} leaders_after={c.leader_placement(1)}', flush=True)
            stop_mount(*mount)
            mount = None
            end = text()
            print(f'at unmount: degraded={end.count("degraded acknowledgement")} '
                  f'down_marks={len(re.findall("(?<!not )marked down", end))}', flush=True)
            if os.environ.get('K387_KEEP'):
                Path(os.environ['K387_KEEP'], 'cell.mount.log').write_text(end)
            return 1 if err else 0
        finally:
            if mount:
                stop_mount(*mount)
            c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
