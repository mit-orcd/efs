#!/usr/bin/env python3
"""K520: how the lock that a same-mount holder could not release is cleared, if at all.

Run like stall.py:  python3 -u scripts/evidence/k520/stuck.py MODE    (MODE: wait | sigkill | mount | plain)
16 processes of mount w wait in flock() for x; the holder on w calls LOCK_UN, closes and exits. At 20 s: 'wait' does
nothing more, 'sigkill' kills the 16 waiters, 'mount' kills this run's own efs-fuse of w. Every 5 s mount h asks
flock(x, LOCK_EX|LOCK_NB) until it gets it or 330 s have passed.
'plain' is the control: no waiters and no LOCK_UN, the holder keeps x and the efs-fuse of w is killed at 20 s.
"""
import errno, fcntl, json, os, signal, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, 'tests')
sys.path.insert(0, 'scripts/evidence/k520')
import k33_daemons as k  # noqa: E402
from stall import Actor  # noqa: E402


def free(path):
    """True, False (held), or the errno name when the open or the lock call fails otherwise."""
    try:
        fd = os.open(path, os.O_RDWR)
    except OSError as e:
        return 'open ' + errno.errorcode[e.errno]
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return True
    except BlockingIOError:
        return False
    except OSError as e:
        return 'flock ' + errno.errorcode[e.errno]
    finally:
        os.close(fd)


def main():
    mode = sys.argv[1]
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    work = Path(tempfile.mkdtemp(prefix='efs-k520-', dir=os.environ['TMPDIR']))
    c = k.Cluster(work, 'k520', [1, 2, 3], env)
    actors, m = [], None
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        h = Path(k.Mount(c, 2, 'h').path)
        m = k.Mount(c, 1, 'w')
        (m.path / 'x').write_bytes(b'0' * 4096)
        holder = Actor('flock', m.path / 'x', 'hold')
        assert holder.wait('ready', 30)
        actors = [Actor('flock', m.path / 'x', 'wait') for _ in range(0 if mode == 'plain' else 16)]
        for a in actors:
            assert a.wait('ready', 30)
        time.sleep(3)
        t0 = time.monotonic()
        if mode != 'plain':
            holder.go()                              # LOCK_UN
        r = holder.wait('done', 10 if mode != 'plain' else 0)
        print(json.dumps({'mode': mode, 'unlock': r[1] if r else ('not asked' if mode == 'plain' else 'hung'), 'free_after_unlock': free(h / 'x')}), flush=True)
        if mode != 'plain':
            holder.p.kill(); holder.p.wait(10)       # close and exit
        acted, seen_returns = False, 0
        while time.monotonic() - t0 < 330:
            t = round(time.monotonic() - t0)
            if t >= 20 and not acted:
                acted = True
                if mode == 'sigkill':
                    for a in actors:
                        a.p.send_signal(signal.SIGKILL)
                    time.sleep(5)
                    print(json.dumps({'t': 25, 'killed_exited': sum(a.p.poll() is not None for a in actors),
                                      'states': sorted({a.state() for a in actors})}), flush=True)
                elif mode in ('mount', 'plain'):
                    m.p.kill(); m.p.wait(30)
                    subprocess.run(['fusermount3', '-uz', str(m.path)], capture_output=True)
                    print(json.dumps({'t': t, 'efs_fuse': 'killed'}), flush=True)
            results = [a.line('done')[1] for a in actors if a.line('done')]
            first = sorted(a.line('done')[0] for a in actors if a.line('done') and a.line('done')[1] == 'done 0')
            if mode == 'wait' and first:
                print(json.dumps({'lock_freed_itself_after_s': round(first[0] - t0)}), flush=True)
                break
            if len(results) != seen_returns:
                seen_returns = len(results)
                print(json.dumps({'t': t, 'waiters_returned': {x: results.count(x) for x in set(results)}}), flush=True)
            state = free(h / 'x')
            if isinstance(state, str):
                print(json.dumps({'t': t, 'h_error': state}), flush=True)
            if state is True:
                print(json.dumps({'t': round(time.monotonic() - t0), 'free_from_h': True}), flush=True)
                break
            time.sleep(1 if mode == 'wait' else 5)
        else:
            print(json.dumps({'t': 330, 'free_from_h': False}), flush=True)
    finally:
        if actors == [] and m:
            holder.p.kill()
        if m:
            m.p.kill(); m.p.wait(30)
            subprocess.run(['fusermount3', '-uz', str(m.path)], capture_output=True)
            c.mounts.remove(m)
            m.log.close()
        for a in actors:
            a.p.kill()
        c.stop_all()
    print('DONE')


if __name__ == '__main__':
    main()
