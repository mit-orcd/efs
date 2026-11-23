#!/usr/bin/env python3
"""K161: every operation that uses a directory at once, while its cross-group MKDIR is DECIDED but not yet RESOLVED (a live, held window).

Fault build (`make tests/faults/symlink-replay-client tests/faults/efsd`), FUSE, TMPDIR on the test host. 3 loopback members, one mount,
EFS_FAULT_DIR_SPREAD_MIN=4 (the base directory is made HASHED with 8 seed files first: a directory below the threshold is LOCAL and its mkdirs are one-group, never deferred; with the old 64 the first operation's 48 attempts never reached it), EFS_FAULT_MKDIR_HOLD_RESOLVE_FILE=<fifo>. While the FIFO exists a cross-group MKDIR replies once its DECIDE COMMIT is
durable and its RESOLVEs wait for the FIFO (src/server/raft_host.c, host_fault_resolve_defer); the new directory is an intent on its group.
For every operation in K161_OPS (default: create,mkdir,rename,link,symlink,readdir,rmdir,chmod,utimens,setxattr,listxattr), K161_ROUNDS rounds
(default 6): mkdir d until a mkdir is deferred (the log shows `host-fault: ...MKDIR_HOLD_RESOLVE_FILE held`), run the operation on d in a thread,
give it K161_WAIT seconds (default 1.5), then release the FIFO and join. The operation must succeed, either at once (served from the decided intent)
or after the release (the apply answered BUSY and the client retried): ENOENT or any other errno is a failure. Holds stay under 5 s (recovery resolves an old decision).
Prints `K161H {json}` (per operation: rounds, deferred, served_while_held, failures) and exits 1 on a failure, 2 (and a `K161H NOTRUN <op>` line) if any operation had no deferred mkdir."""
import errno, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

HOLD = 'EFS_FAULT_MKDIR_HOLD_RESOLVE_FILE'
TOKEN = 'host-fault: %s held' % HOLD
OPS = os.environ.get('K161_OPS', 'create,mkdir,rename,link,symlink,readdir,rmdir,chmod,utimens,setxattr,listxattr').split(',')
ROUNDS = int(os.environ.get('K161_ROUNDS', '6'))
WAIT = float(os.environ.get('K161_WAIT', '1.5'))


def run_op(op, d, src):
    if op == 'create': os.close(os.open(d / 't', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    elif op == 'mkdir': os.mkdir(d / 'e')
    elif op == 'rename': os.rename(src, d / 'g')
    elif op == 'link': os.link(src, d / 'l')
    elif op == 'symlink': os.symlink('x', d / 's')
    elif op == 'readdir': os.listdir(d)
    elif op == 'rmdir': os.rmdir(d)
    elif op == 'chmod': os.chmod(d, 0o700)
    elif op == 'utimens': os.utime(d, ns=(1_000_000_000, 2_000_000_000))
    elif op == 'setxattr': os.setxattr(d, 'user.k161', b'v')
    elif op == 'listxattr': os.listxattr(d)
    else: raise SystemExit('unknown op ' + op)


def release(gate):
    if gate.exists():  # a non-blocking read-write open frees every parked holder; the unlink ends the gate
        fd = os.open(gate, os.O_RDWR | os.O_NONBLOCK); gate.unlink(); os.close(fd)


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k161h-', dir=os.environ.get('TMPDIR')))
    gate = work / 'resolve.fifo'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4', **{HOLD: str(gate)})
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    logs = lambda: ''.join(c.last_run(i) for i in (1, 2, 3))
    res, bad, rc = {}, [], 2
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
        m = k.Mount(c, 1, 'mnt', env=env)
        base = m.path / 'k161h'; base.mkdir()
        for i in range(8): (base / ('seed%d' % i)).write_bytes(b'x')
        for op in OPS:
            r = res[op] = dict(rounds=0, deferred=0, served_while_held=0, failures=0)
            for i in range(ROUNDS * 8):  # a mkdir that is not cross-group is not deferred: try again with a fresh name
                if r['deferred'] >= ROUNDS:
                    break
                d, src = base / ('%s-%d' % (op, i)), base / ('s-%s-%d' % (op, i))
                if op in ('rename', 'link'):
                    os.close(os.open(src, os.O_WRONLY | os.O_CREAT, 0o644))
                os.mkfifo(gate)
                seen = logs().count(TOKEN)
                os.mkdir(d)
                deferred = False
                end = time.monotonic() + 0.5  # the holder thread logs a moment after the mkdir reply
                while time.monotonic() < end and not deferred:
                    deferred = logs().count(TOKEN) > seen
                    time.sleep(0.01)  # the poll cadence of k33_daemons.wait_log
                if not deferred:
                    release(gate); continue
                r['deferred'] += 1
                out = {}
                def go():
                    try: run_op(op, d, src); out['ok'] = True
                    except OSError as e: out['errno'] = errno.errorcode.get(e.errno, e.errno)
                t = threading.Thread(target=go, daemon=True); t.start(); t.join(timeout=WAIT)
                if not t.is_alive():
                    r['served_while_held'] += 1
                release(gate); t.join(timeout=30)
                r['rounds'] += 1
                if not out.get('ok'):
                    r['failures'] += 1
                    bad.append(dict(op=op, i=i, out=out or 'stuck', alive=t.is_alive()))
        out = dict(ops=OPS, results=res, failures=len(bad), first=bad[:5], load=os.getloadavg()[0])
        print('K161H ' + json.dumps(out), flush=True)
        notrun = [op for op, v in res.items() if not v['deferred']]
        for op in notrun: print('K161H NOTRUN %s: no mkdir was deferred in %d attempts' % (op, ROUNDS * 8), flush=True)
        rc = 1 if bad else (2 if notrun else 0)
        m.close()
    finally:
        release(gate)
        c.stop_all()
        if os.environ.get('K161_KEEP'): print('K161H kept', work)
        else: subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)])
    return rc


if __name__ == '__main__':
    sys.exit(main())
