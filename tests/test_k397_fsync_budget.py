# K397 sibling of tests/test_k106_accept_starved.py: the same fixture and shim; sixcut in test_k106 is not changed.
# Run: python3 tests/test_k397_fsync_budget.py sixfsync (every fsync() within K397_BUDGET s, or FAIL K397).
#!/usr/bin/env python3
"""K106: a leader whose listener cannot take a new connection gives leadership to a follower that can take over.

Three loopback members (no mount). A member's accept() answers EMFILE while its flag file exists (an LD_PRELOAD shim,
as scripts/evidence/k106/emfile.py); scenario `prlimit` uses the real descriptor limit. A refused connection raises the
member's accept-starved flag (efsd.c); the Raft pump then hands each group it leads to a follower that answered the last
round and is caught up (efs_raft_transfer), else keeps leading. A starved member refuses another's hand-over but
campaigns on its own timer.
 handover        member 3 (leader of both groups) starved, 1 and 2 healthy: both groups move to member 1 or 2 within
                 20 s, once each; the flag file removed with nobody dialing: it clears by itself (the poll probe) and
                 `ended` is not logged (it handed over); an operator transfer back to member 3 succeeds, so it
                 campaigns and leads again with no restart;
 all_starved     all three starved: the followers' append replies carry the flag and a leader hands over only after every
                 live voter answered since its own flag went up, so there are few hand-overs (none in 20 runs; at most 2 are
                 asserted) and the leader of each group says `ended: stayed leader` when the flag clears; a mount writes
                 throughout and no call fails; both groups have a leader afterwards;
 two_starved     members 2 and 3 starved, 1 stopped (SIGSTOP): the same, with the quorum of two;
 one_healthy     members 1 and 2 starved, 3 healthy, 2 leading: member 3 leads both groups (read while 2 and 3 are still starved) and
                 stays leader; at most 4 leaderless gaps on the way (hand-overs are tried in id order, not by health);
 six             six members (groups on 1,2,3 and 2,3,4), 3 leads both, 3 and 2 starved: group 0's first choice (1) takes
                 over, group 2's first choice (2) refuses and member 4 ends up leading it;
 toggle          member 3's flag file toggles 100 times a second for 5 s under a stream of dials: one hand-over per
                 group, terms +1, member 3 does not lead again, both groups keep a leader;
 prlimit         the real thing: member 3's RLIMIT_NOFILE lowered to what it has open; a dial is refused by the kernel
                 path (EMFILE from accept), both groups hand over, the limit restored: it clears and leads again.
In the starved scenarios a mount writes and fsyncs throughout (it holds its connections, so it needs no new one): a write(),
fsync() or close() error fails the scenario, in flight or not; an open() error is judged per scenario; and
every call started after the last hand-over returns within BOUND s (the calls in flight while leadership moved are
reported: they wait for the next election, longer when the new leader needs a connection) in one_healthy (in six they are reported only: the stripes also live on the starved members and wait for their hellos); with every voter starved no call needing
a new connection can start, whoever leads, so that case is judged by the leaders, the hand-over count and the log lines. Usage:
test_k106_accept_starved.py [scenario...] (no arguments omit calls and all six-member scenarios).
Run six, sixcut and sixcalls as singletons. The gate runs `handover` alone (make test-long); the other scenarios are run by hand. Linux, cc for the shim."""
import os, re, resource, signal, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

which = sys.argv[1:] or ['handover', 'all_starved', 'two_starved', 'one_healthy', 'toggle', 'prlimit']
KNOWN = {'handover', 'all_starved', 'two_starved', 'one_healthy', 'toggle', 'prlimit', 'six', 'sixcut', 'calls', 'sixcalls', 'sixfsync', 'k397watch'}
if set(which) - KNOWN:  # an unknown name ran nothing and printed PASS (K387 session, Dec 14)
    sys.exit(f'unknown scenario: {sorted(set(which) - KNOWN)}')
if len(which) > 1 and set(which) & {'six', 'sixcut', 'sixcalls', 'sixfsync'}:
    sys.exit('six, sixcut, sixcalls and sixfsync must each run alone')
