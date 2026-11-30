#!/usr/bin/env python3
"""K211: can two attempts of one publication transaction carry different size claims, and what does fsync() then return?

Run from the root of a tree patched by resend_hooks.py and built (efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/fullwait-client):
  resend_claim.py same     6 servers; a 512 KiB pwrite() + fsync() parks after its PREPAREs; the coordinating server is
                           killed; the client resends under the same id. Control: the claim is not touched.
  resend_claim.py skew     the same, and the resend's pin claims 4096 more (a difference no unpatched build produced).
  resend_claim.py census SECS   3 servers, mounts A and B overwrite one file with multi-chunk pwrite() + fsync() while
                           mount C ftruncate()s it, publications are aborted after PREPARE in windows (so the same id is
                           sent again), and A gives a chunk up now and then (K201 cuts the claim). Counts, over every
                           server's log, the transaction ids attempted twice or more and those with two or more claims.
Prints one RESULT line. Exit 0 unless the run itself broke.
"""
import collections, os, random, re, signal, sys, tempfile, threading, time, traceback
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, mgmt, SLOW  # noqa: E402

KIB = 1024
mode = sys.argv[1]
work = Path(tempfile.mkdtemp(prefix='efs-k211r-', dir=os.environ.get('TMPDIR')))
barrier, skew, giveup = work / 'pub-barrier', work / 'skew', work / 'give-up'
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp', EFS_FAULT_PUB_BARRIER=str(barrier), K211_SKEW=str(skew))
ATTEMPT = re.compile(r'k211 attempt txid=(\w+) epoch=(\d+) claim=(\d+)')
RESEND = re.compile(r'k211 pin-resend txid=(\w+) rc=(-?\d+) epoch=(\d+)/(\d+) claim=(\d+)/(\d+)')
nodes = [1, 2, 3] if mode == 'census' else [1, 2, 3, 4, 5, 6]
c, mounts = None, []


def logs():
    return ''.join(c.log(i) for i in nodes)


def forced():
    place = c.leader_placement(1)
    for g in (0, 2):  # node 2, the first dual-group voter a client sends REPORTs to, leads both (as K43 does)
        if place[g] != c.node_id(2):
            li = next(i for i in nodes if c.node_id(i) == place[g])
            rc, out = mgmt(env, 'raft-step-down', c.ep(li), str(g), str(c.node_id(2)))
            assert rc == 0, out
            end = time.time() + 30 * SLOW
            while place[g] != c.node_id(2) and time.time() < end:
                time.sleep(0.2)
                place = c.leader_placement(1)
    a = Mount(c, 1, 'mnt-a', env=env)
    mounts.append(a)
    fd = os.open(a.path / 'f', os.O_RDWR | os.O_CREAT, 0o644)
    base = b'o' * (512 * KIB)
    assert os.pwrite(fd, base, 0) == len(base)
    os.fsync(fd)
    new = b'n' * (512 * KIB)
    barrier.write_text('prepare\n')
    assert os.pwrite(fd, new, 256 * KIB) == len(new)
    out = []

    def sync():
        t = time.time()
        try:
            os.fsync(fd)
            out.append(('0', time.time() - t))
        except OSError as e:
            out.append((f'errno {e.errno}', time.time() - t))
    th = threading.Thread(target=sync, daemon=True)
    th.start()
    end = time.time() + 12 * SLOW
    while not (work / 'pub-barrier.ready').exists():
        assert time.time() < end, 'nothing parked'
        time.sleep(0.01)
    coord = next(i for i in nodes if 'publication unit parked at prepare' in c.log(i))
    assert coord != 1, 'the mount\'s own server coordinates'
    if mode == 'skew':
        skew.write_text('1\n')
    os.kill(c.procs[coord].pid, signal.SIGKILL)
    c.procs[coord].wait(timeout=10 * SLOW)
    c.procs.pop(coord)
    nodes.remove(coord)
    barrier.unlink()
    th.join(60 * SLOW)
    assert out, 'fsync() did not return'
    os.close(fd)
    b = Mount(c, 3, 'mnt-b', env=env)
    mounts.append(b)
    got = (b.path / 'f').read_bytes()
    exact = got == base[:256 * KIB] + new
    text = logs()
    seen = collections.Counter((m[0], m[1], m[2] == m[3], m[4] == m[5]) for m in RESEND.findall(text))
    mt = a.text()
    print(f'RESULT {mode}: killed server {coord}; fsync {out[0][0]} after {out[0][1]:.1f} s; other mount reads the new '
          f'bytes exact: {exact}; skew taken: {text.count("k211 skew ")}; pin met again (txid, rc, same epoch, same '
          f'claim): ' + (', '.join(f'{t[:8]} rc={r} {e} {cl} x{n}' for (t, r, e, cl), n in sorted(seen.items())) or 'none')
          + f'; report-no-progress {mt.count("report-no-progress")}; report-loop {mt.count("report-loop ")}')


