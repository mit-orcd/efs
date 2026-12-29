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
import datetime, errno, math, os, re, resource, signal, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

which = sys.argv[1:] or ['handover', 'all_starved', 'two_starved', 'one_healthy', 'toggle', 'prlimit']
KNOWN = {'handover', 'all_starved', 'two_starved', 'one_healthy', 'toggle', 'prlimit', 'six', 'sixcut', 'calls', 'sixcalls'}
if set(which) - KNOWN:  # an unknown name ran nothing and printed PASS (K387 session, Dec 14)
    sys.exit(f'unknown scenario: {sorted(set(which) - KNOWN)}')
if len(which) > 1 and set(which) & {'six', 'sixcut', 'sixcalls'}:
    sys.exit('six, sixcut and sixcalls must each run alone')
# `sixcut` (K395): `six` with member 1 restarted first, so it holds no raft connection to member 2 when the flags go up and
# member 2 never hears group 0's new leader. One such episode failed 12 to 14 of 16 runs (the rest: the mount marked member 2
# down and went round it), so up to four episodes run; the first bad one fails the test.
CUT = which == ['sixcut']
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


def poke(i, n=1, starved=False, since=None):
    """n connections to member i: TCP completes in the backlog, accept() is called and refused while it is starved.
    With `starved` they stay open until the member's log says its flag is up (set lines exceed cleared lines). A flag
    that can fall by itself (the real descriptor limit; a flag file holds it up) is also taken when a "set" line came
    after the caller's count `since`: it can be down again 40 ms later."""
    socks = []
    for _ in range(n):
        s = socket.socket()
        s.settimeout(2)
        s.connect(('127.0.0.1', c.ports[i]))
        socks.append(s)
    if starved and os.environ.get('K106_POKE_HOLD'):  # a build without the log line (devel): hold the dials a fixed time instead
        time.sleep(float(os.environ['K106_POKE_HOLD']))
    elif starved:
        wait(lambda: (n_set := count(i, r'accept-starved: set')) > (math.inf if since is None else since) or n_set > count(i, r'accept-starved: cleared'),
             f'member {i} raising its flag', 10)
    for s in socks:
        s.close()


PAYLOAD = b'x' * 65536


def read_back(wr, node):
    """Through a second mount, after the members accept again: a file whose fsync() returned 0 holds its bytes (K538);
    one whose call failed holds nothing or the written bytes, never anything else. Returns (wrong synced, counts, wrong failed)."""
    m = k.Mount(c, node, f'readback-{time.time_ns()}')

    def read(path):
        try:
            with open(f'{m.path}/{os.path.basename(path)}', 'rb') as f:
                return f.read()
        except OSError as e:
            return e.errno

    wrong = [(os.path.basename(p), d if isinstance(d, int) else len(d)) for p in wr.synced if (d := read(p)) != PAYLOAD]
    old = new = 0
    other = []
    for p, call in wr.failed:
        d = read(p)
        if d == PAYLOAD:
            new += 1
        elif d == b'' or (call == 'open' and d == errno.ENOENT):
            old += 1
        else:
            other.append((os.path.basename(p), call, d if isinstance(d, int) else len(d)))
    return wrong, (len(wr.synced), old, new), other


def raft_status(i):
    rc, out = k.mgmt(c.env, 'raft-status', c.ep(i))
    assert rc == 0, out
    return {int(g): (role, int(term), int(lc)) for g, role, term, lc in re.findall(
        r'group (\d+) hosted=1 role=(\w+) leader=-?\d+ term=(\d+) .*?low_capacity=(\d+)', out)}


def peer_match(ep, g, p):
    """The leader's match index for peer p of group g (raft-status at the leader), or None."""
    rc, out = k.mgmt(c.env, 'raft-status', ep)
    assert rc == 0, out
    blk = re.search(r'group %d hosted=1 role=LEADER.*?(?=\n  group |\Z)' % g, out, re.S)
    m = blk and re.search(r'\n    peer %d next=\d+ match=(\d+)' % p, blk.group(0))
    return int(m.group(1)) if m else None


def step_down(g, ep, target):
    """raft-step-down, retried only on the refusal 'not caught up' (rc -13) and only while the target's match index
    advances between tries; each try waits for the next index change, not a timer. The same message covers a frozen
    group: no advance fails with the indexes."""
    seen = []
    while True:
        rc, out = k.mgmt(c.env, 'raft-step-down', ep, str(g), target)
        if rc == 0:
            if seen:
                print(f'K106 step-down group {g}: {len(seen) + 1} tries, target match index {seen}', flush=True)
            return
        assert 'rc=-13' in out and 'not caught up' in out, out
        p = int(re.search(r'target=(\d+)', out).group(1))
        m = peer_match(ep, g, p)
        assert m is not None and (not seen or m > seen[-1]), f'target match index did not advance: {seen + [m]}\n{out}'
        seen.append(m)
        try:
            wait(lambda: peer_match(ep, g, p) != m, f'group {g} target {p} match index to move from {m}')
        except AssertionError as e:
            raise AssertionError(f'target match index stayed at {seen} (frozen or stalled)\n{out}') from e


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


