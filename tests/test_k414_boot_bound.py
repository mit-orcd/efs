#!/usr/bin/env python3
"""K414 start-up bound: one 35 s bound for the whole mount start-up, background and foreground.

Three private daemons on loopback (tests/k33_daemons.py). The mount is started through member 1 with `efs-fuse`,
background (no -f) then -f; each run uses a fresh cluster.

Arm (c): the member discovery lists answers the protocol check, then holds its next client declaration reply
(EFS_FAULT_HOLD_DECLARE_FILE, EFS_FAULTS builds only; discovery lists member 1 when the mount starts before the
formation proposal, so on this fixture the held member is one). Each gate is written 0.5 s after the
mount starts, when discovery and the protocol check are done; the next declaration is the start-up loop's, and it is
never answered, so no member serves RAFT_STATUS. Oracle: exit 1 within 35 s
plus 5 s. The cell reports how many members held a declaration.

No member ready: members 1 and 2 only, so no export exists; every member reports kv_has_root=0.

Oracle, for each run: exit 1 within 35 s plus 5 s; exactly one start-up failure line in stderr; nothing left mounted
in /proc/mounts and no efs-fuse process for the mount remains when we look again at 45 s after the start.
Skipped (NOTRUN, exit 77) without FUSE.
"""
import os, re, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k
from k33_daemons import Cluster

if not k.fuse_ok():
    print('K414 boot bound: NOTRUN (FUSE unavailable)')
    raise SystemExit(77)

BOUND_S = 35.0    # the one start-up bound (EFS_BOOT_BOUND_MS)
MARGIN_S = 5.0    # the oracle's margin over the bound
LOOK_S = 45.0     # look again this long after start: a child that outlives its parent is visible here
MESSAGES = ('no node reports a Raft export', 'did not start serving within 35s', 'exited before serving',
            'Could not discover cluster', 'no node answered the protocol check',
            'no member returned the committed membership record')
LIST_NODES = 12           # EFS_MSG_LIST_NODES (include/efs/protocol.h)
MEMBERSHIP_READ = 245     # EFS_MSG_MEMBERSHIP_READ (include/efs/protocol.h)
FAILS = []


def mounted_at(mnt):
    try:
        return f' {mnt} fuse' in Path('/proc/mounts').read_text().replace('\\040', ' ')
    except OSError:
        return False


def efs_fuse_running(mnt):
    return subprocess.run(['pgrep', '-f', str(mnt)], capture_output=True).returncode == 0


def first_ts(text, pattern):
    """The timestamp (ISO, sorts as text) of the first line matching pattern, or None."""
    m = re.search(r'^(\S+Z) .*' + pattern, text, re.M)
    return m[1] if m else None


def wait_for(path, text, timeout_s):
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        if path.exists() and text in path.read_text(errors='replace'):
            return
        time.sleep(0.05)   # a poll on the mount's own log, not a fixed wait
    raise RuntimeError(f'{text!r} not printed by the mount within {timeout_s} s')


def run_mount(c, name, fg, arm=None, nodes=None):
    mnt = c.mnt / name
    mnt.mkdir(parents=True)
    logp = c.dir / f'{name}.log'
    args = [k.FUSE, *(nodes or [c.ep(1)]), str(mnt), '-ofsname=none,subtype=efs-fuse']
    if fg:
        args.append('-f')   # after the mountpoint: efs-fuse parses options after it
    t0 = time.monotonic()
    still_running = False
    with open(logp, 'w') as lg:
        p = subprocess.Popen(args, stdout=lg, stderr=subprocess.STDOUT, env=c.env)
        try:
            if arm:
                # 'fetching metadata' is printed after the discovery and protocol check, before the start-up loop.
                wait_for(logp, 'fetching metadata', 15)
                arm()
            try:
                rc = p.wait(timeout=BOUND_S + LOOK_S)
                parent_s = time.monotonic() - t0
            except subprocess.TimeoutExpired:
                # Still running at the look: the start-up overshot the bound. Recorded, then cleaned up below.
                rc, parent_s, still_running = None, float('inf'), True
            left = t0 + LOOK_S - time.monotonic()
            if left > 0 and not still_running:
                time.sleep(left)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
    mounted = mounted_at(mnt)
    alive = still_running or efs_fuse_running(mnt)
    if mounted:
        subprocess.run(['fusermount3', '-u', str(mnt)], capture_output=True)
    if alive and not still_running:
        subprocess.run(['pkill', '-KILL', '-f', str(mnt)], capture_output=True)
    text = logp.read_text(errors='replace')
    return dict(rc=rc, parent_s=parent_s, mounted=mounted, alive=alive, text=text)


