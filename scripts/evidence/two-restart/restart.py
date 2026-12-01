#!/usr/bin/env python3
"""python3 restart.py <built tree> <out dir> <two|one> <idle|busy|ended> <runs>

SIGKILL two members (2 and 3), or one (2 and 3 in turn), of a three-member loopback TCP cluster, start them again, and
from the moment every member answers `efs-mgmt raft-status` create a new 1 MiB file every 0.5 s for 20 s on a mount of
member 1 (open O_CREAT|O_EXCL, write, fsync, close; each file on its own thread, so a slow call delays no other).
POSIX, all members running: every call succeeds and the file holds the bytes written.

idle: nothing uses the mount while the members are down. busy: a file with 4 MiB written and not yet synced gets
fsync() right after the kill, so the mount talks to the dead members, and the members return while it may still run.
ended: as busy, but the members return only after that fsync() and the close() of the file have returned (the setting of
the K171 sighting). Members are down for EFS_DOWN_S (default 10) seconds, in ended at least that long.

All file calls are made by one child process (`worker`) that starts no program: a process that spawns a daemon while it
holds a descriptor on the mount makes the mount flush that file during the spawn.

A failed file's descriptor stays open. After the 20 s a second mount (member 2) reads every file (what is stored before
any retry), then fsync() is retried once on each failed descriptor, it is closed, and both mounts read it again.
result.json per series; member and mount logs of each run in <out>/run-N/. With a tree patched by trace.py (build
efs-fuse there) the mount log says why (lines `km-trace:`). EFS_EVIDENCE_PORTS=lo-hi is required; stores are deleted
with EFS_RUN_RM (default `rm -rf`). Linux, FUSE.
"""
import errno, hashlib, json, os, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

SIZE, EVERY, FOR = 1 << 20, 0.5, 20.0


def name_of(e):
    return errno.errorcode.get(e.errno, str(e.errno))


def timed(t0, fn, *a):
    """[errno name or 'ok', value, start and end in seconds after t0]."""
    s = time.monotonic()
    try:
        v, r = fn(*a), 'ok'
    except OSError as e:
        v, r = None, name_of(e)
    return r, v, [round(s - t0, 3), round(time.monotonic() - t0, 3)]


def look(path, data):
    """What a reader finds: 'equal', or the size and how it differs, or the errno."""
    try:
        size = os.stat(path).st_size
        with open(path, 'rb') as f:
            got = f.read()
    except OSError as e:
        return name_of(e)
    if got == data:
        return 'equal'
    same = next((i for i, (x, y) in enumerate(zip(got, data)) if x != y), min(len(got), len(data)))
    return 'size %d read %d first difference at %d%s' % (size, len(got), same,
                                                        ' all zeros' if got and not any(got) else '')


def content(seed, name):
    return hashlib.shake_128((seed + name).encode()).digest(SIZE)


