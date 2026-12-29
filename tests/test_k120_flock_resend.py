#!/usr/bin/env python3
"""K120: a blocking FLOCK that the client sends again must never leave a second waiter or a second grant.

Usage: test_k120_flock_resend.py parked|granted|leader   (one scenario each; no argument runs all; make test-long)

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd) and tests/k120_flock_resend.c, a driver that links
libefs.a and uses the real client WAIT transport (efs_client_wait_*). A lost reply is modelled as in
scripts/evidence/u4/network_receipts.py: the real RPC runs, its answer is thrown away.

The waiter state is read from state, not from logs: each member's efsd writes its lock queue to the file named by
EFS_FAULT_LOCK_WAITERS_FILE ("n=<queued nodes>" and one line per node) on every change. Every assertion about
"one waiter" sums n over all three members.
  parked   owner 500 holds the lock; a blocking request of owner 501 is queued; the same request (same identity) is sent
           again while the first waits: still one queue node on the leader and none elsewhere; on unlock the lock is
           granted once, nothing stays queued, the answers are the proven grant or "no proof, busy", never a second grant;
  granted  the grant is committed and its reply lost (queued then granted, and granted at once on a free lock): the
           resend is answered from the stored receipt, queues nothing and does not grant again; also when the resend
           comes after the owner's unlock; after the unlock another owner takes the lock;
  leader   the leader changes while the request waits: the old leader's node goes, the resend queues once on the new
           leader (never once on each), and the grant happens once."""
from sanitize_env import libefs  # K416: the libefs.a this harness links
import os, re, select, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

root = Path(__file__).resolve().parents[1]
CASES = ('parked', 'granted', 'leader')
case = sys.argv[1] if len(sys.argv) > 1 else ''
if not case:
    for c_ in CASES:
        rc = subprocess.run([sys.executable, __file__, c_]).returncode
        if rc:
            sys.exit(rc)
    sys.exit(0)
assert case in CASES, case
K = k.SLOW


def waiters(c, i):
    """(n, lines) of member i's queue file; a member that never queued has no file: 0."""
    try:
        t = (c.dir / f'w{i}').read_text().splitlines()
    except FileNotFoundError:
        return 0, []
    return int(t[0].split('=')[1]), t[2:]


def grants(c):
    """Blocking requests the members granted from their queues (the hook's grants= line)."""
    s = 0
    for i in (1, 2, 3):
        try:
            s += int((c.dir / f'w{i}').read_text().splitlines()[1].split('=')[1])
        except FileNotFoundError:
            pass
    return s


def total(c):
    return sum(waiters(c, i)[0] for i in (1, 2, 3))


def until(what, pred, timeout=30):
    end = time.monotonic() + timeout * K
    while not pred():
        assert time.monotonic() < end, f'timeout: {what}'
        time.sleep(0.02)  # test-side wait on a state file; the product has no sleep here


