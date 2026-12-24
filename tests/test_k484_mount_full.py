#!/usr/bin/env python3
"""K484: a mount while members are at their connection limit (a dial closed before a reply byte).

A proxy stands in front of each of three members. A preloaded connect() in the mount only turns every dial to a member's
port into one to its proxy (the node table and the membership record stay as they are), and the proxy can close it as a
member at its limit does. Cases (arguments; default all, one cluster):

  discovery   the first dial is closed: the mount comes up
  declare     the first protocol-check dial of every member is closed: the mount comes up
  full        every dial is closed: the mount fails inside its start bound and names the connection limit
  late        members close every dial after the start ended: the mount holds a connection to every member, and a
              write()+fsync() is acknowledged on all three
  hold        the member that leads every group closes every dial after the protocol check's: the background mount waits
              its start bound, then fails naming that member
  hold-other  the same member closes, but leads no group: the same result
  hold-recovers  the leading member closes for 10 s and then takes dials again: the mount comes up
  full-daemon  full, without -f: the mount's own message, not the parent's "did not start serving"

Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import errno, os, re, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, SLOW, fuse_ok, mgmt, payload  # noqa: E402
from test_mount_silent_member import mounted, start, stop_mount  # noqa: E402

SHIM = r'''
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int connect(int fd, const struct sockaddr *a, socklen_t len)
{
    static int (*real)(int, const struct sockaddr *, socklen_t);
    if (!real)
        real = (int (*)(int, const struct sockaddr *, socklen_t))dlsym(RTLD_NEXT, "connect");
    const char *map = getenv("K484_PORTS"); /* "member:proxy,..." */
    struct sockaddr_in in;
    if (map && a && a->sa_family == AF_INET && len == sizeof(in)) {
        memcpy(&in, a, sizeof(in));
        for (const char *p = map; p; p = strchr(p, ',') ? strchr(p, ',') + 1 : NULL) {
            unsigned from, to;
            if (sscanf(p, "%u:%u", &from, &to) == 2 && ntohs(in.sin_port) == from) {
                in.sin_port = htons(to);
                return real(fd, (const struct sockaddr *)&in, len);
            }
        }
    }
    return real(fd, a, len);
}
'''
START_S = 40.0 * SLOW   # the mount's own start bound is 35 s (EFS_BOOT_BOUND_MS)


# frame head of a session command: 24 (type byte + group byte + 22 command bytes), EFS_MSG_RAFT_MKFS; view and create
SESSION = b'\x00\x00\x00\x18\x5f'


class Proxy:
    """One member's front. closes: numbers of the dials to close (1 is the first); full: close every dial. live: open connections."""
    def __init__(self, port):
        self.port, self.closes, self.full, self.live, self.dials, self.closed = port, (), False, 0, 0, 0
        self.mute = False   # close a conn that carries a session command: accepted, never answered
        self.lock = threading.Lock()
        self.s = socket.socket()
        self.s.bind(('127.0.0.1', 0))
        self.s.listen(128)
        self.front = self.s.getsockname()[1]
        threading.Thread(target=self.accept, daemon=True).start()

    def reset(self):
        self.closes, self.full, self.dials, self.closed, self.mute = (), False, 0, 0, False

    def accept(self):
        while True:
            a, _ = self.s.accept()
            with self.lock:
                self.dials += 1
                shut = self.full or self.dials in self.closes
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

    def pipe(self, src, dst):
        try:
            while True:
                d = src.recv(65536)
                if not d or self.mute and SESSION in d:
                    break
                dst.sendall(d)
        except OSError:
            pass
        for x in (src, dst):
            try:
                x.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def up(self, a, b):
        self.pipe(a, b)
        with self.lock:
            self.live -= 1

    def down(self, a, b):
        self.pipe(b, a)


def wait_start(p, mnt, text):
    end = time.monotonic() + START_S + 10
    while time.monotonic() < end:
        if mounted(mnt) and 'fuse serving' in text():
            return True
        if p.poll() not in (None, 0):
            return False
        time.sleep(0.05)
    return False


def lead_on(c, member):
    """Member `member` leads every group, so which group owns the mount's random session does not matter."""
    by = {c.node_id(i): i for i in (1, 2, 3)}
    want, end, lead = c.node_id(member), time.monotonic() + 30 * SLOW, {}
    while time.monotonic() < end:
        _, out = mgmt(c.env, 'raft-status', c.ep(1))
        lead = {int(g): int(n) for g, n in re.findall(r' group(\d+)=node(\d+)', out) if int(n)}
        if len(lead) == 2 and all(n == want for n in lead.values()):   # both groups must name a leader
            return lead
        for g, n in lead.items():
            if n != want:   # a refusal (the target not caught up) is asked again
                mgmt(c.env, 'raft-step-down', c.ep(by[n]), str(g), str(want))
        time.sleep(0.2)
    raise AssertionError(f'member {member} does not lead every group: {lead}')


