#!/usr/bin/env python3
"""txnbatch piece 4: create(2) by transaction on three loopback members, with a mount.

Usage: python3 scripts/evidence/txnbatch/create_batch.py [TREE]   (TREE: a built tree, default this checkout)
N (default 50) sets the calls per case, RACE (default 40) the names of the create race.

Node 1 leads both raft groups; one mount on node 1 (a second on node 2 for the race). Every call is
open(O_CREAT|O_EXCL|O_WRONLY) and close, timed one at a time; each case prints the median, p10 and p90 in microseconds.

Cluster 1 (EFS_FAULT_DIR_SPREAD_MIN=4, expiry off): directories split after four entries.
  H    a file whose name's dir lane is in the other raft group and not yet used, in a HASHED directory: the create is
       a transaction (host_hashed_create_txn without a birth, 7 PREPAREs). Each lane's first use counts, so the names
       are spread over several directories.
Cluster 2 (expiry on, one folder policy): every regular file made is an expiry birth.
  E1   a file in the folder with the policy (1 source: 8 PREPAREs and the expiry record and index)
  E20  a file 20 folders below it (21 sources: 50 PREPAREs, two rounds of 32 with the fix)
  mkdir as a control (not changed).
Race (cluster 2, under the policy): RACE names; a mount on node 1 and a mount on node 2 create the same name with O_EXCL
at once. Exactly one call returns 0 and the other -1 EEXIST, and the name is a regular file. Afterwards every name is
used again: unlinked, created again with O_EXCL and unlinked (each call returns 0), so no PREPARE of the losing
transaction stays in the way (a held intent answers BUSY). Exit 0 when every check holds."""
import errno, os, re, socket, statistics, struct, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402

N = int(os.environ.get('N', '50'))
RACE = int(os.environ.get('RACE', '40'))
DIR_FINISH = 3  # as tests/test_k189_name_matrix.py
ACCES = -16


def summary(label, xs):
    xs = sorted(xs)
    q = statistics.quantiles(xs, n=10)
    print('%s: n=%d median=%.0f us p10=%.0f p90=%.0f' % (label, len(xs), statistics.median(xs), q[0], q[-1]), flush=True)


def lane(name):
    """the name's dir lane (as tests/test_k154_foreign_retry.py); an odd lane is in the directory's other group"""
    h = 2166136261
    for b in name.encode():
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h % 64


def create(p):
    fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    os.close(fd)


def timed_creates(paths):
    out = []
    for p in paths:
        t0 = time.perf_counter()
        create(p)
        out.append((time.perf_counter() - t0) * 1e6)
    return out


def wait(what, pred, timeout=60):
    end = time.time() + timeout * k.SLOW
    while not pred():
        assert time.time() < end, what + ' timed out'
        time.sleep(0.2)


def cluster(work, name, env):
    c = k.Cluster(work, name, (1, 2, 3), env)
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    print('leaders', k.place_leaders(c, 1, groups=(0, 2), timeout=15), flush=True)
    return c


# The operator folder policy through the trusted-client RPC, as tests/test_expiry_policy_live.py does.
HELLO = struct.pack('>IB', 17, 165) + b'EFSP' + struct.pack('=IQQ', 26, 0, 0)


def exact(s, n):
    out = b''
    while len(out) < n:
        part = s.recv(n - len(out))
        assert part, 'short reply'
        out += part
    return out


def rpc(c, tag, ino, extra=b'', accepted=(0,)):
    payload = bytes((0 if ino & 1 else 2, tag)) + struct.pack('>QQ', ino, 1) + extra
    end = time.time() + 20 * k.SLOW
    while True:
        for i in sorted(c.ports):
            with socket.create_connection(('127.0.0.1', c.ports[i]), timeout=15) as s:
                s.sendall(HELLO)
                exact(s, struct.unpack('>I', exact(s, 4))[0])
                s.sendall(struct.pack('>IB', len(payload) + 1, 95) + payload)
                reply = exact(s, struct.unpack('>I', exact(s, 4))[0])
            assert reply[0] == 96 and len(reply) == 33, reply
            rc, _, index, _, _ = struct.unpack('=iiQQQ', reply[1:])
            if rc in accepted:
                return rc, index
            assert rc in (-13, -15), (tag, ino, rc)
        assert time.time() < end, ('request did not settle', tag, ino)
        time.sleep(0.1)


def folder_policy(c, ino, ttl_s):
    rc, rev = rpc(c, 60, ino, accepted=(0, ACCES))
    assert rc == 0, ('folder policy read', rc)
    extra = struct.pack('>IQQQB', 0, rev, int(ttl_s * 1e9), int(ttl_s * 10 * 1e9), 1)
    return rpc(c, 58, ino, extra=extra)[0]


