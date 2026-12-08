#!/usr/bin/env python3
"""K236 review point 3(b), 3(c): what two callers get when a member is lost while one rights query tells the other
metadata group and a second query for the same file waits for it. Evidence script, not a gate line (one variant waits
30 s by design).

Three loopback members (TCP). The run needs the two metadata groups led by different members and is started again
until they are. Both mounts sit on the third member. The creating mount's worker is held (fault build), so the new
file's rights row is still to be told to the other group. Then, with the other group's leader stopped (SIGSTOP, its
connections stay open):
  teller   the creating mount's fsync() of the new file (its first flush asks the home group's leader, which tells)
  waiter   0.3 s later another mount's stat() of the file (same member, same file: it waits for the teller)
and 0.3 s after that the creating mount's worker is let go (so no later time is this script's own hold) and, by
variant:
  kill     the stopped leader is killed (SIGKILL): its connections close
  hang     nothing: the leader stays stopped
  stop     the answering member (the home group's leader) is stopped with SIGTERM; its exit is timed
Prints one JSON line (the four rights-query variants also print it before the cleanup, as `result {...}`; stop can then hang
in the cleanup behind its blocked fsync()): leaders, members, and per caller the return value and the seconds from its own start (the
event comes 0.6 s after fsync()'s start and 0.3 s after stat()'s). A caller still blocked 45 s later is named in
left_blocked; its time then includes the end of the run.
Run it in a tree built as it is (wait 0.9 s) and in one built with HOST_DELEGATION_PARK_MS 0 (no wait) and compare.
  stop-resume  as stop, and the stopped leader is resumed (SIGCONT) 0.1 s after the SIGTERM: the other leader answers
  ordinary-stop  no rights query: mount calls that cross the two groups (mkdir, rename) block on the stopped leader,
           then the other group's leader is stopped with SIGTERM and its exit is timed. Runs on a tree from before K236
           too: EFS_BIN names the tree whose efsd, efs-fuse and efs-mgmt are used.
Usage: tell_leader_lost.py kill|hang|stop|stop-resume|ordinary-stop"""
import json, os, shutil, signal, sys, tempfile, threading, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k

variant = sys.argv[1]
assert variant in ('kill', 'hang', 'stop', 'stop-resume', 'ordinary-stop'), __doc__
if os.environ.get('EFS_BIN'):
    tree = Path(os.environ['EFS_BIN']).resolve()
    k.root = tree
    k.EFSD, k.MGMT, k.FUSE = tree / 'tests/faults/efsd', tree / 'efs-mgmt', tree / 'efs-fuse'


def stop_member(proc, out):
    start = time.monotonic()
    proc.send_signal(signal.SIGTERM)
    return start


def exited(proc, start, out):
    try:
        proc.wait(timeout=90)
        out['member_exit_s'] = round(time.monotonic() - start, 2)
    except Exception:
        proc.kill()
        proc.wait()
        out['member_exit_s'] = 'not in 90 s, killed'


def ordinary(cluster, out, led, third):
    m = k.Mount(cluster, third, 'plain')
    for i in range(24):
        os.mkdir(m.path / f'd{i}')
        os.close(os.open(m.path / f'd{i}' / 'f', os.O_CREAT | os.O_WRONLY))
    lost = cluster.procs.pop(led[2])
    lost.send_signal(signal.SIGSTOP)
    try:
        calls = {}
        ops = [(f'mkdir{i}', lambda i=i: os.mkdir(m.path / f'd{i}' / 'new')) for i in range(12)]
        ops += [(f'rename{i}', lambda i=i: os.rename(m.path / f'd{i}' / 'f', m.path / f'd{i + 12}' / f'g{i}')) for i in range(12)]
        ops = [(n, op) for n, op in ops if n.startswith(os.environ.get('OPS', ''))]   # OPS=mkdir or rename: only those
        threads = {n: threading.Thread(target=timed, args=(calls, n, op), daemon=True) for n, op in ops}
        for t in threads.values():
            t.start()
        time.sleep(1)
        out['blocked_at_stop'] = sum(t.is_alive() for t in threads.values())
        out.update(stopped_leader=led[2], answering=led[0], mount_on=third)
        answering = cluster.procs.pop(led[0])
        exited(answering, stop_member(answering, out), out)
    finally:
        lost.kill()
        lost.wait()
    for t in threads.values():
        t.join(60)
    out['left_blocked'] = [n for n, t in threads.items() if t.is_alive()]
    values = [v for v, _ in calls.values()]
    out['answers'] = {v: values.count(v) for v in set(values)}