def one_file(path, data, t0, rec, kept):
    r, fd, at = timed(t0, os.open, path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    rec['calls'] = [['open', r, None, at]]
    if r != 'ok':
        return
    for what, fn, a in (('write', os.write, (fd, data)), ('fsync', os.fsync, (fd,))):
        r, v, at = timed(t0, fn, *a)
        rec['calls'].append([what, r, v, at])
        if r != 'ok' or (what == 'write' and v != SIZE):
            kept[rec['name']] = fd  # kept open for the retry
            return
    r, v, at = timed(t0, os.close, fd)
    rec['calls'].append(['close', r, v, at])


def failed(rec):
    return any(r != 'ok' or (what == 'write' and v != SIZE) for what, r, v, _ in rec['calls'])


def worker(mnt, seed):
    """Every call on the mount's files, on command (one JSON list per line); one JSON answer per command."""
    kept, old, old_result, old_thread = {}, None, {}, None
    for line in sys.stdin:
        cmd, *args = json.loads(line)
        out = None
        if cmd == 'one':  # one file now
            rec = {'name': args[0], 'calls': []}
            one_file(os.path.join(mnt, args[0]), content(seed, args[0]), time.monotonic(), rec, kept)
            out = rec
        elif cmd == 'unsynced':
            old = os.open(os.path.join(mnt, 'unsynced'), os.O_WRONLY | os.O_CREAT, 0o644)
            assert os.write(old, os.urandom(4 * SIZE)) == 4 * SIZE
        elif cmd == 'sync-unsynced':
            kill = time.monotonic()
            old_thread = threading.Thread(target=lambda: old_result.update(fsync=timed(kill, os.fsync, old)),
                                          daemon=True)
            old_thread.start()
        elif cmd == 'close-unsynced':
            old_thread.join(120)
            assert not old_thread.is_alive(), 'the fsync of the unsynced file never returned'
            out = timed(time.monotonic(), os.close, old)
        elif cmd == 'series':
            t0 = args[0]  # CLOCK_MONOTONIC is the same in every process of the host
            recs, threads = [], []
            for n in range(int(FOR / EVERY)):
                time.sleep(max(0.0, t0 + n * EVERY - time.monotonic()))  # the interval between two files
                rec = {'name': 'f%02d' % n, 'calls': []}
                t = threading.Thread(target=one_file, daemon=True, args=(
                    os.path.join(mnt, rec['name']), content(seed, rec['name']), t0, rec, kept))
                t.start()
                recs.append(rec)
                threads.append(t)
            for t in threads:
                t.join(max(1.0, t0 + 120 - time.monotonic()))
            if old_thread:
                old_thread.join(60)
            out = {'files': recs, 'stuck': [r['name'] for r, t in zip(recs, threads) if t.is_alive()],
                   'old_fsync': old_result.get('fsync', 'still blocked') if old_thread else None}
        elif cmd == 'retry':
            t0 = args[0]
            out = {name: {'retry_fsync': timed(t0, os.fsync, fd), 'retry_close': timed(t0, os.close, fd)}
                   for name, fd in sorted(kept.items())}
            kept.clear()
        print(json.dumps(out), flush=True)


def run(k, c, victims, mode, down_s, res):
    c.start(1)
    for i in (2, 3):
        c.start(i, join=1)
    voters = lambda i, v: v == {0: (1, 7), 2: (1, 7)}
    c.wait_voters((1, 2, 3), voters)
    res['leaders_before'] = c.leader_placement(1)
    a = k.Mount(c, 1, 'mnta')
    seed = res['seed'] = os.urandom(8).hex()
    w = subprocess.Popen([sys.executable, '-u', __file__, 'worker', str(a.path), seed], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)

    def ask(*cmd):
        w.stdin.write(json.dumps(cmd) + '\n')
        w.stdin.flush()
        line = w.stdout.readline()
        assert line, 'the worker ended'
        return json.loads(line)

    try:
        first = ask('one', 'before')
        assert not failed(first), first['calls']
        if mode != 'idle':
            ask('unsynced')
        kill = time.monotonic()
        res['kill_wall'] = time.time()
        for i in victims:
            c.stop(i, signal.SIGKILL)
        if mode != 'idle':
            ask('sync-unsynced')
        if mode == 'ended':
            res['old_close'] = ask('close-unsynced')
        time.sleep(max(0.0, kill + down_s - time.monotonic()))  # the length of the outage
        restart = time.monotonic()
        for i in victims:
            c.start(i, join=1)
        end = restart + 60
        while not all(k.mgmt(c.env, 'raft-status', c.ep(i))[0] == 0 for i in (1, 2, 3)):  # until all three answer
            assert time.monotonic() < end, 'a member never answered'
            c.check_alive()
            time.sleep(0.05)
        t0 = time.monotonic()
        res.update(down_s=round(restart - kill, 3), answer_after_restart_s=round(t0 - restart, 3),
                   t0_wall=time.time())

        def watch_voters():
            c.wait_voters((1, 2, 3), voters)
            res['voters_after_s'] = round(time.monotonic() - t0, 3)

        watcher = threading.Thread(target=watch_voters, daemon=True)
        watcher.start()
        got = ask('series', t0)
        watcher.join(60)
        res['old_fsync'] = got['old_fsync']
        assert not got['stuck'], ('calls still blocked after 120 s', got['stuck'])
        recs = got['files']
        other = k.Mount(c, 2, 'mntc')
        for rec in recs:
            rec['failed'] = failed(rec)
            stored = look(other.path / rec['name'], content(seed, rec['name']))
            rec['stored_before_retry' if rec['failed'] else 'stored'] = stored
        retried = ask('retry', t0)
        for rec in recs:
            if rec['failed']:
                data = content(seed, rec['name'])
                rec.update(retried.get(rec['name'], {}))
                rec['stored_after_retry'] = look(other.path / rec['name'], data)
                rec['writer_reads_after_retry'] = look(a.path / rec['name'], data)
        res['files'] = recs
        res['marks_and_failures'] = [x[:400] for x in a.text().splitlines()
                                     if 'km-trace' in x or 'durable; need' in x or 'peers live' in x or
                                     'efs-fuse fsync' in x]
        c.check_alive()
    finally:
        w.stdin.close()
        try:
            w.wait(timeout=60)
        except subprocess.TimeoutExpired:
            w.kill()
            w.wait()


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'worker':
        return worker(*sys.argv[2:])
    tree, out, kill, mode, runs = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3], sys.argv[4], \
        int(sys.argv[5])
    assert kill in ('two', 'one') and mode in ('idle', 'busy', 'ended') and 'EFS_EVIDENCE_PORTS' in os.environ
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    k.EFSD = tree / 'efsd'  # the product daemon, not the tests' fault-hook build
    assert k.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    down_s = float(os.environ.get('EFS_DOWN_S', '10'))
    all_runs = []
    for n in range(1, runs + 1):
        work = Path(tempfile.mkdtemp(prefix='efs-restart-', dir=os.environ.get('TMPDIR')))
        # the helper hands out each port of the range once per process; the previous cluster is gone
        k.PORTS = iter(range(k.LOW, k.HIGH + 1))
        victims = (2, 3) if kill == 'two' else (2 + (n - 1) % 2,)
        res = {'n': n, 'kill': victims, 'mode': mode, 'verdict': 'NOTRUN'}
        c = k.Cluster(work, 'c', (1, 2, 3), env)
        try:
            run(k, c, victims, mode, down_s, res)
            res['verdict'] = 'RUN'
        except Exception as e:
            res['error'] = repr(e)[-3000:]
        finally:
            c.stop_all()
            keep = out / ('run-%d' % n)
            keep.mkdir()
            for f in list(c.mount_logs) + sorted(c.dir.glob('n*.log')):
                shutil.copy(f, keep / f.name)
            all_runs.append(res)
            (out / 'result.json').write_text(json.dumps(all_runs, indent=1))
        bad = [r for r in res.get('files', []) if r.get('failed')]
        print('run', n, res['verdict'], 'kill', victims, 'answer', res.get('answer_after_restart_s'), 'voters',
              res.get('voters_after_s'), 'failed', len(bad),
              [(r['name'], [x for x in r['calls'] if x[1] != 'ok'][:1]) for r in bad][:4],
              'bad stored', sum(r.get('stored', 'equal') != 'equal' for r in res.get('files', [])),
              res.get('error', ''), flush=True)
        assert subprocess.run(os.environ.get('EFS_RUN_RM', 'rm -rf') + ' "%s"' % work, shell=True,
                              stdout=subprocess.DEVNULL).returncode == 0
    print('DONE', sum(r['verdict'] == 'RUN' for r in all_runs), 'of', len(all_runs), 'runs completed;',
          sum(any(f.get('failed') for f in r.get('files', [])) for r in all_runs), 'with a failed file')


if __name__ == '__main__':
    main()