def check(name, r):
    msg = [m for m in MESSAGES if m in r['text']]
    print(f"K414 {name}: exit={r['rc']} ended_s={r['parent_s']:.2f} mounted={r['mounted']} "
          f"efs-fuse left={r['alive']} message={msg or None}")
    for line in r['text'].splitlines():
        if line.startswith(('node ', 'ERROR', 'efs-fuse ', 'fetching', 'Could not', 'Cluster does not', 'Discovered',
                            'protocol:')) or 'no node reports' in line:
            print('   |', line[:160])
    if r['rc'] != 1:
        FAILS.append((name, 'exit', r['rc']))
    if r['parent_s'] > BOUND_S + MARGIN_S:
        FAILS.append((name, 'ended after', round(r['parent_s'], 2), 's'))
    if r['mounted']:
        FAILS.append((name, 'left mounted'))
    if r['alive']:
        FAILS.append((name, 'an efs-fuse process outlived the mount attempt'))
    if 'did not start serving within 30s' in r['text']:
        FAILS.append((name, 'parent waited 30 s, not the 35 s bound (one bound, one message)'))
    if not msg:
        FAILS.append((name, 'no start-up failure message in stderr'))
    if sum(r['text'].count(m) for m in MESSAGES) != 1:
        FAILS.append((name, 'want exactly one start-up failure message'))


def scenario(name, fg, members, stall):
    # A fresh cluster per run: a background run that resumes a member would let formation complete for the
    # foreground run on the same cluster, and that run would then not test the bound.
    tag = f'{name}-{"fg" if fg else "bg"}'
    work = Path(tempfile.mkdtemp(prefix=f'efs-k414-{tag}-', dir=os.environ.get('TMPDIR')))
    env = {kk: v for kk, v in os.environ.items() if not kk.startswith('EFS_FAULT_')}
    gates = {i: work / f'declare-gate-{i}' for i in members}
    fifos = {i: work / f'declare-fifo-{i}' for i in members}
    c = Cluster(work, tag, [1, 2, 3], env)
    contacted = []
    try:
        for i in members:
            # Each member's hook is armed from its start; the gate file is written only just before the mount.
            extra = {'EFS_FAULT_HOLD_DECLARE_FILE': str(gates[i])} if stall else None
            c.start(i, join=None if i == 1 else 1, extra_env=extra, quota='256M')   # the 1 GiB default can exceed a host's safe maximum
        # Three joined members form by themselves; two never form, so no export exists. Discovery lists the
        # members only once formation is proposed, so the mount starts right after that line.
        for i in [m for m in members if m != 1]:
            c.wait_log(1, r'membership: joining store .* at %s waits for formation' % re.escape(c.ep(i)))
        if 3 in members and not stall:
            # No-member: wait for the proposal so discovery lists every member. The arm case starts the mount before
            # the proposal (formation completes about 0.6 s after it, which would make the export ready first); its
            # discovery then lists member 1, the one member the cell can hold on this fixture.
            c.wait_log(1, r'formation proposed: 3 members')
        def arm():
            for i in members:
                os.mkfifo(fifos[i])
                gates[i].write_text(f'1 {fifos[i]}\n')
        r = run_mount(c, tag, fg, arm=arm if stall else None)
        if stall:
            # The mount's start-up loop asks only the members it discovered. Peers also reach the hook (raft
            # connections): their held declarations are not the mount's and are reported apart.
            contacted[:] = sorted({int(m) for m in re.findall(r'node id=(\d+) ', r['text'])})
            held = [i for i in members if 'holds declaration' in c.log(i)]
            print(f'K414 {tag}: members the mount contacted: {contacted}; holding a declaration: {held}')
            if not contacted or any('holds declaration' not in c.log(i) for i in contacted):
                FAILS.append((tag, 'a member the mount contacted did not hold its start-up declaration'))
            # The held declaration is the start-up loop's: after the mount's protocol check ('fetching metadata'),
            # before the mount gives up ('no node reports'), and released by the cell (the held member logs it).
            hold = first_ts(c.log(contacted[0]), 'holds declaration') if contacted else None
            began = first_ts(r['text'], 'fetching metadata')
            gave_up = first_ts(r['text'], 'no node reports')
            if not (hold and began and hold >= began and (gave_up is None or gave_up >= hold)):
                FAILS.append((tag, f'hold {hold} not between fetching metadata {began} and give-up {gave_up}'))
        check(tag, r)
    finally:
        for i in members:
            if fifos[i].exists():
                try:
                    os.close(os.open(fifos[i], os.O_WRONLY | os.O_NONBLOCK))
                except OSError:
                    pass   # no reader yet: nothing to release
        if stall and contacted:
            try:
                c.wait_log(contacted[0], r'released declaration', timeout=10)
            except AssertionError:
                FAILS.append((tag, 'the held member did not log the release of its declaration'))
        c.stop_all()
        print(f'K414 {tag} evidence:', work)