class Driver:
    def __init__(self, c, work, env):
        src = root / 'tests/k120_flock_resend.c'
        cmd = ['cc', '-O2', '-g', '-std=gnu11', '-D_GNU_SOURCE', '-I' + str(root / 'include'),
               '-I' + str(root / 'src/client'), '-I' + str(root / 'src/common'), *os.environ.get('K120_CFLAGS', '').split(), str(src), libefs(),
               '-lpthread', '-lm', '-ldl', '-libverbs', '-o', str(work / 'driver')]
        subprocess.run(cmd, check=True)
        self.p = subprocess.Popen([str(work / 'driver'), c.ep(1)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=open(work / 'driver.err', 'w'), env=env, bufsize=0)
        self.buf, self.lines = b'', []

    def say(self, line):
        self.p.stdin.write(line.encode() + b'\n')

    def want(self, prefix, timeout=30):
        """The next output line starting with prefix (other lines stay queued)."""
        end = time.monotonic() + timeout * K
        while True:
            for j, l in enumerate(self.lines):
                if l.startswith(prefix):
                    return self.lines.pop(j)
            left = end - time.monotonic()
            assert left > 0, f'driver said nothing starting {prefix!r}; seen {self.lines}'
            if select.select([self.p.stdout], [], [], min(left, 1.0))[0]:
                d = os.read(self.p.stdout.fileno(), 4096)
                assert d, f'driver exited; seen {self.lines}'
                self.buf += d
                *new, self.buf = self.buf.split(b'\n')
                self.lines += [x.decode() for x in new]

    def rc(self, line, tag):
        self.say(line)
        return int(self.want('RC ' + tag).split()[2])


with tempfile.TemporaryDirectory(prefix='efs-k120-', dir=os.environ.get('TMPDIR')) as w:
    work = Path(w)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = k.run_transport(env)
    k.EFSD = root / 'tests/faults/efsd'
    c = k.Cluster(work, 'cluster', (1, 2, 3), env)
    d = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_LOCK_WAITERS_FILE': str(c.dir / f'w{i}')})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        d = Driver(c, work, env)
        d.say('setup')
        _, _, again = d.want('READY').split()[1:]
        AGAIN = int(again)
        # (sum of n over the members, the member that holds the node)
        one = lambda i: total(c) == 1 and waiters(c, i)[0] == 1      # noqa: E731
        none = lambda: total(c) == 0                                  # noqa: E731

        def single_grant(holder, other):
            """`holder` holds the lock exactly once: the other owner is refused, releasing it frees the lock for
            the other owner, and nothing is queued."""
            assert d.rc(f'try {other}', 'try') == AGAIN
            assert d.rc(f'unlock {holder}', 'unlock') == 0
            assert d.rc(f'try {other}', 'try') == 0, 'the lock was held twice or a stale waiter took it'
            assert d.rc(f'unlock {other}', 'unlock') == 0
            until('no waiter after the unlocks', none)

        if case == 'parked':
            assert d.rc('hold 500', 'hold') == 0
            assert d.rc('begin 0 501', 'begin') == 0
            d.say('submit 0 real')
            until('first request queued on the leader (node 3)', lambda: one(3))
            d.say('submit 0 real')   # the resend, same identity, while the first still waits
            until('resend joined the queued waiter or queued a second one',
                  lambda: total(c) >= 2 or any('joins=1' in l for l in waiters(c, 3)[1]))
            assert total(c) == 1 and waiters(c, 3)[0] == 1, [waiters(c, i) for i in (1, 2, 3)]
            assert d.rc('try 502', 'try') == AGAIN
            assert d.rc('unlock 500', 'unlock') == 0
            answers = [d.want('SUBMIT 0').split() for _ in range(2)]
            for a in answers:
                assert (a[2], a[3]) in (('0', 'known=1'),) or a[3] == 'known=0', answers
            assert any(a[2] == '0' and a[3] == 'known=1' for a in answers), answers
            until('queue empty after the grant', none)
            d.say('resume 0')
            assert d.want('RESUME 0').split()[2:] == ['0', 'complete=1', 'result=0']
            single_grant(501, 502)
        elif case == 'granted':
            assert d.rc('hold 500', 'hold') == 0
            assert d.rc('begin 0 501', 'begin') == 0
            d.say('submit 0 lose')
            until('request queued on the leader', lambda: one(3))
            assert d.rc('unlock 500', 'unlock') == 0
            # the first copy was granted; its answer is the lost reply (here: the driver never records it)
            d.want('SUBMIT 0 lost')
            until('queue empty after the grant', none)
            assert grants(c) == 1, f'one queued request was granted {grants(c)} times'
            d.say('resume 0')   # the resend after the grant
            assert d.want('RESUME 0').split()[2:] == ['0', 'complete=1', 'result=0']
            assert none() and total(c) == 0 and grants(c) == 1, 'the resend granted or queued again'
            single_grant(501, 502)
            # the resend arrives after the grant AND after the unlock: it must not take the released lock again
            assert d.rc('hold 500', 'hold') == 0
            assert d.rc('begin 2 504', 'begin') == 0
            d.say('submit 2 lose')
            until('request queued on the leader', lambda: one(3))
            assert d.rc('unlock 500', 'unlock') == 0
            d.want('SUBMIT 2 lost')
            until('queue empty after the grant', none)
            assert d.rc('unlock 504', 'unlock') == 0
            d.say('resume 2')
            assert d.want('RESUME 2').split()[2:] == ['0', 'complete=1', 'result=0']
            assert none()
            assert d.rc('try 502', 'try') == 0, 'a late resend granted the released lock again'
            assert d.rc('unlock 502', 'unlock') == 0
            # a free lock: the grant is immediate, its reply lost, the resend must not grant again
            assert d.rc('begin 1 503', 'begin') == 0
            d.say('submit 1 lose')
            d.want('SUBMIT 1 lost')
            d.say('resume 1')
            assert d.want('RESUME 1').split()[2:] == ['0', 'complete=1', 'result=0']
            assert none()
            single_grant(503, 502)
        else:
            assert d.rc('hold 500', 'hold') == 0
            assert d.rc('begin 0 501', 'begin') == 0
            d.say('submit 0 real')
            until('request queued on the leader (node 3)', lambda: one(3))
            k.place_leaders(c, 1, groups=(0, 2), timeout=30)
            until('the old leader dropped its waiter', lambda: waiters(c, 3)[0] == 0)
            assert total(c) <= 1, [waiters(c, i) for i in (1, 2, 3)]
            d.say('submit 0 real')   # the resend (the first may already have moved itself)
            until('queued once on the new leader (node 1)', lambda: one(1))
            assert waiters(c, 2)[0] == 0 and waiters(c, 3)[0] == 0
            assert d.rc('unlock 500', 'unlock') == 0
            until('queue empty after the grant', none)
            d.say('resume 0')
            r = d.want('RESUME 0').split()[2:]
            assert r == ['0', 'complete=1', 'result=0'], r
            single_grant(501, 502)
        d.say('quit')
        d.want('BYE')
        assert d.p.wait(timeout=30 * K) == 0
        print(f'K120 {case}: one waiter on every member at every check, one grant, nothing queued after the unlock PASS')
    finally:
        if d and d.p.poll() is None:
            d.p.kill()
        c.stop_all()