def case(name, work, proxies, env, c):
    for x in proxies:
        x.reset()
    if name.startswith('hold'):
        print(f'{name}: leaders before the mount {lead_on(c, 1 if name == "hold-other" else 3)}', flush=True)
    if name == 'discovery':
        proxies[0].closes = (1,)
    elif name == 'declare':   # the first front's first dial is discovery: close the check's dial of every member
        proxies[0].closes, proxies[1].closes, proxies[2].closes = (2,), (1,), (1,)
    elif name.startswith('full'):
        for x in proxies:
            x.full = True
    elif name.startswith('hold'):
        proxies[2].closes = range(2, 1 << 30)
    elif name == 'mute':
        for x in proxies:
            x.mute = True
    back = threading.Timer(10, setattr, (proxies[2], 'closes', ())) if name == 'hold-recovers' else None
    if back:
        back.start()
    t0 = time.monotonic()
    p, mnt, text = start(work, name, [f'127.0.0.1:{proxies[0].port}'], env, foreground=name not in ('hold', 'hold-other', 'full-daemon', 'mute'))
    try:
        up = wait_start(p, mnt, text)
        took = round(time.monotonic() - t0, 2)
        held = [x.live for x in proxies]
        rc = p.poll()
        last = [line for line in text().splitlines() if line.strip()][-1:]
        print(f'{name}: up={up} in {took} s exit={rc} held per member={held} closed={[x.closed for x in proxies]} '
              f'last line: {last}', flush=True)
        if name == 'mute':
            said = [line for line in text().splitlines() if 'Could not establish the mount session' in line]
            print(f'{name}: exit={rc} message={said}', flush=True)
            assert not up and rc not in (None, 0), 'a mount whose session request is never answered did not fail'
            # the loop starts no try that would not fit: the end is at least 34 s - a try (~4 s) - a pause (0.8 s)
            assert 28 <= took <= START_S, f'ended after {took} s, not inside the start bound'
            assert said and 'accepted a connection' in said[0], 'the message does not say the members were held'
            assert all(f'node {c.node_id(n)} (' in said[0] for n in (1, 2, 3)), 'the message does not name the members'
            return
        if name.startswith('full') or name in ('hold', 'hold-other'):
            said = [line for line in text().splitlines() if 'connection limit' in line]
            print(f'{name}: exit={rc} message={said}', flush=True)
            assert not up and rc not in (None, 0), 'a mount with a member closing every dial did not fail'
            assert took <= START_S, f'failed after {took} s, past the start bound'
            assert 'connection limit' in text(), 'the message does not name the connection limit'
            assert 'upgrade' not in text(), 'full members were reported as an old protocol'
            assert 'did not start serving' not in text(), 'the parent ran out of time before the child said why'
            if name.startswith('hold'):   # the mount's own last word, not node_cache's diagnostic line
                assert 'efs-fuse: node 3 is at its connection limit' in text(), 'the message does not name the member'
                assert took >= 30, f'gave up after {took} s, inside the start bound'
            return
        assert up, f'the mount did not come up: {last}'
        if back:
            assert took >= 10, f'up after {took} s, while the member was still closing'
        if name == 'late':
            for x in proxies:
                x.full = True
            data = payload('late', 4 << 20)
            err = None
            try:
                with open(mnt / 'late', 'wb') as h:
                    h.write(data)
                    h.flush()
                    os.fsync(h.fileno())
            except OSError as e:
                err = errno.errorcode.get(e.errno, str(e.errno))
            deg = len(re.findall(r'degraded acknowledgement', text()))
            print(f'{name}: held per member after write()+fsync()={[x.live for x in proxies]} degraded={deg} write/fsync/close error={err}', flush=True)
            assert err is None, f'write()+fsync() failed with {err}; connections held at the end of the start: {held}'
            assert deg == 0, f'{deg} stripes acknowledged on two of three members; held at the end of the start: {held}'
            assert all(held), f'the started mount holds no connection to a member: {held}'
            assert (mnt / 'late').read_bytes() == data
    finally:
        if back:
            back.cancel()
        for x in proxies:
            x.reset()
        stop_mount(p, mnt, text)
        if os.environ.get('K484_KEEP'):   # the mount log of each case, kept for reading a red
            Path(os.environ['K484_KEEP'], f'{name}.mount.log').write_text(text())


def main():
    if not fuse_ok():
        print('NOTRUN (FUSE unavailable)')
        return 0
    cases = sys.argv[1:] or ['discovery', 'declare', 'full', 'full-daemon', 'hold', 'hold-other', 'hold-recovers', 'mute', 'late']
    env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'   # the proxy carries the data
    failed = []
    with tempfile.TemporaryDirectory(prefix='k484-') as d:
        work = Path(d)
        (work / 'c').mkdir()
        c = Cluster(work / 'c', 'k484', [1, 2, 3], env)
        c.start(1)
        c.start(2, join=1)
        c.start(3, join=1)
        for n in (1, 2, 3):
            c.wait_log(n, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        proxies = [Proxy(c.ports[n]) for n in (1, 2, 3)]
        (work / 'shim.c').write_text(SHIM)
        subprocess.run(['gcc', '-shared', '-fPIC', '-O1', '-o', str(work / 'shim.so'), str(work / 'shim.c'), '-ldl'], check=True)
        mount_env = dict(env, LD_PRELOAD=str(work / 'shim.so'),
                         K484_PORTS=','.join(f'{x.port}:{x.front}' for x in proxies))
        try:
            for name in cases:
                try:
                    case(name, work, proxies, mount_env, c)
                    print(f'ok    {name}', flush=True)
                except (AssertionError, OSError) as e:
                    failed.append(name)
                    print(f'FAIL  {name}: {e}', flush=True)
        finally:
            c.stop_all()
    print(f'{len(failed)} of {len(cases)} cases failed: {failed}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
