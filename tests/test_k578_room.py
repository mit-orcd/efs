#!/usr/bin/env python3
"""K578: efs-bench --size beyond its buffer pool must finish, and a real refusal must still end it with an error.

Daemons only (three private TCP members), no mount. A pool of 32 MiB (EFS_DCACHE_HARD_BYTES, the smallest accepted) and 128 MiB of writes:
before the repair the writes end rc=-1 once the unreported bytes reach the pool. Then a second run whose two members
are killed under it must exit non-zero, not hang. The three groups run at once, each on its own cluster.
"""
import os, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k

ROOT = Path(__file__).resolve().parents[1]
k.EFSD = ROOT / 'efsd'
env = {key: value for key, value in os.environ.items() if not key.startswith('EFS_')}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-k578-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'k578', [1, 2, 3], env)
benv = dict(env, EFS_DCACHE_HARD_BYTES=str(32 << 20))


def cmd(size, ident):
    return [str(ROOT / 'efs-bench'), c.ep(1), '--size', size, '--io-size', '1M', '--workers', '4', '--id', str(ident)]


full = k.Cluster(work, 'full', [1, 2, 3], env)
lost = k.Cluster(work, 'lost', [1, 2, 3], env)


def form(cl, quota):
    cl.start(1, quota=quota); cl.start(2, join=1, quota=quota); cl.start(3, join=1, quota=quota)
    cl.wait_members((1, 2, 3), 3)
    cl.wait_voters((1, 2, 3), lambda n, v: k.voters_ok(n, v, 3))


def bench(cl, args, e, timeout):
    r = subprocess.run([str(ROOT / 'efs-bench'), cl.ep(1), *args], env=e, text=True, capture_output=True, timeout=timeout)
    print(r.stdout, r.stderr[-1500:], flush=True)
    return r


def passing():
    form(c, '1G')
    r = bench(c, ['--size', '128M', '--io-size', '1M', '--workers', '4', '--id', '1'], benv, 120)
    assert r.returncode == 0 and f'BENCH_OK kind=write logical_bytes={128 << 20} ' in r.stdout, r.returncode
    # More request than the pool's share: 16 writers of 16 MiB at the default 256 MiB pool wait for room, not fail.
    r = bench(c, ['--size', '512M', '--io-size', '16M', '--workers', '16', '--id', '4'], env, 120)
    assert r.returncode == 0 and 'BENCH_OK' in r.stdout, ('wide', r.returncode)


def full_store():
    form(full, '128M')
    r = bench(full, ['--size', '1G', '--io-size', '1M', '--workers', '4', '--id', '3'], benv, 180)
    assert r.returncode != 0 and 'BENCH_OK' not in r.stdout, ('no space', r.returncode)
    assert r.stdout.count('BENCH_FAIL') == 1 and 'logical_GiB_s' not in r.stdout, r.stdout


def lost_members():
    form(lost, '1G')
    p = subprocess.Popen([str(ROOT / 'efs-bench'), lost.ep(1), '--size', '8G', '--io-size', '1M', '--workers', '4',
                          '--id', '2'], env=benv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        time.sleep(2.5)
        assert p.poll() is None, 'setup: the run ended before the members were killed'
        for i in (2, 3):
            lost.expect_exit(i)
            lost.procs[i].send_signal(signal.SIGKILL)
        t0 = time.monotonic()
        out = p.communicate(timeout=240)[0]
        print(out, flush=True)
        assert p.returncode == 1 and out.count('BENCH_FAIL') == 1 and 'logical_GiB_s' not in out, (p.returncode, out)
        print('lost members: ended after %.0f s' % (time.monotonic() - t0), flush=True)
    finally:
        if p.poll() is None:
            p.kill(); p.wait()


failed = []


def run(case):
    t0 = time.monotonic()
    try:
        case()
        print('%s ok in %.0f s' % (case.__name__, time.monotonic() - t0), flush=True)
    except BaseException as e:
        failed.append((case.__name__, repr(e)))


try:
    threads = [threading.Thread(target=run, args=(case,)) for case in (passing, full_store, lost_members)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not failed, failed
    print('K578 bench past its pool finishes; a full store ends it, and with members gone it fails: PASS')
finally:
    for cl in (c, full, lost):
        cl.stop_all()