def timed(out, name, call):
    start = time.monotonic()
    try:
        value = call()
    except OSError as e:
        value = f'-1 errno {e.errno}'
    out[name] = (str(value), round(time.monotonic() - start, 2))


def once(work):
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    cluster = k.Cluster(work, 'c', (1, 2, 3), env)
    out, lost = {'variant': variant}, None
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1)
        cluster.wait_members([1, 2, 3], 3)
        led = cluster.leader_placement(1)
        if led[0] == led[2]:
            return None   # one member leads both groups: the telling would not cross members
        third = ({1, 2, 3} - {led[0], led[2]}).pop()
        if variant == 'ordinary-stop':
            ordinary(cluster, out, led, third)
            return out
        control, held = work / 'hold', work / 'worker'
        os.mkfifo(held)
        normal = k.FUSE
        try:
            k.FUSE = k.root / 'tests/faults/fullwait-client'
            creator = k.Mount(cluster, third, 'creator', env=dict(env, EFS_FAULT_U1_HOLD=str(control)))
        finally:
            k.FUSE = normal
        other = k.Mount(cluster, third, 'other')
        worker = os.open(held, os.O_RDWR | os.O_NONBLOCK)
        control.write_text(f'created-view 0 {held}\n')
        fd = os.open(creator.path / 'f', os.O_CREAT | os.O_EXCL | os.O_RDWR)
        try:
            creator.wait_log(r'u1-held phase=created-view ')
            home = 0 if os.fstat(fd).st_ino & 1 else 2   # odd inode: group 0 (efs_raft_shard_group)
            out.update(home_leader=led[home], other_leader=led[home ^ 2], mounts_on=third)
            assert os.pwrite(fd, b'A' * 4096, 0) == 4096
            lost = cluster.procs.pop(led[home ^ 2])   # ours from here: the harness would call a stopped member dead
            lost.send_signal(signal.SIGSTOP)
            teller = threading.Thread(target=timed, args=(out, 'fsync', lambda: os.fsync(fd)))
            waiter = threading.Thread(target=timed, args=(out, 'stat', lambda: os.stat(other.path / 'f').st_size))
            teller.start()
            time.sleep(0.3)
            out['fsync_blocked_at_0.3s'] = teller.is_alive()
            waiter.start()
            time.sleep(0.3)
            out['stat_blocked_at_0.3s'] = waiter.is_alive()
            if variant == 'kill':
                lost.kill()
            elif variant == 'stop-resume':
                answering = cluster.procs.pop(led[home])
                start = stop_member(answering, out)
                time.sleep(0.1)
                lost.send_signal(signal.SIGCONT)
                exited(answering, start, out)
            elif variant == 'stop':
                answering = cluster.procs.pop(led[home])
                start = time.monotonic()
                answering.send_signal(signal.SIGTERM)
                try:
                    answering.wait(timeout=90)
                    out['member_exit_s'] = round(time.monotonic() - start, 2)
                except Exception:
                    answering.kill()
                    answering.wait()
                    out['member_exit_s'] = 'not in 90 s, killed'
            os.write(worker, b'G')   # from here the creating mount's own worker asks too, as it would unheld
            teller.join(45)
            waiter.join(45)
            out['left_blocked'] = [n for n, t in (('fsync', teller), ('stat', waiter)) if t.is_alive()]
        finally:
            if lost:
                lost.kill()   # SIGTERM stays pending on a stopped process
                lost.wait()
            if not out.get('left_blocked'):
                os.close(fd)
            print('result ' + json.dumps(out), flush=True)   # before the cleanup, which a blocked fsync() can hold
        return out
    finally:
        cluster.stop_all()


def main():
    for attempt in range(8):
        work = Path(tempfile.mkdtemp(prefix='efs-k236-tell-'))
        try:
            out = once(work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if out:
            out['attempt'] = attempt + 1
            print(json.dumps(out), flush=True)
            return
    print(json.dumps({'variant': variant, 'error': 'one member led both groups in 8 clusters'}))


if __name__ == '__main__':
    main()