# `sixfsync` (K397): the sixcut episode judged by fsync() alone. Every fsync() still running after the flags go up, in flight
# or done, returns within K397_BUDGET s (one D64 no-progress budget of 30 s plus 1 s), or the cell fails. The judge's meaning
# changed (K397, Dec 18): a call that started before the flags and is still running across them is timed from its own start
# (D64 is per call); until now only calls that started after the flags were timed, so a 30.5 s call was missed (j1).
FSYNC = which == ['sixfsync']
K397_BUDGET = 31.0
K397_WATCH = 90  # s: how long the watch runs after the flags go up when every fsync() returns in time
# `sixcut` (K395): `six` with member 1 restarted first, so it holds no raft connection to member 2 when the flags go up and
# member 2 never hears group 0's new leader. One such episode failed 12 to 14 of 16 runs (the rest: the mount marked member 2
# down and went round it), so up to four episodes run; the first bad one fails the test.
CUT = which in (['sixcut'], ['sixfsync'])
which = ['six'] if CUT else which
IDS = (1, 2, 3, 4, 5, 6) if which in (['six'], ['sixcalls']) else (1, 2, 3)
which = which * 4 if CUT else which
BOUND = 12  # s: two election timeouts and a redial; one call's own limit is 30 s

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

SHIM = r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>
int accept(int s, struct sockaddr *a, socklen_t *l) {
    const char *f = getenv("K106_NOACCEPT");
    if (f && !access(f, F_OK)) { errno = EMFILE; return -1; }
    int (*real)(int, struct sockaddr *, socklen_t *) =
        (int (*)(int, struct sockaddr *, socklen_t *))dlsym(RTLD_NEXT, "accept");
    return real(s, a, l);
}
'''
def k397_worst(ops, cur, since, now):
    """The slowest fsync() still running at or after `since`, in two classes: (started before the flags, started at or
    after them). Each is (seconds, start offset from the flags, label); a call counts from its own start."""
    best = {True: (0.0, 0.0, 'none'), False: (0.0, 0.0, 'none')}
    for o in list(ops):
        if o[3] == 'fsync' and o[0] + o[1] >= since:
            pre = o[0] < since
            if o[1] > best[pre][0]:
                best[pre] = (o[1], o[0] - since, 'done, errno %s' % o[2])
    for c in list(cur.values()):
        if c and c[1] == 'fsync':
            pre = c[0] < since
            if now - c[0] > best[pre][0]:
                best[pre] = (now - c[0], c[0] - since, 'still in flight')
    return best[True], best[False]


def k397_watch(wr, since):
    """K397: every fsync() started at or after `since` returns within K397_BUDGET s, judged on its full duration. The window
    is K397_WATCH s; a call still running at its end is waited for, not abandoned, until it has run past the budget (bounded:
    the wait ends one budget after the window at the latest). The result line gives the two classes apart."""
    start = time.monotonic()
    end = start + K397_WATCH
    hard = end + K397_BUDGET + 0.5
    pending = None  # the fsync() calls still running at the window's end (start times): waited for
    while True:
        now = time.monotonic()
        pre, post = k397_worst(wr.ops, wr.cur, since, now)
        if max(pre[0], post[0]) > K397_BUDGET:
            break
        if now >= end and pending is None:
            pending = {c[0] for c in wr.cur.values() if c and c[1] == 'fsync' and c[0] >= since}
        if pending is not None:
            pending &= {c[0] for c in wr.cur.values() if c and c[1] == 'fsync'}
            if not pending or now >= hard:
                break
        if now >= hard:
            break
        time.sleep(0.5)
    now = time.monotonic()
    pre, post = k397_worst(wr.ops, wr.cur, since, now)
    print(f'K397 sixfsync: before the flags worst fsync() {pre[0]:.1f} s (started {pre[1]:+.1f} s, {pre[2]}); '
          f'after the flags worst {post[0]:.1f} s (started {post[1]:+.1f} s, {post[2]}); '
          f'budget {K397_BUDGET:.0f} s (one no-progress budget of 30 s)', flush=True)
    worst = max(pre, post)
    assert worst[0] <= K397_BUDGET, f'FAIL K397: fsync() held {worst[0]:.1f} s ({worst[2]}), one no-progress budget is 30 s'


def k397_selfcheck():
    """K397 watch, no cluster: a fake writer with one fsync() call. Each case says whether k397_watch must report it
    (AssertionError) or stay silent. Case A is the j1 case: a call started 0.5 s before the flags and still in flight.
    Cases F run on a virtual clock at the cell's real scale (budget 31 s, window 90 s, the flags at 0 s): a call that
    starts at 70 s and runs 40 s must be reported, and so must a call that starts at 60 s, runs 40 s and returns after
    the window (its age is 30 s when the window ends). Each call is (start s, duration s), in flight from start to end."""
    global K397_BUDGET, K397_WATCH
    saved = K397_BUDGET, K397_WATCH
    K397_BUDGET, K397_WATCH = 2.0, 6.0
    class Fake: pass
    def reported(ops, cur, since):
        wr = Fake(); wr.ops, wr.cur = ops, cur
        try:
            k397_watch(wr, since)
        except AssertionError:
            return True
        return False
    try:
        now = time.monotonic()
        a = reported([], {0: (now - 0.5, 'fsync')}, now)              # started before the flags, in flight at them
        b = reported([], {0: (now, 'fsync')}, now - 0.5)              # started 0.5 s after the flags, in flight
        c = reported([(now - 5, 2.0, 0, 'fsync')], {}, now)           # done before the flags: not the cell's call
    finally:
        K397_BUDGET, K397_WATCH = saved
    f1, f2, f3, f4 = k397_virtual_cases()
    ok = a and b and not c and f1 and f2 and f3 and not f4
    print(f'K397 watch selfcheck: in flight before the flags {a}, after the flags {b}, done before {c}, '
          f'70 s start for 40 s {f1}, started at 60 s, 40 s long, returns after the window {f2}, '
          f'a 32 s call {f3}, a 30.8 s call (silent, its EIO is the wr.lost check) {not f4}: '
          + ('PASS' if ok else 'FAIL (a call that outlives the watch window is not reported)'), flush=True)
    return ok


def k397_virtual_cases():
    """K397 red (Dec 18): the watch at the cell's scale on a virtual clock. Returns (a call started at 70 s and running
    40 s is reported, a call started at 60 s and 40 s long is reported)."""
    global K397_BUDGET, K397_WATCH
    real_mono, real_sleep = time.monotonic, time.sleep
    saved = K397_BUDGET, K397_WATCH
    results = []
    class Clock:
        t = 0.0
    class Calls:
        def __init__(self, calls): self.calls = calls
        @property
        def ops(self):   # calls that have returned by the clock's now
            return [(s, d, 0, 'fsync') for s, d in self.calls if s + d <= Clock.t]
        @property
        def cur(self):   # the call in flight at the clock's now
            return {i: (s, 'fsync') for i, (s, d) in enumerate(self.calls) if s <= Clock.t < s + d}
    try:
        time.monotonic = lambda: Clock.t
        def sleep(sec):
            Clock.t += sec
        time.sleep = sleep
        K397_BUDGET, K397_WATCH = 31.0, 90.0
        for calls in ([(70.0, 40.0)], [(60.0, 40.0)], [(60.0, 32.0)], [(60.0, 30.8)]):
            Clock.t = 0.0
            wr = Calls(calls)
            try:
                k397_watch(wr, 0.0)
                results.append(False)
            except AssertionError:
                results.append(True)
    finally:
        time.monotonic, time.sleep = real_mono, real_sleep
        K397_BUDGET, K397_WATCH = saved
    return results[0], results[1], results[2], results[3]


if which == ['k397watch']:
    sys.exit(0 if k397_selfcheck() else 1)


if sys.platform != 'linux':
    print('K106 accept starved: NOTRUN (Linux only)')
    sys.exit(0)
for b in (k.EFSD, k.MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
CALLS = int(os.environ.get('K106_CALLS_WINDOW', 30))  # `calls`: seconds every voter stays starved

work = Path(tempfile.mkdtemp(prefix='efs-k106-starved-', dir=os.environ.get('TMPDIR')))
(work / 'noaccept.c').write_text(SHIM)
subprocess.run(['cc', '-shared', '-fPIC', '-O1', '-o', str(work / 'noaccept.so'), str(work / 'noaccept.c'), '-ldl'], check=True)
flags = {i: work / f'noaccept{i}' for i in IDS}
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = k.Cluster(work, 'c', IDS, env)
ok = False


def poke(i, n=1, starved=False):
    """n connections to member i: TCP completes in the backlog, accept() is called and refused while it is starved.
    With `starved` they stay open until the member's log says its flag is up (set lines exceed cleared lines)."""
    socks = []
    for _ in range(n):
        s = socket.socket()
        s.settimeout(2)
        s.connect(('127.0.0.1', c.ports[i]))
        socks.append(s)
    if starved and os.environ.get('K106_POKE_HOLD'):  # a build without the log line (devel): hold the dials a fixed time instead
        time.sleep(float(os.environ['K106_POKE_HOLD']))
    elif starved:
        wait(lambda: count(i, r'accept-starved: set') > count(i, r'accept-starved: cleared'), f'member {i} raising its flag', 10)
    for s in socks:
        s.close()


def raft_status(i):
    rc, out = k.mgmt(c.env, 'raft-status', c.ep(i))
    assert rc == 0, out
    return {int(g): (role, int(term), int(lc)) for g, role, term, lc in re.findall(
        r'group (\d+) hosted=1 role=(\w+) leader=-?\d+ term=(\d+) .*?low_capacity=(\d+)', out)}


def count(i, pat):
    return len(re.findall(pat, c.last_run(i)))


def handed(i=3):
    return count(i, r'leadership handed to member')


def wait(cond, what, timeout=20):
    end = time.monotonic() + timeout * k.SLOW
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError(f'{what} did not happen in {timeout} s\n' + c.last_run(3)[-2500:])


def leaders(i=1):
    """{group: leader node id} as member i sees it (`efs-mgmt status` needs every member to answer, a starved one may refuse)."""
    rc, out = k.mgmt(c.env, 'raft-status', c.ep(i))
    assert rc == 0, out
    return {int(g): int(n) for g, n in re.findall(r' group(\d+)=node(\d+)', out) if int(n)}


class Writers:
    """A mount writing, fsyncing and closing small files from `threads` threads; every call's duration and errno kept."""
    def __init__(self, node, threads=2):
        self.m = k.Mount(c, node, f'mnt{node}-{time.time_ns()}')
        self.stop, self.ops, self.th = threading.Event(), [], []
        self.cur = {}  # K397: thread -> (start, call) of the call in flight, so a call that never returns is still timed
        for t in range(threads):
            self.th.append(threading.Thread(target=self.run, args=(t,)))
        [t.start() for t in self.th]

    def done(self, name='fsync', after=0):
        """Calls of that kind that completed (started at or after `after`): the progress a test waits for instead of a time."""
        return sum(1 for o in list(self.ops) if o[3] == name and o[0] >= after)

    def run(self, t):
        n = 0
        while not self.stop.is_set():
            n += 1
            # One export root for every scenario: a name another Writers made earlier answers O_EXCL with EEXIST (K12).
            path = f'{self.m.path}/{self.m.path.name}-w{t}-{n}'
            fd = None
            for name in ('open', 'write', 'fsync', 'close'):
                err = 0
                t0 = time.monotonic()
                self.cur[t] = (t0, name)
                try:
                    if name == 'open':
                        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o644)
                    elif name == 'write':
                        # A retry would hide the failed single-call contract.
                        payload = b'x' * 65536
                        written = os.write(fd, payload)
                        if written != len(payload):
                            err = f'short write {written}/{len(payload)}'
                    elif name == 'fsync':
                        os.fsync(fd)
                    else:
                        c_fd, fd = fd, None
                        os.close(c_fd)
                except OSError as e:
                    err = e.errno
                self.ops.append((t0, time.monotonic() - t0, err, name))
                self.cur[t] = None
                if err:
                    break
            if fd is not None:
                try: os.close(fd)
                except OSError: pass

    def end(self, after):
        """(calls, failed, longest) of the calls started after `after`; the ones in flight while leadership moved are in .early."""
        self.stop.set()
        [t.join(120) for t in self.th]
        late = [o for o in self.ops if o[0] >= after]
        self.early = [(round(o[0] - self.ops[0][0], 1), o[3], round(o[1], 1), o[2]) for o in self.ops if o[0] < after and (o[2] or o[1] > 2)]
        self.errs = [(round(o[0] - self.ops[0][0], 1), o[3], round(o[1], 1), o[2]) for o in late if o[2]]
        # Never tolerated, in any scenario: a failed write(), fsync() or close() (open() needs a new dial), or a call that never returned.
        self.lost = [(round(o[0] - self.ops[0][0], 1), o[3], round(o[1], 1), o[2]) for o in self.ops if o[2] and o[3] != 'open']
        self.lost += [('never returned', t.name) for t in self.th if t.is_alive()]
        return len(late), len(self.errs), max((o[1] for o in late), default=0)


def k395_label(argv, control, episode, episodes):
    mode = 'sixcut-control' if argv == ['sixcut'] and control else ','.join(argv)
    return (f'K395 mode={mode} argv={argv!r} K395_CONTROL={control!r} '
            f'present={control is not None} truthy={bool(control)} episode={episode}/{episodes}')


def k395_calls(wr):
    if wr is None:
        return 'no FUSE: calls not run'
    ops = list(wr.ops)
    unfinished = [item[1] for item in wr.lost if item[0] == 'never returned']
    summary = {}
    for name in ('open', 'write', 'fsync', 'close'):
        times = [duration for _, duration, _, op in ops if op == name]
        summary[name] = (len(times), max(times, default=None))
    return f'all starts, completed (count, max_s)={summary} unfinished_threads={unfinished}'


def k395_report(episode, episodes, control, initial, restarted, warm, restored, lead, hands, wr):
    # END marks a complete diagnostic, not a pass. The legacy assertions still follow.
    # A missing or partial line cannot qualify an episode.
    try:
        label = k395_label(sys.argv[1:], control, episode, episodes)
        line = (f'{label} initial={initial!r} member1_restart_wait_returned={restarted} '
                f'control_placement={warm!r} post_restart={restored!r} '
                f'while_starved={lead!r} hand_overs={hands!r} {k395_calls(wr)} END\n')
        if sys.stdout.write(line) == len(line):
            sys.stdout.flush()
    except Exception:
        pass  # A diagnostic failure must not replace a scenario failure.


def leaders_of(ids):
    """The union of what members `ids` report (a member knows only the groups it votes in)."""
    out = {}
    for i in ids:
        out.update(leaders(i))
    return out


def clear_all():
    for f in flags.values():
        f.unlink(missing_ok=True)


def total(pat):
    return sum(count(i, pat) for i in IDS)


try:
    def shimmed(i):
        return {'LD_PRELOAD': str(work / 'noaccept.so'), 'K106_NOACCEPT': str(flags[i])}

    for i in IDS:
        c.start(i, join=None if i == 1 else 1, quota='4G', extra_env=shimmed(i))
        if i == 3 and len(IDS) == 3:
            c.wait_voters((1, 2, 3), lambda i, v: len(v) >= 2 and all(sv and m == 7 for sv, m in v.values()), timeout=120)
    if len(IDS) > 3:
        c.wait_members(IDS, len(IDS), timeout=120)
    nid3 = c.node_id(3)
    for episode, s in enumerate(which, 1):
        clear_all()
        wait(lambda: all(count(i, r'accept-starved: cleared') >= count(i, r'accept-starved: set') for i in IDS), 'quiet', 10)
        initial = k.place_leaders(c, 3)
        h0, e0, c0 = total(r'leadership handed to member'), total(r'ended: stayed leader'), total(r'accept-starved: cleared')
        if s == 'handover':
            t0 = time.monotonic()
            flags[3].touch()
            poke(3, 3, True)
            wait(lambda: nid3 not in leaders().values(), 'the hand-over')
            took = time.monotonic() - t0
            assert total(r'leadership handed to member') - h0 == 2, 'one hand-over per group'
            flags[3].unlink()  # nobody dials member 3 from here on
            wait(lambda: count(3, r'accept-starved: cleared') >= 1, 'the flag clearing without traffic', timeout=5)
            assert {v[2] for v in raft_status(3).values()} == {2}, 'the first status reply after the episode shows it (low_capacity=2)'
            wait(lambda: {v[2] for v in raft_status(3).values()} == {0}, 'low_capacity back to 0', timeout=5)
            assert count(3, r'accept-starved ended') == 0, 'it handed over: no "stayed leader" line'
            by = {c.node_id(i): i for i in c.ports}
            for g in (0, 2):
                rc, out = k.mgmt(c.env, 'raft-step-down', c.ep(by[leaders()[g]]), str(g), str(nid3))
                assert rc == 0, out
            wait(lambda: set(leaders().values()) == {nid3}, 'member 3 leading again with no restart')
            print(f'K106 accept starved: handed over in {took:.1f} s, cleared without traffic, led again PASS', flush=True)
        elif s in ('all_starved', 'two_starved', 'one_healthy', 'six'):
            ids = {'all_starved': (1, 2, 3), 'two_starved': (2, 3), 'one_healthy': (1, 2), 'six': (2, 3)}[s]
            reach = {'one_healthy': (3,), 'six': (1, 4)}.get(s)  # a member that can still answer status while the others are starved
            if s == 'one_healthy':
                k.place_leaders(c, 2)
            if s == 'six':
                control = None if CUT else os.environ.get('K395_CONTROL')
                warm = restored = lead = n_hand = None
            if CUT:
                c.stop(1)
                c.restart(1, extra_env=shimmed(1), quota='4G')
                c.wait_members((1,), len(IDS), timeout=120)
                if (control := os.environ.get('K395_CONTROL')):  # the control: same restart, but member 1 has sent to member 2; must pass
                    warm = k.place_leaders(c, 1, groups=(0,))
                restored = k.place_leaders(c, 3)
            if s == 'two_starved':
                c.procs[1].send_signal(signal.SIGSTOP)
            # With every voter starved no call that needs a new connection can start, whoever leads: the calls are asserted only
            # where a healthy member can be dialed.
            wr = Writers(reach[0] if reach else 1) if (reach or s == 'all_starved') and k.fuse_ok() else None
            if wr:  # the mount holds its connections before anyone is starved: every writer thread has committed once
                wait(lambda: wr.done() >= (40 if CUT else 2 * len(wr.th)), 'the writers committing before the flags')
            stall = settled = time.monotonic()
            try:
                for i in ids:
                    flags[i].touch()
                for i in ids:
                    poke(i, 3, True)
                if reach:
                    wait(lambda: total(r'leadership handed to member') - h0 >= 2, 'a first hand-over')
                # The chain of hand-overs ends when the count stops moving across 30 more committed fsync() of the mount (each is a
                # quorum round, so the leader has heard from its followers); with no mount, across 3 s of polling.
                # With every voter starved a call that needs a new connection waits for a flag to clear (as on devel), so the mount
                # shows no progress there and the chain is judged by time alone.
                if FSYNC:
                    k397_watch(wr, stall)
                prog = bool(wr) and s != 'all_starved' and not FSYNC
                last, mark, since, seen = -1, 0, time.monotonic(), 0
                while not FSYNC:  # sixfsync judges fsync() alone (k397_watch), not the hand-over chain
                    now = total(r'leadership handed to member')
                    if now != last:
                        last, mark, since = now, wr.done() if prog else 0, time.monotonic()
                    if prog and wr.done() != seen:  # the stall guard fires only when nothing moves: no hand-over and no commit
                        seen, stall = wr.done(), time.monotonic()
                    if (wr.done() - mark >= 30) if prog else (time.monotonic() - since >= 3 * k.SLOW):
                        break
                    assert time.monotonic() - (stall if prog else since) < 60, 'hand-overs never settled'
                    time.sleep(0.05 if prog else 0.2)  # a polling step; the 3 s of no hand-over is the quiet the chain is judged by
                n_hand = total(r'leadership handed to member') - h0
                settled = time.monotonic()
                if prog:  # an observation window: 100 calls started now meet the settled leaders
                    wait(lambda: len([o for o in list(wr.ops) if o[0] >= settled]) >= 100, 'calls after the leaders settled')
                assert n_hand <= 2 * len(ids) * (len(ids) - 1) + (2 if s != 'all_starved' else 0), \
                    f'{n_hand} hand-overs: more than one per ordered pair of voters and group'
                if reach:  # the leader is read while the members are still starved
                    lead = wait(lambda: len(leaders_of(reach)) == 2 and leaders_of(reach), 'a leader for both groups while starved')
                    want = {0: c.node_id(3), 2: c.node_id(3)} if s == 'one_healthy' else {0: c.node_id(1), 2: c.node_id(4)}
                    assert lead == want, f'leaders while starved {lead}, wanted {want}'
            finally:
                if wr:
                    nops, nerr, longest = wr.end(settled)
                    if sys.exc_info()[0]:  # what the application saw, when an assertion above ends the scenario
                        print(f'K106 accept starved: {s}: failed calls (start s, call, duration s, errno): write()/fsync()/close() '
                              f'{wr.lost}, open() {[(round(o[0] - wr.ops[0][0], 1), o[3], round(o[1], 1), o[2]) for o in wr.ops if o[2] and o[3] == "open"]}', flush=True)
                clear_all()
                wait(lambda: total(r'accept-starved: cleared') - c0 >= len(ids), 'the flags clearing', 10)
                if s == 'six':
                    k395_report(episode, len(which), control, initial, CUT, warm, restored, lead, n_hand, wr)
                if s == 'two_starved':
                    c.procs[1].send_signal(signal.SIGCONT)
            if wr:
                assert not wr.lost, f'write()/fsync()/close() failed: (start s, call, duration s, errno) {wr.lost}'
            if wr and s == 'all_starved':  # the mount holds its connections: the leader stays, so no call fails or waits for an election
                bad = wr.errs + [e for e in wr.early if e[3]]
                # An open() that needs a new connection (an idle one was closed) cannot dial anyone and fails after its deadline, as on
                # devel: that is reported, not asserted (alone it is 0 of ~250); the leader staying put is what is asserted.
                if bad:
                    print(f'K106 accept starved: all_starved reports {len(bad)} failed calls (start s, call, duration s, errno): {bad}', flush=True)
                assert n_hand <= 2, f'{n_hand} hand-overs with every voter starved'
            if wr and s == 'one_healthy':  # in `six` the stripes also live on the starved members: calls are reported, not asserted
                assert nerr == 0, f'{nerr} of {nops} calls failed during the starved window: (start s, call, duration s, errno) {wr.errs}'
                assert longest <= BOUND * k.SLOW, f'a call started after the last hand-over took {longest:.1f} s (bound {BOUND} s)'
            wait(lambda: len(leaders_of((1, 4) if len(IDS) > 3 else (2,))) == 2, 'a leader for both groups after the flags cleared')
            ended = total(r'ended: stayed leader') - e0
            late = total(r'leadership handed to member') - h0 - n_hand  # the flags clear one after the other: a leader may hand over as the first peer clears
            assert ended + (0 if reach else late) == (0 if reach else 2), f'{ended} stayed-leader endings and {late} hand-overs as the flags cleared'
            print(f'K106 accept starved: {s}: {n_hand} hand-overs, {ended} stayed-leader endings' +
                  (f', {nops} calls after the last hand-over, {nerr} failed, longest {longest:.1f} s; in flight while it moved (start, call, s, errno): {wr.early}' if wr else ', no FUSE: calls not run') + ' PASS', flush=True)
        elif s in ('calls', 'sixcalls'):  # `sixcalls`: six members, 3 leads, members 2 and 3 starved, the mount on member 1 (the `six` shape)
            # Measurement for any build (no log lines needed): a mount with held connections writes while every voter is starved.
            wr = Writers(1)
            wait(lambda: wr.done() >= 2 * len(wr.th), 'the writers committing before the flags')
            t_start = time.monotonic()
            for i in ((2, 3) if s == 'sixcalls' else IDS):
                flags[i].touch()
            for i in ((2, 3) if s == 'sixcalls' else IDS):
                poke(i, 3, True)
            time.sleep(CALLS)  # a fixed time is the thing measured here: how long calls fare while every voter stays starved
            for i in ((2, 3) if s == 'sixcalls' else IDS):
                flags[i].unlink(missing_ok=True)
            nops, nerr, longest = wr.end(0)
            res = {}
            for o in wr.ops:
                res.setdefault(o[3], []).append(o)
            summary = ' '.join(f'{n}:{len(v)}/{sum(1 for o in v if o[2])}err/max{max(o[1] for o in v):.1f}s' for n, v in res.items())
            who = 'members 2 and 3' if s == 'sixcalls' else 'every voter'
            outcome = 'FAIL' if wr.lost else 'PASS'
            print(f'K106 accept starved: calls: {who} starved {CALLS} s (from +{t_start - wr.ops[0][0]:.0f} s of the writer): {nops} calls, {nerr} failed; '
                  f'per call count/errors/longest {summary}; failures (start s, call, s, errno) {wr.errs}; calls longer than 2 s {wr.early or [(round(o[0] - wr.ops[0][0], 1), o[3], round(o[1], 1), o[2]) for o in wr.ops if o[1] > 2]} {outcome}', flush=True)
            if os.environ.get('K106_CALLS_LINES'):
                for i in ((2, 3) if s == 'sixcalls' else IDS):
                    for ln in c.log(i).splitlines():
                        if re.search(r'accept-starved|handed to member|leader elected|became leader|stepped down', ln):
                            print(f'calls: n{i} {ln[:200]}', flush=True)
            assert not wr.lost, f'write()/fsync()/close() failed: (start s, call, duration s, errno) {wr.lost}'
            print(f'K106 accept starved: calls: hand-overs {total(r"leadership handed to member")}, stayed-leader lines {total(r"ended: stayed leader")}', flush=True)
        elif s == 'toggle':
            before = {g: v[1] for g, v in raft_status(1).items()}
            stop = threading.Event()

            def dial():
                while not stop.is_set():
                    try:
                        poke(3)
                    except OSError:
                        pass
            ts = [threading.Thread(target=dial) for _ in range(4)]
            [t.start() for t in ts]
            end = time.monotonic() + 5
            while time.monotonic() < end:
                flags[3].touch()
                time.sleep(0.005)
                flags[3].unlink(missing_ok=True)
                time.sleep(0.005)
            stop.set()
            [t.join() for t in ts]
            flags[3].unlink(missing_ok=True)
            wait(lambda: len(leaders()) == 2, 'both groups with a leader')
            after = {g: v[1] for g, v in raft_status(1).items()}
            n = total(r'leadership handed to member') - h0
            assert n == 2, f'{n} hand-overs for 2 groups'
            assert nid3 not in leaders().values(), 'member 3 leads again after the toggling'
            for g in before:
                assert after[g] - before[g] <= 2, ('term churn', before, after)
            print(f'K106 accept starved: toggling 100 Hz for 5 s: {n} hand-overs, terms {before} -> {after} PASS', flush=True)
        elif s == 'prlimit':
            pid = c.procs[3].pid
            used = {int(x) for x in os.listdir(f'/proc/{pid}/fd')}
            old = resource.prlimit(pid, resource.RLIMIT_NOFILE)
            low = next(i for i in range(len(used) + 1) if i not in used)
            resource.prlimit(pid, resource.RLIMIT_NOFILE, (low, old[1]))
            try:
                poke(3, 3, True)
                wait(lambda: count(3, r'accept-starved: set \(Too many open files') >= 1, 'the real EMFILE raising the flag')
                wait(lambda: nid3 not in leaders().values(), 'the hand-over')
            finally:
                resource.prlimit(pid, resource.RLIMIT_NOFILE, old)
            wait(lambda: count(3, r'accept-starved: cleared') >= 1, 'the flag clearing after the limit was restored', 10)
            print('K106 accept starved: the real descriptor limit: flag set by EMFILE, handed over, cleared PASS', flush=True)
    ok = True
finally:
    clear_all()
    for p in c.procs.values():
        if p.poll() is None:
            p.send_signal(signal.SIGCONT)
    c.stop_all()
    if ok and not os.environ.get('K106_KEEP'):
        subprocess.run(['rm', '-rf', str(work)])
    else:
        print('kept', work)
print('K106 accept starved: ' + ' '.join(which) + (' PASS' if ok else ' FAIL'))
sys.exit(0 if ok else 1)
