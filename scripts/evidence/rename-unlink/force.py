#!/usr/bin/env python3
"""python3 force.py <built tree> <out dir> [runs per hold=5]

The race of race.py forced: rename("a","b") on mount A is held inside the leader's rename handler at one of the product's
test holds while mount B unlink()s "b"; then the rename is released. A hold that the rename never reaches is reported
as such. If the unlink does not return within 10 s of starting (it waits for the held rename), the rename is released
first. Recorded per run: both errnos and durations, whether the unlink returned while the rename was held, a and b on
both mounts afterwards, and what the leader and both mounts logged in between.
Three loopback TCP members (tests/k33_daemons.py, the EFS_FAULTS efsd: make tests/faults/efsd), both metadata groups led
by member 3, mount A on member 1, B on member 2. EFS_EVIDENCE_PORTS=lo-hi is required.
"""
import errno, json, os, shutil, sys, tempfile, threading, time
from pathlib import Path

tree, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
RUNS = int(sys.argv[3]) if len(sys.argv) > 3 else 5
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k121_late_entry as le  # noqa: E402

HOOKS = ('EFS_FAULT_RENAME_HOLD_VICTIM_FILE', 'EFS_FAULT_RENAME_HOLD_CAPTURED_FILE',
         'EFS_FAULT_RENAME_HOLD_PINNED_FILE', 'EFS_FAULT_NAME_HOLD_PREPARED_FILE')


def make(path, data):
    with open(path, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def look(path):
    try:
        os.stat(path)
        with open(path, 'rb') as f:
            return f.read(16).decode('latin1')
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


class Call(threading.Thread):
    def __init__(self, fn, *a):
        super().__init__(daemon=True)
        self.fn, self.a, self.result, self.s = fn, a, None, None
        self.start()

    def run(self):
        self.s = time.monotonic()
        try:
            self.fn(*self.a)
            r = 'ok'
        except OSError as e:
            r = errno.errorcode.get(e.errno, str(e.errno))
        self.result = (r, round(time.monotonic() - self.s, 3))


def main():
    assert 'EFS_EVIDENCE_PORTS' in os.environ
    assert k.fuse_ok(), 'FUSE unavailable'
    OUT.mkdir(parents=True)
    work = Path(tempfile.mkdtemp(prefix='efs-force-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    gates = {h: work / h.lower() for h in HOOKS}
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    res = {'tree': str(tree), 'work': str(work), 'runs': [], 'verdict': 'NOTRUN'}
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1, quota='16G',
                    extra_env={h: str(g) for h, g in gates.items()} if n == 3 else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        res['leaders_before'] = c.leader_placement(1)
        ma, mb = k.Mount(c, 1, 'mnta'), k.Mount(c, 2, 'mntb')
        for h, hook in enumerate(HOOKS):
            for n in range(RUNS):
                d = 'h%d-%d' % (h, n)
                a, b = ma.path / d / 'a', ma.path / d / 'b'
                os.mkdir(ma.path / d)
                make(a, b'NEW')
                make(b, b'OLD')
                bb = mb.path / d / 'b'
                marks = [len(x) for x in (c.log(3), ma_log(c, 0), ma_log(c, 1))]
                held0 = le.count(c, hook + ' held')
                os.mkfifo(gates[hook])
                rename = Call(os.rename, a, b)
                end = time.monotonic() + 15
                while rename.is_alive() and le.count(c, hook + ' held') == held0 and time.monotonic() < end:
                    time.sleep(0.02)
                reached = le.count(c, hook + ' held') > held0
                unlink, while_held = None, None
                if reached:
                    unlink = Call(os.unlink, bb)
                    unlink.join(10)
                    while_held = not unlink.is_alive()
                    le.release(c, gates[hook])
                else:
                    gates[hook].unlink()
                rename.join(60)
                if unlink:
                    unlink.join(60)
                assert not rename.is_alive() and not (unlink and unlink.is_alive()), (hook, n, 'a call never returned')
                logs = [x[m:] for x, m in zip((c.log(3), ma_log(c, 0), ma_log(c, 1)), marks)]
                r = {'hook': hook, 'n': n, 'reached': reached, 'rename': rename.result,
                     'unlink': unlink.result if unlink else None, 'unlink_returned_while_held': while_held,
                     'a_on_A': look(a), 'b_on_A': look(b), 'a_on_B': look(mb.path / d / 'a'), 'b_on_B': look(bb),
                     'leader_log': logs[0][-6000:], 'mount_a_log': logs[1][-3000:], 'mount_b_log': logs[2][-3000:]}
                res['runs'].append(r)
                print(hook, n, 'reached' if reached else 'NOT REACHED', 'rename', r['rename'], 'unlink', r['unlink'],
                      'while held', while_held, 'A a=%s b=%s' % (r['a_on_A'], r['b_on_A']),
                      'B b=%s' % r['b_on_B'], flush=True)
        c.check_alive()
        res['verdict'] = 'RUN'
    except BaseException as e:
        res['error'] = repr(e)[-3000:]
        raise
    finally:
        for g in gates.values():
            if g.exists():
                try:
                    le.release(c, g)
                except OSError:
                    pass
        c.stop_all()
        for p in list(c.mount_logs) + sorted(c.dir.glob('n*.log')):
            shutil.copy(p, OUT / p.name)
        (OUT / 'result.json').write_text(json.dumps(res, indent=1))
        print('VERDICT', res['verdict'], work, flush=True)


def ma_log(c, i):
    return c.mount_logs[i].read_text(errors='replace')


main()