def expiry_on(c, env):
    rc, out = k.mgmt(env, 'expiry-policy', c.ep(1), 'cluster', 'set', 'on', '0')
    assert rc == 0 and 'expiry=on' in out, out

    def on(i):
        rc, out = k.mgmt(env, 'gc-status', c.ep(i))
        return rc == 0 and re.search(r'\bexpiry_enabled=1\b', out)
    wait('every node sees the expiry policy on', lambda: all(on(i) for i in (1, 2, 3)))


def hashed_case(base):
    """N creates, each the first use of an odd lane in a HASHED directory; returns the times"""
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_EXPIRY'))}
    # the serve file is never made (migration not held); setting it prints the `dir step` lines, as tests/test_k189_name_matrix.py
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4', EFS_FAULT_DIR_SERVE_FILE=str(base / 'hold-migration'))
    c = cluster(base, 'h', env)
    try:
        m = k.Mount(c, 1, 'mnt')
        names, d = [], 0
        while len(names) < N:
            dirs = m.path / ('hd%d' % d)
            d += 1
            dirs.mkdir()
            ino = os.stat(dirs).st_ino
            for x in [x for x in ('seed-%d' % i for i in range(4096)) if lane(x) % 2 == 0][:5]:
                create(dirs / x)
            wait('directory %d split' % ino, lambda: sum(c.log(i).count('dir step kind=%d ino=%d rc=0' % (DIR_FINISH, ino))
                                                      for i in (1, 2, 3)) >= 3)
            fresh = {}  # one name per odd lane: each create is that lane's first use
            for x in ('h%d-%d' % (d, i) for i in range(4096)):
                if lane(x) % 2 == 1:
                    fresh.setdefault(lane(x), x)
            names += [dirs / x for x in sorted(fresh.values())][:N - len(names)]
        t = timed_creates(names)
        ok = all(os.path.isfile(p) for p in names)
        return t, ok
    finally:
        c.stop_all()


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    base = Path(tempfile.mkdtemp(prefix='efs-txnbatch-cr-', dir=os.environ.get('TMPDIR')))
    ok = True
    th, hok = hashed_case(base)
    summary('H create in a HASHED directory, the first use of a lane in the other group', th)
    ok = ok and hok
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_EXPIRY'))}
    env['EFS_TRANSPORT'] = 'tcp'
    c = cluster(base, 'e', env)
    try:
        m = k.Mount(c, 1, 'mnt')
        pol = m.path / 'pol'
        pol.mkdir()
        deep = pol
        for i in range(20):
            deep = deep / ('a%d' % i)
            deep.mkdir()
        expiry_on(c, env)
        assert folder_policy(c, os.stat(pol).st_ino, 3600) == 0
        e1 = [pol / ('e1-%d' % i) for i in range(N)]
        e20 = [deep / ('e20-%d' % i) for i in range(N)]
        summary('E1 create one folder below the policy (a birth, 1 source)', timed_creates(e1))
        summary('E20 create 20 folders below the policy (a birth, 21 sources)', timed_creates(e20))
        ok = ok and all(os.path.isfile(p) for p in e1 + e20)
        # the births have a deadline: their expiry record answers a revision
        ok = ok and rpc(c, 61, os.stat(e1[0]).st_ino)[1] >= 1
        mk = m.path / 'mk'
        mk.mkdir()
        t = []
        for i in range(N):
            t0 = time.perf_counter()
            os.mkdir(mk / ('m%d' % i))
            t.append((time.perf_counter() - t0) * 1e6)
        summary('mkdir', t)

        m2 = k.Mount(c, 2, 'm2')
        race = pol / 'race'
        race.mkdir()
        bad = 0
        for i in range(RACE):
            res, gate = {}, threading.Barrier(2)

            def go(p, key):
                gate.wait()
                try:
                    create(p)
                    res[key] = 0
                except OSError as x:
                    res[key] = x.errno
            ts = [threading.Thread(target=go, args=(race / ('r%d' % i), 'a')),
                  threading.Thread(target=go, args=(m2.path / 'pol' / 'race' / ('r%d' % i), 'b'))]
            for x in ts:
                x.start()
            for x in ts:
                x.join(60)
            if sorted(res.values()) != [0, errno.EEXIST] or not os.path.isfile(race / ('r%d' % i)):
                print('FAIL race %d: %r' % (i, res))
                bad += 1
        print('race: %d names, %d bad' % (RACE, bad), flush=True)
        after_bad = 0
        for i in range(RACE):
            p = race / ('r%d' % i)
            try:
                os.unlink(p)
                create(p)
                os.unlink(p)
            except OSError as x:
                print('FAIL after the race %d: %s' % (i, x))
                after_bad += 1
        left = sorted(os.listdir(race))
        print('after the race: %d calls failed, names left %r' % (after_bad, left), flush=True)
        ok = ok and not bad and not after_bad and not left
    finally:
        c.stop_all()
    if not ok:
        print('FAIL: a created name, an expiry record or a race check is wrong')
    print('RESULT', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


sys.exit(main())
