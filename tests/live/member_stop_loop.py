#!/usr/bin/env python3
"""K156 round 4: what a client sees when one member of a loaded cluster stops.

Usage: python3 tests/live/member_stop_loop.py [--stops 20] [--mode term|kill|both]
           [--members 3] [--port-base 18700] [--load-s 4] [--hold-s 3] [--keep]

--mode refuse (tests/faults/efsd only): no stop; per stop one member answers every host-backed request NOT_PRIMARY
without a hint for --hold-s seconds (EFS_FAULT_HOST_NOT_RUNNING_FILE), so the dispatcher's not-running answer is produced live

Run from the root of a tree built with `make all tests/faults/efsd` after
`patch -p1 < tests/live/y3-not-running-diag-v2.patch` (v2 matches the K156 round 6 dispatcher
and lookup wrapper; the original patch no longer applies; the patch only prints
`Y3DIAG-SERVER not-running type=N` when the dispatcher sees a host that is
not running, `Y3DIAG-SERVER lookup-wait` / `lookup-wait-on-stopping` / `lookup-wait-cut-by-stop`, and `Y3DIAG-CLIENT status=N`
for every non-OK inode status a client receives). Starts --members private
efsd daemons on loopback, two efs-fuse mounts (nodes 1 and 2), and runs
LOOKUP, readdir, xattr, create and unlink load through both. Then stops
members in turn --stops times, orderly (SIGTERM) and/or SIGKILL, restarts
each and prints per stop the counts the daemons and clients logged and the
application errors by operation and errno. A summary line per mode follows.
The work directory is deleted unless --keep or a stop left an unexpected
state (the path is printed).
"""
import argparse, collections, errno, os, re, shutil, signal, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from k33_daemons import Cluster, Mount  # noqa: E402


def miss(p):
    try:
        os.stat(p)
    except FileNotFoundError:
        pass  # true absence is the expected answer


def load(path, tag, stop, errs, ops):
    d = path / f'd-{tag}'
    d.mkdir(exist_ok=True)
    for i in range(16):
        (d / f'f{i}').write_bytes(b'x' * 100)
    k = 0

    def do(op, fn):
        try:
            fn()
            ops[op] += 1
        except OSError as e:
            errs[(op, errno.errorcode.get(e.errno, e.errno))] += 1

    while not stop.is_set():
        k += 1
        do('lookup', lambda: os.stat(d / f'f{k % 16}'))
        do('lookup-miss', lambda: miss(d / f'none{k % 8}'))
        do('readdir', lambda: os.listdir(d))
        do('setxattr', lambda: os.setxattr(d / f'f{k % 16}', 'user.y3', b'v%d' % k))
        do('getxattr', lambda: os.getxattr(d / f'f{k % 16}', 'user.y3'))

        def create():
            fd = os.open(d / f'c{k % 32}', os.O_WRONLY | os.O_CREAT, 0o644)
            os.write(fd, b'y' * 64)
            os.close(fd)
        do('create', create)
        if k % 4 == 0:
            do('unlink', lambda: os.unlink(d / f'c{(k // 4) % 32}'))


def scan(text, patterns):
    out = collections.Counter()
    for line in text.splitlines():
        for name, rx in patterns:
            m = re.search(rx, line)
            if m:
                out[name + (':' + m.group(1) if m.groups() else '')] += 1
    return out


PATTERNS = [('server-not-running', r'Y3DIAG-SERVER not-running type=(\d+)'),
            ('server-submit-not-running', r'Y3DIAG-SERVER submit-not-running'),
            ('client-status', r'Y3DIAG-CLIENT status=(\d+)'),
            ('lookup-wait', r'Y3DIAG-SERVER (lookup-wait(?:-on-stopping|-cut-by-stop)?)$'),
            ('create-eio', r'create-eio stage=(\w+)'),
            ('not-primary-no-hint', r'NOT_PRIMARY without hint')]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stops', type=int, default=20)
    ap.add_argument('--mode', default='both', choices=('term', 'kill', 'both', 'refuse'))
    ap.add_argument('--members', type=int, default=3)
    ap.add_argument('--port-base', type=int, default=18700)
    ap.add_argument('--load-s', type=float, default=4.0)
    ap.add_argument('--hold-s', type=float, default=3.0)
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix='efs-y3-stop-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_TEST_')}
    ids = list(range(1, a.members + 1))

    def gate_env(i):
        return {'EFS_FAULT_HOST_NOT_RUNNING_FILE': str(work / f'not-running-{i}')}
    c = Cluster(work, 'c', ids, env, disc_port=a.port_base + 99)
    for h in c.held:
        h.close()
    c.held = []
    c.ports = {i: a.port_base + i for i in ids}
    mounts = []
    stopper = threading.Event()
    threads = []
    errs, ops = collections.Counter(), collections.Counter()
    bad = False
    try:
        c.start(1, extra_env=gate_env(1))
        for i in ids[1:]:
            c.start(i, join=1, extra_env=gate_env(i))
        for i in ids:
            c.wait_log(i, r'(formed: %d members|n=%d formed|membership revision \d+: %d members)'
                       % (a.members, a.members, a.members), timeout=120, run=False)
        for n in (1, 2):
            mounts.append(Mount(c, n, f'm{n}'))
        for m in mounts:
            t = threading.Thread(target=load, args=(m.path, m.path.name, stopper, errs, ops))
            t.start()
            threads.append(t)
        time.sleep(a.load_s)
        for mode in (('term', 'kill') if a.mode == 'both' else (a.mode,)):
            total = collections.Counter()
            total_errs = collections.Counter()
            for s in range(a.stops):
                node = ids[s % len(ids)]
                sizes = {('n', i): len(c.log(i)) for i in ids}
                sizes.update({('m', m.path.name): len(m.text()) for m in mounts})
                errs.clear()
                if mode == 'refuse':
                    # The member keeps running; its dispatcher answers NOT_PRIMARY without a hint (EFS_FAULTS build).
                    gate = work / f'not-running-{node}'
                    gate.touch()
                    time.sleep(a.hold_s)
                    gate.unlink()
                    time.sleep(a.load_s)
                elif mode == 'term':
                    c.expect_exit(node)
                    c.stop(node)
                else:
                    c.expect_exit(node)
                    c.stop(node, signal.SIGKILL)
                if mode != 'refuse':
                    time.sleep(a.load_s / 2)
                    c.restart(node, extra_env=gate_env(node))
                    c.wait_log(node, r'node \d+ listening on', timeout=120)
                    time.sleep(a.load_s)
                cnt = collections.Counter()
                for i in ids:
                    cnt += scan(c.log(i)[sizes[('n', i)]:], PATTERNS)
                for m in mounts:
                    cnt += scan(m.text()[sizes[('m', m.path.name)]:], PATTERNS)
                total += cnt
                total_errs += errs
                print(f'mode={mode} stop={s + 1} node={node} logs={dict(sorted(cnt.items()))} '
                      f'app_errors={dict(sorted(errs.items(), key=str))}', flush=True)
            print(f'SUMMARY mode={mode} stops={a.stops} logs={dict(sorted(total.items()))} '
                  f'app_errors={dict(sorted(total_errs.items(), key=str))} ops_ok={dict(ops)}', flush=True)
    except BaseException:
        bad = True
        raise
    finally:
        stopper.set()
        for t in threads:
            t.join(timeout=60)
        for m in mounts:
            m.close()
        c.stop_all()
        if a.keep or bad:
            print(f'kept {work}', flush=True)
        else:
            shutil.rmtree(work, ignore_errors=True)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
