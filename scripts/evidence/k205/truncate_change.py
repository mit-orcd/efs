#!/usr/bin/env python3
"""python3 truncate_change.py <built tree> <group 0|2> <transfer|stop> <runs> [stop seconds 10]

K204. Three private members, one mount through member 1, group 0 led by member 1 and group 2 by member 2 before each
run. The file's inode is in group 0, its chunk lanes alternate between groups 0 and 2. A run: one thread loops
pwrite(2 MiB at 0), fsync(), ftruncate(4096) while the leader of <group> changes once: `transfer` = operator
step-down to another member, `stop` = SIGSTOP of that leader for the given time, then SIGCONT. Every call that
returned an errno or took 1 s or more is reported with start, duration, the file size right after (fstat, and stat on a
fresh mount for a failed ftruncate()). FAIL = any errno. EFS_K205_PORTS=lo-hi bounds the listeners. Linux, FUSE.
Build first: make all tests/faults/efsd (after scripts/evidence/k205/trace_forward.py for the member lines).
"""
import errno, json, os, re, signal, socket, sys, tempfile, threading, time
from datetime import datetime, timezone
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
GROUP, MODE, RUNS = int(sys.argv[2]), sys.argv[3], int(sys.argv[4])
SECONDS = float(sys.argv[5]) if len(sys.argv) > 5 else 10
assert GROUP in (0, 2) and MODE in ('transfer', 'stop')
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, mgmt, payload, place_leaders  # noqa: E402

if os.environ.get('EFS_K205_PORTS'):
    first, last = (int(x) for x in os.environ['EFS_K205_PORTS'].split('-'))
    pool = iter(range(first, last + 1))

    def free_port(host=k33_daemons.HOST, udp=False):
        for port in pool:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind((host, port))
                except OSError:
                    continue
            return port
        raise AssertionError('EFS_K205_PORTS exhausted')

    k33_daemons.free_port = free_port


def utc():
    return datetime.now(timezone.utc).strftime('%H:%M:%S.%f')[:-3]


KEEP = re.compile(r'forward-slow(?!.*cmd=4[01] )|truncate-end|became leader|leader steps down|marked down')
assert fuse_ok(), 'FUSE unavailable'
SIZE, CUT = 2 << 20, 4096
work = Path(tempfile.mkdtemp(prefix=f'efs-k204t-{GROUP}-{MODE}-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 's', [1, 2, 3], env)
body = payload('f', SIZE)
summary = {'group': GROUP, 'mode': MODE, 'runs': 0, 'calls': {}, 'errno': {}, 'longest_ftruncate_s': 0,
           'work': str(work)}
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='32G')
    c.wait_members([1, 2, 3], 3, timeout=120)
    place_leaders(c, 1, groups=(0,))
    place_leaders(c, 2, groups=(2,))
    m = Mount(c, 1, 'mnt')
    fd = os.open(m.path / 'f', os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    summary['ino'] = os.fstat(fd).st_ino
    for run in range(1, RUNS + 1):
        place_leaders(c, 1, groups=(0,), timeout=60)
        place_leaders(c, 2, groups=(2,), timeout=60)
        old = c.leader_placement(1)[GROUP]
        new = next(i for i in (3, 1, 2) if i != old)
        done, warm = threading.Event(), threading.Event()
        odd, counts = [], {'pwrite': 0, 'fsync': 0, 'ftruncate': 0}
        began = time.monotonic()

        def loop():
            while not done.is_set():
                for name, fn in (('pwrite', lambda: os.pwrite(fd, body, 0)), ('fsync', lambda: os.fsync(fd)),
                                 ('ftruncate', lambda: os.ftruncate(fd, CUT))):
                    at, wall = time.monotonic(), utc()
                    try:
                        got, e = fn(), None
                    except OSError as x:
                        got, e = None, errno.errorcode.get(x.errno, x.errno)
                    took = time.monotonic() - at
                    counts[name] += 1
                    if name == 'ftruncate':
                        summary['longest_ftruncate_s'] = round(max(summary['longest_ftruncate_s'], took), 2)
                    if e or took >= 1 or (name == 'pwrite' and got != SIZE):
                        rec = {'call': name, 'at': wall, 'since_change_s': round(at - changed[0], 2) if changed[0] else None,
                               's': round(took, 2), 'errno': e}
                        if name == 'pwrite':
                            rec['got'] = got
                        if e:
                            summary['errno'][f'{name} {e}'] = summary['errno'].get(f'{name} {e}', 0) + 1
                            rec['size_after'] = os.fstat(fd).st_size
                            if name == 'ftruncate':
                                try:
                                    v = Mount(c, 1, f'fresh{run}-{len(odd)}')
                                    rec['size_fresh_mount'] = os.stat(v.path / 'f').st_size
                                    v.close()
                                except (OSError, AssertionError) as x:
                                    rec['size_fresh_mount'] = f'unavailable: {x}'[:120]
                        odd.append(rec)
                    if done.is_set():
                        break
                warm.set()

        changed = [None]
        t = threading.Thread(target=loop)
        t.start()
        info = {'run': run, 'old_leader': old}
        try:
            assert warm.wait(60), 'the first iteration did not finish'
            # The change lands at a different point of the loop in each run.
            done.wait(0.013 * (run % 20))
            info['change_at'] = utc()
            changed[0] = time.monotonic()
            if MODE == 'transfer':
                rc, text = mgmt(c.env, 'raft-step-down', c.ep(old), str(GROUP), str(c.node_id(new)))
                info['step_down'] = [rc, text.strip()[-120:]]
                done.wait(3)  # calls that started around the change
            else:
                c.procs[old].send_signal(signal.SIGSTOP)
                try:
                    done.wait(SECONDS)  # the length of the stall under test
                finally:
                    c.procs[old].send_signal(signal.SIGCONT)
                done.wait(2)
        finally:
            done.set()
            t.join(120)
        assert not t.is_alive(), 'a call did not return within 120 s'
        info.update(calls=counts, odd=odd, leaders_after=c.leader_placement(1, timeout=60),
                    s=round(time.monotonic() - began, 1))
        summary['runs'] += 1
        for k, v in counts.items():
            summary['calls'][k] = summary['calls'].get(k, 0) + v
        print('K204 run', json.dumps(info), flush=True)
    os.close(fd)
    m.close()
finally:
    for i in (1, 2, 3):
        try:
            lines = (c.dir / f'n{i}.log').read_text(errors='replace').splitlines()
        except OSError:
            continue
        for l in [x for x in lines if KEEP.search(x)][:600]:
            print(f'member {i}: {l[:260]}')
    try:
        for l in (c.dir / 'mnt.log').read_text(errors='replace').splitlines():
            if re.search(r'inode-rpc: (retry-stop|resolve|retry type=63)', l):
                print(f'mount: {l[:220]}')
    except OSError:
        pass
    summary['verdict'] = 'BROKEN' if summary['runs'] != RUNS else 'FAIL' if summary['errno'] else 'PASS'
    print('K204 summary', json.dumps(summary), flush=True)
    c.stop_all()