def census(secs):
    k33_daemons.FUSE = Path.cwd() / 'tests/faults/fullwait-client'  # the mount with EFS_FAULTS, for the give-up
    for i, extra in ((1, {'EFS_FAULT_GIVE_UP': str(giveup)}), (2, {}), (3, {})):
        mounts.append(Mount(c, i, f'mnt{i}', env={**env, **extra}))
    a, b, t = mounts
    (a.path / 'f').write_bytes(bytes(256 * KIB))
    stop = threading.Event()
    n = collections.Counter()

    def writer(m, seed):
        r = random.Random(seed)
        fd = os.open(m.path / 'f', os.O_RDWR)
        while not stop.is_set():
            try:
                os.pwrite(fd, bytes([seed]) * (r.randrange(2, 7) * 128 * KIB), r.randrange(0, 24) * 128 * KIB)
                os.fsync(fd)
                n['fsync 0'] += 1
            except OSError as e:
                n[f'errno {e.errno}'] += 1
                try:
                    os.close(fd)  # reports a given-up chunk's error once more
                except OSError:
                    pass
                try:
                    os.truncate(m.path / 'f', 0)  # K201: a truncate on this mount ends the lost byte's error
                    n['truncate after an error'] += 1
                except OSError:
                    pass
                time.sleep(0.05)
                fd = os.open(m.path / 'f', os.O_RDWR)
        try:
            os.close(fd)
        except OSError:
            pass

    def truncater():
        r = random.Random(9)
        while not stop.wait(0.7):
            try:
                os.truncate(t.path / 'f', r.randrange(0, 20) * 128 * KIB)
                n['truncate 0'] += 1
            except OSError as e:
                n[f'truncate errno {e.errno}'] += 1
    ths = [threading.Thread(target=writer, args=(m, s), daemon=True) for m, s in ((a, 1), (b, 2))]
    ths.append(threading.Thread(target=truncater, daemon=True))
    for th in ths:
        th.start()
    end = time.time() + secs
    r = random.Random(3)
    while time.time() < end:
        time.sleep(0.8)
        barrier.write_text('abort\n')
        time.sleep(0.25)
        barrier.unlink()
        if r.random() < 0.5:
            giveup.write_text(f'{r.randrange(0, 24)}\n')
    stop.set()
    for th in ths:
        th.join(60 * SLOW)
    hung = sum(th.is_alive() for th in ths)
    by = collections.defaultdict(list)
    text = logs()
    for tx, epoch, claim in ATTEMPT.findall(text):
        by[tx].append((int(epoch), int(claim)))
    twice = [v for v in by.values() if len(v) > 1]
    resends = RESEND.findall(text)
    print(f'RESULT census {secs} s: transaction ids {len(by)}; attempted twice or more {len(twice)}; of those with two or '
          f'more claims {sum(len({x[1] for x in v}) > 1 for v in twice)}, two or more epochs '
          f'{sum(len({x[0] for x in v}) > 1 for v in twice)}; pin applies that met a standing pin {len(resends)}, of them '
          f'with another claim {sum(m[4] != m[5] for m in resends)}; gave up {a.text().count("fault-give-up ")} chunks; '
          f'calls {dict(sorted(n.items()))}; threads stuck {hung}')


try:
    c = Cluster(work, 'c', list(nodes), env)
    for i in list(nodes):
        c.start(i, join=None if i == 1 else 1)
    for i in nodes:
        c.wait_log(i, rf'formed: {len(nodes)} members', timeout=90)
    if mode == 'census':
        census(int(sys.argv[2]))
    else:
        c.wait_members(list(nodes), len(nodes))
        forced()
except BaseException:
    traceback.print_exc()
    for m in mounts:
        m.closing = True
        m.p.kill()
    raise
finally:
    barrier.unlink(missing_ok=True)
    for m in mounts:
        m.closing = True
        m.close()
    if c:
        c.stop_all()