def stamp(line):
    """Wall seconds of a daemon or mount log line."""
    return datetime.datetime.strptime(line[:23], '%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=datetime.timezone.utc).timestamp()


def failed_call_lines(wr, ids, flagged_wall):
    """One line per failed call, for the gate's judge (K538, K541): when it returned on the clock that starts at the first
    refused connection, whether every member refused for the whole call, and how the mount's fragment PUT or COMMIT ended."""
    offset = time.time() - time.monotonic()  # members, mount and test are on one host: one wall clock
    sets = {i: [stamp(ln) for ln in re.findall(r'^.*accept-starved: set .*$', c.last_run(i), re.M) if stamp(ln) >= flagged_wall - 1]
            for i in ids}
    clears = {i: [stamp(ln) for ln in re.findall(r'^.*accept-starved: cleared .*$', c.last_run(i), re.M)] for i in ids}
    first = min((s[0] for s in sets.values() if s), default=None)
    log = wr.m.logp.read_text(errors='replace').split('\n')
    for name, path, t0, dur, err in wr.bad:
        start, back = t0 + offset, t0 + dur + offset
        # A call in flight as the flags go up starts some ms before the first refusal is logged: 1 s of slack.
        # Any one of a member's refusals may cover the call: it can clear and be refused again before the call starts.
        whole = all(any(s <= start + 1 and not any(s < x < back for x in clears[i]) for s in sets[i]) for i in ids)
        try:
            ino = os.stat(f'{wr.m.path}/{os.path.basename(path)}').st_ino
        except OSError:
            ino = 0
        end, seen = 'none', ''
        for n, ln in enumerate(log):
            if re.search(rf'efs-fuse (fsync|flush-meta): .*\bino={ino}\b', ln) and abs(stamp(ln) - back) < 1:
                put = next((p for p in reversed(log[:n]) if f'put_fragments ino={ino} ' in p), '')
                if put and stamp(ln) - stamp(put) < 1:
                    end = 'giving-up' if 'giving up' in put else 'failing-fast' if 'failing fast' in put else 'none'
                    seen = put[25:325]
                # K541's end (c): the PUT published degraded, then the COMMIT round ended with one durable fragment, a
                # member of the object being marked down (a mark lasts 30 s).
                need = next((p for p in reversed(log[:n]) if f' fsync ino={ino} chunk=' in p), '')
                m = re.search(r'gen=(\w+) nodes=(\d+),(\d+),(\d+) .*: 1 of 3 durable; need 2 \(rc=-1\)$', need)
                if end == 'none' and m and stamp(ln) - stamp(need) < 1:
                    degraded = next((p for p in reversed(log[:n]) if f'put_fragments ino={ino} ' in p and f'gen={m[1]} ' in p
                                     and 'published degraded' in p), '')
                    mark = next((p for p in reversed(log[:n]) if (d := re.search(r'node-dial-silent: node=(\d+) marked down', p))
                                 and d[1] in m.groups()[1:] and back - stamp(p) < 30), '')
                    if degraded and mark:
                        end, seen = 'commit-cut', ' || '.join(p[25:325] for p in (mark, degraded, need))
        returned = f'{back - first:.3f}' if first else 'unknown'
        print(f'K106 accept starved: failed call: {name} errno={err} ino={ino} returned {returned} s after the first refused '
              f'connection, refused-whole {"yes" if whole else "no"}, end={end}' + (f' [{seen}]' if seen else ''), flush=True)


class Writers:
    """A mount writing, fsyncing and closing small files from `threads` threads; every call's duration and errno kept."""
    def __init__(self, node, threads=2):
        self.m = k.Mount(c, node, f'mnt{node}-{time.time_ns()}')
        self.stop, self.ops, self.th = threading.Event(), [], []
        self.synced, self.failed = [], []  # files whose fsync() returned 0; (file, call that failed)
        self.bad = []  # (call, file, monotonic start, duration, errno) of every failed call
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
                try:
                    if name == 'open':
                        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o644)
                    elif name == 'write':
                        # A retry would hide the failed single-call contract.
                        written = os.write(fd, PAYLOAD)
                        if written != len(PAYLOAD):
                            err = f'short write {written}/{len(PAYLOAD)}'
                    elif name == 'fsync':
                        os.fsync(fd)
                    else:
                        c_fd, fd = fd, None
                        os.close(c_fd)
                except OSError as e:
                    err = e.errno
                self.ops.append((t0, time.monotonic() - t0, err, name))
                if name == 'fsync' and not err:
                    self.synced.append(path)
                if err:
                    self.bad.append((name, path, t0, time.monotonic() - t0, err))
                    if path not in self.synced:
                        self.failed.append((path, name))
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
                step_down(g, c.ep(by[leaders()[g]]), str(nid3))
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
            stall = settled = flagged = time.monotonic()
            flagged_wall = time.time()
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
                prog = bool(wr) and s != 'all_starved'
                last, mark, since, seen = -1, 0, time.monotonic(), 0
                while True:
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
                refusing = sum(count(i, r'accept-starved: set') > count(i, r'accept-starved: cleared') for i in ids)
                cleared_at = time.monotonic()
                clear_all()
                wait(lambda: total(r'accept-starved: cleared') - c0 >= len(ids), 'the flags clearing', 10)
                if s == 'six':
                    k395_report(episode, len(which), control, initial, CUT, warm, restored, lead, n_hand, wr)
                if s == 'two_starved':
                    c.procs[1].send_signal(signal.SIGCONT)
            if wr:
                wrong, (synced, old, new), other = read_back(wr, reach[0] if reach else 1)
                eio = [f'{o[3]}@{o[0] + o[1] - flagged:.1f}s after {o[1]:.1f}s' for o in wr.ops if o[2] == errno.EIO]
                print(f'K106 accept starved: end state: {s}: EIO {eio[:4]} of {len(eio)}; members refusing {refusing}/{len(ids)} from 0 to '
                      f'{cleared_at - flagged:.1f} s; read-back: fsync()ed {synced - len(wrong)}/{synced} right, failed files old {old} new {new} '
                      f'other {other[:4]}', flush=True)
                failed_call_lines(wr, ids, flagged_wall)
                assert not wrong, f'bytes of a successful fsync() lost or changed: (file, length or errno) {wrong[:8]}'
                assert not other, f'a failed call left other bytes: (file, call, length or errno) {other[:8]}'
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
            old = resource.prlimit(pid, resource.RLIMIT_NOFILE)

            def starve():
                # the lowest free number as the limit: a new descriptor is refused until a close frees a lower one
                used = {int(x) for x in os.listdir(f'/proc/{pid}/fd')}
                resource.prlimit(pid, resource.RLIMIT_NOFILE, (next(i for i in range(len(used) + 1) if i not in used), old[1]))

            since, cleared = count(3, r'accept-starved: set'), count(3, r'accept-starved: cleared')
            # the server logs a hand-over of group g by member 3 only while its flag is up: that line is the proof
            handed0, handed2 = count(3, r'group=0 accept-starved: leadership handed to member'), count(3, r'group=2 accept-starved: leadership handed to member')
            emfile = count(3, r'accept-starved: set \(Too many open files')
            starve()
            try:
                poke(3, 3, True, since)
                wait(lambda: count(3, r'accept-starved: set \(Too many open files') > emfile, 'the real EMFILE raising the flag')
                if os.environ.get('K106_PRLIMIT_FORCE_RED'):  # forced red: descriptors given back for 0.1 s, as closed connections do
                    resource.prlimit(pid, resource.RLIMIT_NOFILE, old)
                    time.sleep(0.1)
                    starve()
                # both groups must move before the flag can fall: a freed descriptor is starved again at once, and one more
                # dial is refused inside the wait; the loop ends only when both groups have a leader and neither is member 3
                end = time.monotonic() + 20 * k.SLOW
                while True:
                    ld = leaders(1)
                    if {0, 2} <= set(ld) and nid3 not in ld.values():
                        break
                    if time.monotonic() > end:
                        raise AssertionError(f'the hand-over did not happen in 20 s: {ld}\n' + c.last_run(3)[-2500:])
                    starve()
                    poke(3, 1)
                    time.sleep(0.2)
                assert count(3, r'group=0 accept-starved: leadership handed to member') > handed0, 'group 0 left member 3 without a hand-over while its flag was up'
                assert count(3, r'group=2 accept-starved: leadership handed to member') > handed2, 'group 2 left member 3 without a hand-over while its flag was up'
            finally:
                resource.prlimit(pid, resource.RLIMIT_NOFILE, old)
            wait(lambda: count(3, r'accept-starved: cleared') > cleared, 'the flag clearing after the limit was restored', 10)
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
