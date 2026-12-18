#!/usr/bin/env python3
"""K414 start-up bound: one 35 s bound for the whole mount start-up, background and foreground.

Three private daemons on loopback (tests/k33_daemons.py). Members 2 and 3 join. Formation needs all three
promises; with member 3 stopped (arm c) or never started (no-member: only members 1 and 2 start) no member reports
kv_has_root. The mount is started through member 1 with `efs-fuse`, background (no -f) then -f.

No member ready: members 1 and 2 only, so no export exists; every member reports kv_has_root=0.
(Arm (c), a member that answers the protocol check and then never answers a declaration, is not built here: see the
commit message.)

Oracle, for each mode: the mount process ends with exit 1 within 35 s plus 5 s; its stderr carries one of the
start-up failure lines; nothing is left mounted in /proc/mounts and no efs-fuse process for the mount remains
when we look again at 45 s after the start.
Skipped (NOTRUN, exit 77) without FUSE.
"""
import os, re, signal, subprocess, sys, tempfile, time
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
MESSAGES = ('no node reports a Raft export', 'did not start serving within 35s', 'exited before serving')


def mounted_at(mnt):
    try:
        return f' {mnt} fuse' in Path('/proc/mounts').read_text().replace('\\040', ' ')
    except OSError:
        return False


def efs_fuse_running(mnt):
    return subprocess.run(['pgrep', '-f', str(mnt)], capture_output=True).returncode == 0


def run_mount(c, name, fg, stop_member_3):
    mnt = c.mnt / name
    mnt.mkdir(parents=True)
    logp = c.dir / f'{name}.log'
    args = [k.FUSE, c.ep(1), str(mnt), '-ofsname=none,subtype=efs-fuse']
    if fg:
        args.append('-f')   # after the mountpoint: efs-fuse parses options after it
    t0 = time.monotonic()
    stopped = False
    still_running = False
    with open(logp, 'w') as lg:
        p = subprocess.Popen(args, stdout=lg, stderr=subprocess.STDOUT, env=c.env)
        try:
            if stop_member_3:
                # Protocol check and discovery finish within milliseconds on loopback; member 3 is stopped before
                # formation can complete on its promise, so it is in the start-up loop and never answers.
                time.sleep(0.3)
                os.kill(c.procs[3].pid, signal.SIGSTOP)
                stopped = True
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
            if stopped:
                os.kill(c.procs[3].pid, signal.SIGCONT)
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


FAILS = []


def check(name, r):
    msg = [m for m in MESSAGES if m in r['text']]
    print(f"K414 {name}: exit={r['rc']} ended_s={r['parent_s']:.2f} mounted={r['mounted']} "
          f"efs-fuse left={r['alive']} message={msg or None}")
    for line in r['text'].splitlines():
        if line.startswith(('node ', 'ERROR', 'efs-fuse ', 'fetching', 'Could not', 'Cluster does not')) \
                or 'no node reports' in line:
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


def scenario(name, stop_member_3, members=(1, 2, 3)):
    # A fresh cluster per mode: a background run that resumes member 3 would let formation complete for the
    # foreground run on the same cluster, and that run would then not test the bound.
    for fg in (False, True):
        tag = f'{name}-{"fg" if fg else "bg"}'
        work = Path(tempfile.mkdtemp(prefix=f'efs-k414-{tag}-', dir=os.environ.get('TMPDIR')))
        env = {kk: v for kk, v in os.environ.items() if not kk.startswith('EFS_FAULT_')}
        c = Cluster(work, tag, [1, 2, 3], env)
        try:
            c.start(1)
            c.start(2, join=1)
            if 3 in members:
                c.start(3, join=1)
            # Three joined members form by themselves; two never form, so no export exists. Discovery lists the
            # members only once formation is proposed, so the mount starts right after that line.
            for i in [m for m in members if m != 1]:
                c.wait_log(1, r'membership: joining store .* at %s waits for formation' % re.escape(c.ep(i)))
            if 3 in members:
                c.wait_log(1, r'formation proposed: 3 members')
            r = run_mount(c, tag, fg, stop_member_3)
            if stop_member_3 and 'did not answer the protocol' in r['text']:
                FAILS.append((tag, 'member 3 was not answered at protocol check; the stall did not reach the loop'))
            check(tag, r)
        finally:
            c.stop_all()
            print(f'K414 {tag} evidence:', work)


scenario('no-member', stop_member_3=False, members=(1, 2))  # arm (c) is not built: see the commit message
if FAILS:
    for f in FAILS:
        print('FAIL K414 start-up bound:', *f)
    raise SystemExit(1)
print('PASS K414 start-up bound: no-member-ready, background and -f, ends within 35 s + 5 s with no mount and no process left')
