#!/usr/bin/env python3
"""K130 mounted cell: a leader change during the first REPORT pull of a whole-chunk rewrite.

Three members, loopback, two mounts (A on member 1, B on member 3). Both groups' leaders are placed on member 2, so
neither mount sits on the leader. Per round, a fresh file: pwrite() of the whole chunk + fsync(), pwrite() of 4 KiB +
fsync() (a span), then the rewrite: pwrite() of the whole chunk and fsync() in a thread. The fault-build client holds the
rewrite's first REPORT after its answer (STALE: the whole-chunk image does not name the span) and before the pull
(tests/faults/fullwait-client, EFS_FAULT_U1_HOLD phase `reply`, the rewrite's inode only). While it is held the leaders of
both groups change:
  stepdown  efs-mgmt raft-step-down of groups 0 and 2 from member 2 to member 1 (group 0's transfer waits for the held
            request, so on devel it ends right after the release: the pull itself runs before the leader moves)
  stop      SIGSTOP of member 2's own pid (SIGCONT after fsync() returned); the pull meets a halted leader and an election
the hold is released at once after the change starts. fsync()'s result is recorded (0 or errno); the file is then
read through mount B and compared with what was written.
POSIX: fsync() returning 0 means the new bytes are durable and visible; an errno on a healthy majority (two of three
members up) breaks the invariant of K130 (a write must not get EIO on a healthy cluster) and fails the cell too.
On a mismatch with fsync() 0 the inode's metadata (raft-getattr, raft-getchunks) is printed before any loss claim.
K130_ROUNDS (default 1) rounds per mode (reading the leaders with member 2 halted costs about 32 s: status probes the halted member). Skipped (NOTRUN) without FUSE.
"""
import atexit, datetime, errno, json, os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons
import k130_order
from k33_daemons import Cluster, Mount, fuse_ok, payload, place_leaders, SLOW