for fg in (False, True):
    scenario('arm-c', fg, members=(1, 2, 3), stall=True)
for fg in (False, True):
    scenario('no-member', fg, members=(1, 2), stall=False)


def hold_scenario(fg, kind, rtype, holders, must_hold):
    """Arms (d) and (e): each member in holders holds its first request of type rtype (the daemon's
    EFS_FAULT_HOLD_REQUEST_FILE, any body) until the cell releases it. Arm (d), rtype LIST_NODES, holders (1, 2): the
    mount's bootstrap addresses are members 1 and 2, and discovery waits on each reply; member 2 is reached at 30 s,
    before the 35 s bound, so both builds hold on 1 and 2. Arm (e), rtype MEMBERSHIP_READ, holders (1, 2, 3): every
    member in the node table holds the membership read; the view loop tries node 1, 3 and 2 in turn, and a member that
    answers at once would end the stall (a run with only 1 and 2 held mounted via 3 at 30 s)."""
    tag = f'{kind}-{"fg" if fg else "bg"}'
    work = Path(tempfile.mkdtemp(prefix=f'efs-k414-{tag}-', dir=os.environ.get('TMPDIR')))
    env = {kk: v for kk, v in os.environ.items() if not kk.startswith('EFS_FAULT_')}
    gates = {i: work / f'list-gate-{i}' for i in (1, 2, 3)}
    fifos = {i: work / f'list-fifo-{i}' for i in (1, 2, 3)}
    c = Cluster(work, tag, [1, 2, 3], env)
    def hold_env(i):
        return {'EFS_FAULT_HOLD_REQUEST_FILE': str(gates[i])} if i in holders else None
    try:
        # Three members form, so a joined member answers declarations (an unformed joiner does not). Members 1 and 2
        # are the bootstrap addresses; member 3 is not one.
        c.start(1, extra_env=hold_env(1), quota='256M')
        c.start(2, join=1, extra_env=hold_env(2), quota='256M')
        c.start(3, join=1, extra_env=hold_env(3), quota='256M')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        for i in holders:
            os.mkfifo(fifos[i])
            gates[i].write_text(f'{rtype} -1 0 {fifos[i]}\n')
        r = run_mount(c, tag, fg, nodes=[c.ep(1), c.ep(2)])
        held = [i for i in holders if f'EFS_FAULT_HOLD_REQUEST_FILE holds type={rtype}' in c.log(i)]
        print(f'K414 {tag}: members holding type {rtype}: {held}')
        if not set(must_hold) <= set(held):
            FAILS.append((tag, f'members {list(must_hold)} did not hold their type-{rtype} request'))
        check(tag, r)
    finally:
        for i in holders:
            if fifos[i].exists():
                try:
                    os.close(os.open(fifos[i], os.O_WRONLY | os.O_NONBLOCK))
                except OSError:
                    pass
        c.stop_all()
        print(f'K414 {tag} evidence:', work)


for fg in (False, True):
    hold_scenario(fg, 'discovery', LIST_NODES, holders=(1, 2), must_hold=(1, 2))
for fg in (False, True):
    # The view loop reaches member 1 first and waits its 30 s there; the bound (35 s) or the parent's kill ends the run
    # before a later member is tried, so only member 1's hold is a requirement. Members 2 and 3 are held too, so that
    # an answer from any of them would be the only way past the stall.
    hold_scenario(fg, 'view', MEMBERSHIP_READ, holders=(1, 2, 3), must_hold=(1,))
if FAILS:
    for f in FAILS:
        print('FAIL K414 start-up bound:', *f)
    raise SystemExit(1)
print('PASS K414 start-up bound: arm (c) and no-member-ready, background and -f, end within 35 s + 5 s with no mount and no process left')
