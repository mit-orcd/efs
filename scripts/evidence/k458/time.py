#!/usr/bin/env python3
"""K458 timing: ls -l of 1,000 directories and stat() of one directory five deep, efs-fuse before (base) and
after (head) on one running cluster, alternating. Runs on the client host, which holds no member, so every
metadata leader is remote. Requests: EFS_RPC_PROF deltas from the mount's log. Args: BINDIR SEED MNT OUTDIR."""
import os
import re
import statistics
import subprocess
import sys
import time

BIN, SEED, MNT, OUT = sys.argv[1:]
ROUNDS, STATS = 5, 1000
os.makedirs(MNT, exist_ok=True)
os.makedirs(OUT, exist_ok=True)


def mount(arm, log):
    env = dict(os.environ, EFS_RPC_PROF='1')
    p = subprocess.Popen([BIN + '/' + arm + '/efs-fuse', SEED, MNT, '-f', '-ofsname=none,subtype=efs-fuse'],
                         stdout=log, stderr=subprocess.STDOUT, env=env)
    end = time.time() + 30
    while not os.path.ismount(MNT):
        assert p.poll() is None and time.time() < end, 'mount failed'
        time.sleep(0.1)
    return p


def unmount(p):
    subprocess.run(['fusermount3', '-u', MNT], check=True)
    p.wait(timeout=30)


def counts(log_path):
    time.sleep(2.2)          # the client dumps its totals at most every 2 s, on the next request
    os.stat(MNT)
    time.sleep(0.2)
    last = re.findall(r'RPC-PROF .*?lookup=(\d+)/\d+us getattr=(\d+)/', open(log_path).read())[-1]
    return int(last[0]), int(last[1])


def measure(arm, round_no, what, work):
    logp = '%s/%s-%d-%s.log' % (OUT, arm, round_no, what)
    with open(logp, 'w') as log:
        p = mount(arm, log)
        try:
            work()           # warm: connections and leader hints
            a = counts(logp)
            t = time.monotonic()
            work()
            seconds = time.monotonic() - t
            b = counts(logp)
        finally:
            unmount(p)
    print('%s round %d %s seconds=%.3f lookup=%d getattr=%d' % (arm, round_no, what, seconds, b[0] - a[0], b[1] - a[1]),
          flush=True)
    return seconds


def ls_l():
    out = subprocess.run(['ls', '-l', MNT + '/flat'], check=True, capture_output=True).stdout
    assert out.count(b'\n') == 1001, out.count(b'\n')


def stat5():
    for _ in range(STATS):
        os.stat(MNT + '/a/b/c/d/e')


with open(OUT + '/setup.log', 'w') as log:
    p = mount('head', log)
    try:
        os.makedirs(MNT + '/a/b/c/d/e', exist_ok=True)
        os.makedirs(MNT + '/flat', exist_ok=True)
        for i in range(1000):
            os.makedirs(MNT + '/flat/%04d' % i, exist_ok=True)
    finally:
        unmount(p)

got = {}
for r in range(1, ROUNDS + 1):
    for arm in ('base', 'head') if r % 2 else ('head', 'base'):
        for what, work in (('ls-l', ls_l), ('stat5', stat5)):
            got.setdefault((arm, what), []).append(measure(arm, r, what, work))
for what in ('ls-l', 'stat5'):
    b, h = statistics.median(got['base', what]), statistics.median(got['head', what])
    print('%s median base=%.3f s head=%.3f s ratio=%.2f' % (what, b, h, h / b))