if not fuse_ok():
    print('K130 leader change during the REPORT pull: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
CS, SMALL = 128 * 1024, 4096
ROUNDS = int(os.environ.get('K130_ROUNDS', '1'))
# Owed arms (K130): --sigterm: the leader gets SIGTERM instead of SIGSTOP (K130_ROUNDS rounds, member 2 restarted each round);
# --stacks: one step-down round in which the held step-down's wait is looked at: the stacks of member 2's threads and of the mount.
# --shell: the held step-down is run by a plain shell script in its own screen (cwd /, timed with date) instead of the test's
# threads; --strace: the test's threads run it as usual while strace -f follows the test process (file: work/strace.txt).
SIGTERM, SHELL, STRACE = '--sigterm' in sys.argv, '--shell' in sys.argv, '--strace' in sys.argv
STACKS = '--stacks' in sys.argv or SHELL or STRACE
DIAG = '--stacks' in sys.argv
# --rdonly: no leader change; a process started before the hold opens the held file O_RDONLY and closes it during the hold (its close() must not wait for
# another descriptor's REPORT: PASS < 100 ms).
RDONLY = '--rdonly' in sys.argv
SCREEN_ENV = dict(os.environ, SCREENDIR=os.environ.get('K130_SCREENDIR', '/tmp/k431-screen'))
MODES = ('rdonly',) if RDONLY else ('term',) if SIGTERM else ('stepdown',) if STACKS else ('stepdown', 'stop')
work = Path(tempfile.mkdtemp(prefix='efs-k130l-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'k130l', [1, 2, 3], env)
bad = []

# efs-mgmt runs from a helper started now, before any mount is open. A process this test spawned while its own descriptor on
# the held file was open closed that descriptor at exec, a non-last close: FUSE_FLUSH, which queues behind the held REPORT on the
# inode's append stripe (src/client/efs_fuse/append.c:220), so the spawn waited the whole hold (8 s) for the harness, not the member.
_HELPER = ('import json,subprocess,sys\n'
           'for l in sys.stdin:\n'
           '    a,e=json.loads(l)\n'
           '    p=subprocess.run(a,capture_output=True,text=True,env=e,timeout=60)\n'
           '    print(json.dumps([p.returncode,p.stdout+p.stderr]),flush=True)\n')
_helper = subprocess.Popen([sys.executable, '-c', _HELPER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, close_fds=True)
_helper_mu = threading.Lock()
_RO = ('import json,os,sys,time\n'
       'for l in sys.stdin:\n'
       '    t0=time.monotonic(); fd=os.open(l.strip(),os.O_RDONLY); t1=time.monotonic(); ce=0\n'
       '    try: os.close(fd)\n'
       '    except OSError as e: ce=e.errno\n'
       '    t2=time.monotonic()\n'
       '    print(json.dumps([t1-t0,t2-t1,ce]),flush=True)\n')
_ro = subprocess.Popen([sys.executable, '-c', _RO], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, close_fds=True)
atexit.register(_ro.stdin.close)
import atexit; atexit.register(_helper.stdin.close)


def mgmt(env, *args):
    with _helper_mu:
        _helper.stdin.write(json.dumps([[str(k33_daemons.MGMT), *args], env]) + '\n')
        _helper.stdin.flush()
        rc, out = json.loads(_helper.stdout.readline())
    return rc, out


def leaders_off(old, timeout=30):
    """Both groups led by a member other than `old`, as member 1 and 3 report it (member `old` may be halted)."""
    end = time.monotonic() + timeout * SLOW
    while time.monotonic() < end:
        rc, out = mgmt(c.env, 'status', c.ep(1))
        led = {}
        for nid, rest in re.findall(r'^\s+node (\d+): leads (.*)$', out, re.M):
            for g in re.findall(r'group (\d+) \(term \d+\)', rest):
                led[int(g)] = int(nid)
        if all(g in led and led[g] != c.node_id(old) for g in (0, 2)):
            return led
        time.sleep(0.1)
    raise AssertionError('leaders did not leave member %d:\n%s' % (old, out))


def change_leaders(mode):
    """stop: member 2 is halted. stepdown: the transfers start in threads and the caller joins them (group 0's transfer
    waits for the held REPORT's in-flight request, up to the hold's 8 s). Either way the caller releases the held answer
    at once, so the pull goes out while the leaders move."""
    if mode == 'term':
        c.expect_exit(2)
        os.kill(c.procs[2].pid, signal.SIGTERM)  # an orderly stop: it drains, relinquishing leadership first
        return None, []
    if mode == 'stop':
        os.kill(c.procs[2].pid, signal.SIGSTOP)  # an election takes longer than the hold's 8 s: release at once
        return None, []

    def step(g):
        end = time.monotonic() + 30 * SLOW
        tries, t_in = 0, time.monotonic()
        while True:
            rc, out = mgmt(c.env, 'raft-step-down', c.ep(2), str(g), str(c.node_id(1)))
            if rc == 0 or 'rc=-13' not in out or time.monotonic() > end:  # BUSY: target not caught up yet, as in place_leaders
                if tries:
                    print(f'K130 raft-step-down group {g}: {tries} BUSY answer(s) before the end, first at +{first - t_in:.2f} s: {first_out.strip()}; last {time.monotonic() - t_in:.2f} s', flush=True)
                break
            tries += 1
            if tries == 1:
                first, first_out = time.monotonic(), out
            time.sleep(.1)
        assert rc == 0, out
    ts = [threading.Thread(target=step, args=(g,)) for g in (0, 2)]
    for t in ts:
        t.start()
    return None, ts


def round_(a, b, mode, k):
    name = f'{mode}-{k}'
    fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    stopped = False
    ro = None
    try:
        for _ in range(3):  # the mount keeps writes back only once it asked to, at its third use (K236)
            os.pread(fd, 1, 0)
        assert os.pwrite(fd, payload(name + '-0', CS), 0) == CS
        os.fsync(fd)
        assert os.pwrite(fd, payload(name + '-1', SMALL), 0) == SMALL
        os.fsync(fd)  # a span of the chunk is published
        ino = os.fstat(fd).st_ino
        last = payload(name + '-2', CS)
        fifo = work / f'{name}.release'
        os.mkfifo(fifo)
        rel = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        if SHELL:  # a plain shell in its own screen, cwd /, started while nothing is held; it waits for the file 'go'
            sd = work / 'sd.sh'
            sd.write_text(f'cd /\nwhile [ ! -e {work}/go ]; do sleep 0.02; done\ns=$(date +%s.%N)\n'
                          f'{k33_daemons.MGMT} raft-step-down {c.ep(2)} 0 {c.node_id(1)} > {work}/sd.res 2>&1\n'
                          f'echo "rc=$? start=$s end=$(date +%s.%N)" >> {work}/sd.res\necho done > {work}/sd.done\n')
            subprocess.run(['screen', '-dmS', 'k130sd', 'bash', str(sd)], env=SCREEN_ENV, check=True)
        # strace attaches before the hold: the first spawn during the hold is what it must see
        if STRACE:
            subprocess.run(['screen', '-dmS', 'k130strace', 'strace', '-f', '-tt', '-T', '-e', 'trace=process,file,close,close_range', '-p', str(os.getpid()),
                            '-o', str(work / 'strace.txt')], env=SCREEN_ENV, check=True)
            end_ = time.monotonic() + 5
            while not (work / 'strace.txt').exists():
                assert time.monotonic() < end_, 'strace did not attach'
                time.sleep(0.02)
        (work / 'hold').write_text(f'reply 0 {fifo} {ino}\n')
        mark = len(a.text())
        assert os.pwrite(fd, last, 0) == CS
        res = {}

        def sync():
            t = time.monotonic()
            try:
                os.fsync(fd)
                res['fsync'] = 0
            except OSError as e:
                res['fsync'] = e.errno
            res['s'] = time.monotonic() - t
            res['end'] = time.time()
        t = threading.Thread(target=sync)
        t.start()
        ready = Path(f'{fifo}.ready')
        end = time.monotonic() + 5
        while not ready.exists():
            assert time.monotonic() < end, (name, 'the rewrite REPORT was not held', a.text()[-3000:])
            time.sleep(0.01)
        stopped = mode == 'stop'
        if SHELL:  # the waiting script was started before the hold (see below): only touching 'go' is done while the REPORT is held
            print(f'K130 {name}: the REPORT is held since {time.time():.3f} (epoch); go', flush=True)
            (work / 'go').write_text('go')
            led, moving = None, []
            end_ = time.monotonic() + 12
            while not (work / 'sd.done').exists() and time.monotonic() < end_:
                time.sleep(0.02)
            print(f'K130 {name}: at {time.time():.3f} (epoch) the shell step-down {"finished" if (work / "sd.done").exists() else "is still running"}:\n'
                  + (work / 'sd.res').read_text(), flush=True)
        elif mode == 'rdonly':  # process B (the helper, started before any mount) opens and closes the held file read-only
            ros = []
            for where, mnt in (('same mount', a), ('other mount', b)):
                _ro.stdin.write(f'{mnt.path / name}\n')
                _ro.stdin.flush()
                ros.append(json.loads(_ro.stdout.readline()))
                print(f'K130 {name}: read-only open on the {where}: {ros[-1][0] * 1000:.1f} ms, close {ros[-1][1] * 1000:.1f} ms, close() returned '
                      f'{"0" if not ros[-1][2] else errno.errorcode[ros[-1][2]]} (during the held REPORT)', flush=True)
            ro = [0, max(r[1] for r in ros), max(r[2] for r in ros)]
            led, moving = 'unchanged', []
        else:
            t_change = time.time()
            led, moving = change_leaders(mode)
            t_sent = time.time()
        if STRACE:
            for m in moving:
                m.join(3)
            print(f'K130 {name}: step-down calls after 3 s: {[m.is_alive() for m in moving]}', flush=True)
        if DIAG:  # the step-down waits (8 s) behind the hold: look at the daemon and the mount while it does
            for m in moving:
                m.join(1.5)
            print(f'K130 {name}: now {datetime.datetime.utcnow().isoformat()}Z', flush=True)
            print(f'K130 {name}: step-down calls still waiting after 1.5 s: {[m.is_alive() for m in moving]}', flush=True)
            import faulthandler
            print(f'K130 {name}: Python stacks of this test process:', flush=True)
            faulthandler.dump_traceback(file=sys.stdout, all_threads=True)
            sys.stdout.flush()
            port = c.ep(2).rsplit(':', 1)[1]
            for cmd in (['ss', '-ltn', f'sport = :{port}'], ['ss', '-tn', f'( sport = :{port} or dport = :{port} )']):
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                print(f'K130 {name}: {" ".join(cmd)}:\n{p.stdout}', flush=True)
            ps = subprocess.run(['ps', '-u', str(os.getuid()), '-o', 'pid,etime,stat,wchan:24,args'], capture_output=True, text=True).stdout
            kids = subprocess.run(['ps', '--ppid', str(os.getpid()), '-o', 'pid,ppid,etime,stat,wchan:24,args'], capture_output=True, text=True).stdout
            pipes = {}
            for fdn in os.listdir('/proc/self/fd'):
                try:
                    lk = os.readlink(f'/proc/self/fd/{fdn}')
                except OSError:
                    continue
                if lk.startswith('pipe:'):
                    pipes[lk] = fdn
            holders = []
            for pid_ in filter(str.isdigit, os.listdir('/proc')):
                try:
                    for fdn in os.listdir(f'/proc/{pid_}/fd'):
                        lk = os.readlink(f'/proc/{pid_}/fd/{fdn}')
                        if lk in pipes and int(pid_) != os.getpid():
                            holders.append(f'{lk} held by pid {pid_} fd {fdn}: {open(f"/proc/{pid_}/cmdline").read().replace(chr(0), " ")[:100]}')
                except OSError:
                    continue
            print(f'K130 {name}: pipes of the test process {sorted(pipes)}; other holders:\n' + '\n'.join(holders), flush=True)
            newest = subprocess.run('ps -eo pid,ppid,user,etime,stat,wchan:24,args --sort=start_time | tail -14', shell=True, capture_output=True, text=True).stdout
            print(f'K130 {name}: the newest processes on the host:\n{newest}', flush=True)
            print(f'K130 {name}: children of the test process:\n{kids}', flush=True)
            print(f'K130 {name}: processes naming efs-mgmt:\n' + '\n'.join(l for l in ps.splitlines() if 'efs-mgmt' in l and 'ps -u' not in l), flush=True)
            mg = [l.split()[0] for l in ps.splitlines() if 'efs-mgmt raft-step-down' in l and f':{port} ' in l]
            for who, pid in [(f'efs-mgmt step-down client {m}', m) for m in mg] + [('member 2 (the leader)', c.procs[2].pid), ('mount A', a.p.pid)]:
                for tool in (['gdb', '-batch', '-p', str(pid), '-ex', 'thread apply all bt'], ['pstack', str(pid)]):
                    try:
                        p = subprocess.run(tool, capture_output=True, text=True, timeout=60)
                    except (OSError, subprocess.TimeoutExpired) as e:
                        print(f'K130 STACKS {who} {tool[0]}: {e}', flush=True)
                        continue
                    if p.stdout.count('#0'):
                        print(f'K130 STACKS {who} pid {pid} via {tool[0]}:\n{p.stdout}', flush=True)
                        break
                    print(f'K130 STACKS {who} {tool[0]} gave nothing: {p.stderr[-300:]}', flush=True)
            rc_, out_ = mgmt(c.env, 'status', c.ep(1))
            print(f'K130 {name}: status while the step-down waits:\n{out_}', flush=True)
        if STACKS:
            print(f'K130 {name}: releasing the hold at {datetime.datetime.utcnow().isoformat()}Z', flush=True)
        os.write(rel, b'R')  # the pull goes out while the leaders move
        t.join()
        if stopped:
            t_lo = time.monotonic()
            led = leaders_off(2)  # member 2 is still halted: neither group may be led by it (asserted inside)
            print(f'K130 {name}: new leaders read in {time.monotonic() - t_lo:.2f} s with member 2 halted', flush=True)
            os.kill(c.procs[2].pid, signal.SIGCONT)  # fsync() has its result; the old leader returns as a follower
            stopped = False
        for m in moving:
            m.join()
        t_end = time.time()
        if mode == 'term':  # SIGTERM drains the daemon; it is restarted from its store for the next round
            c.wait_exit(2, timeout=60)
            led = leaders_off(2)
            c.restart(2)
            c.wait_members([1, 2, 3], 3)
        led = led or leaders_off(2)
        got_close = None
        try:
            os.close(fd)
            got_close = 0
        except OSError as e:
            got_close = e.errno
        fd = -1
        log = a.text()[mark:]
        assert STACKS or RDONLY or re.search(rf'u1-released phase=reply ino={ino} ci=0 rc=0\n', log), (name, 'hold not released by the test')
        stale = re.findall(r'report-stale: .*', log)
        rc = res['fsync']
        got = (b.path / name).read_bytes()
        word = 'OK' if rc == 0 else errno.errorcode[rc]
        once = len(stale) == 1 and 'replayed=1 ' in stale[0]  # the row's point: the first REPORT of the rewrite is refused and replayed
        if mode == 'term':
            print(f'K130 {name}: report-stale lines: {stale}', flush=True)
            once = True  # recorded, not asserted: a draining leader may add rounds
        order = ''
        if mode in ('stepdown', 'stop') and not (STACKS or RDONLY):
            h = k130_order.holds(log, ino)
            rc_ = k130_order.receipts(c, ino, t_change)
            inside = 'released_reply' in h and t_change - .002 <= h['released_reply'] and (rc_[0][0] if rc_ else res['end']) >= t_change
            order = (f' ORDER: change issued {h.get("released_reply", 0) - t_change:.3f} s before the pull was released, change finished '
                     f'{t_end - h.get("released_reply", 0):+.3f} s after the release, apply {((rc_[0][0] if rc_ else res["end"]) - t_change):+.3f} s after the change '
                     f'({rc_[0][1] + " receipt attempts=" + str(rc_[0][2]) if rc_ else "no receipt line, fsync() returned"}), {"change before the pull" if inside else "NOT FORCED"}')
            if not inside:
                rc = rc or -1
        ok = rc == 0 and got_close == 0 and got == last and once and (ro is None or ro[1] < 0.1)
        flag = '' if once else ' NOT exactly one with replayed=1'
        note = '' if mode in ('stop', 'term', 'rdonly') else ' (step-down done in ms during the hold, before the pull)'
        print(f'K130 {name}: leaders after {led}, fsync {word} after {res["s"]:.2f} s, close {got_close}, read-back through B '
              f'{"exact" if got == last else "DIFFERS (%d bytes)" % len(got)}, {len(stale)} report-stale line(s){flag}{note}{order}', flush=True)
        if not ok:
            bad.append(name)
            if rc == 0 and got != last:  # data-loss claim: read the inode's metadata first
                for cmd in (('raft-getattr', c.ep(1), str(ino)), ('raft-getchunks', c.ep(1), str(ino))):
                    print(f'K130 {name}: efs-mgmt {" ".join(cmd[:1] + cmd[2:])}:\n{mgmt(c.env, *cmd)[1]}', flush=True)
    finally:
        if stopped:
            os.kill(c.procs[2].pid, signal.SIGCONT)
        if fd >= 0:
            os.close(fd)
    if STRACE:  # the strace this test started, by its exact pid
        for pid_ in subprocess.run(['pgrep', '-f', f'^strace -f -tt -T -e trace=process,file,close,close_range -p {os.getpid()} '], capture_output=True, text=True).stdout.split():
            os.kill(int(pid_), signal.SIGTERM)
    place_leaders(c, 2)  # member 2 is the leader again for the next round


t0 = time.time()
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    place_leaders(c, 2)
    normal = k33_daemons.FUSE
    k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
    try:
        a = Mount(c, 1, 'mnta', env=dict(env, EFS_FAULT_U1_HOLD=str(work / 'hold')))
    finally:
        k33_daemons.FUSE = normal
    b = Mount(c, 3, 'mntb')
    for mode in MODES:
        for k in range(ROUNDS):
            round_(a, b, mode, k)
    assert not bad, f'K130 leader change: RED in {bad}'
    if len(MODES) == 1:
        print(f'K130 leader change, arm {MODES[0]}, {ROUNDS} rounds: PASS ({time.time() - t0:.1f} s)')
    else:
        print(f'K130 leader change during the REPORT pull, {ROUNDS} stop rounds (leader halted during the pull) and {ROUNDS} stepdown rounds '
              f'(step-down done in ms during the hold, before the pull): PASS ({time.time() - t0:.1f} s)')
finally:
    if 2 in c.procs:
        try:
            os.kill(c.procs[2].pid, signal.SIGCONT)
        except OSError:
            pass
    c.stop_all()
    if sys.exc_info()[0] is not None or STACKS:
        print('kept', work)
    else:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
