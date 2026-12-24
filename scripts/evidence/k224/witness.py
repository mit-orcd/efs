#!/usr/bin/env python3
"""python3 witness.py <built tree> <out dir> <rounds>

K224 mounted witness: does mount B's efs-fuse die while truncate()s run and its table of one directory's inodes grows?
Three loopback TCP members, mount A on member 1, mount B on member 2. Each round, in a new directory (so B starts with a
short table for it):
  A creates K224_OLD (200) files of 1 KiB; B opens each and keeps it open (its rows stay).
  K224_TRUNC (16) threads on B call truncate(path, n) and open(O_WRONLY|O_TRUNC) on those files without pause, while
  K224_CREATE (8) threads on A create K224_NEW (800) empty files and K224_LOOK (8) threads on B open each as soon as it
  exists and keep it open, which takes the directory past rows 257 and 513 during the truncates (two reallocations of
  the list per round, as the measurement build prints them).
K224_DIRTY=N (default 0, off): B also keeps N small files of its own open and written but not synced (a new directory
per round), and one thread on B keeps writing 16 bytes to each in turn, so that the client's whole-set REPORT snapshot,
which the flush thread runs after every 4,096 metadata changes, has dirty files to read beside the truncates.
After a round every descriptor is closed. A round is DIED when B's log has `fatal SIG` or its process has ended; B is then
mounted again. K224_CPUS=0,1 confines mount B's process to those CPUs (more preemption inside the client).
EFS_EVIDENCE_PORTS=lo-hi is required; stores are deleted with EFS_RUN_RM. Linux, FUSE. result.json and logs in <out>.

python3 witness.py patch <copy of a tree>: for a measurement build only, one stderr line each time a mount reallocates a
directory's slab list (the free that K224 is about); rounds then report how often B did, and how often the list moved.
python3 witness.py patch-report <copy of a tree>: for a measurement build only, one stderr line (`k224-wholeset inos=
chunks=`) each time a mount takes a whole-set REPORT snapshot; rounds then report how many, and the largest.
python3 witness.py patch-chunkgrow <copy of a tree>: for a measurement build only, one stderr line each time the store
path takes idx_mu for the chunk-growth check (a chunk not yet in the table); rounds then report how often B did.
"""
import errno, json, os, queue, re, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'two-restart'))
import window as w  # noqa: E402  cluster() and finish()

OLD, NEW = int(os.environ.get('K224_OLD', '200')), int(os.environ.get('K224_NEW', '800'))
TRUNC, LOOK, CREATE = (int(os.environ.get(n, d)) for n, d in
                       (('K224_TRUNC', '16'), ('K224_LOOK', '8'), ('K224_CREATE', '8')))
DIRTY = int(os.environ.get('K224_DIRTY', '0'))
FATAL = re.compile(r'fatal SIG|AddressSanitizer|table used without its lock')


def errname(e):
    return errno.errorcode.get(e.errno, str(e.errno))


def parallel(n, target):
    threads = [threading.Thread(target=target, args=(i,), daemon=True) for i in range(n)]
    for t in threads:
        t.start()
    return threads


def join(threads, seconds):
    end = time.monotonic() + seconds
    for t in threads:
        t.join(max(0.0, end - time.monotonic()))
    return sum(t.is_alive() for t in threads)


def patch(tree):
    p = tree / 'src/meta/metadata.c'
    s, old = p.read_text(), '        ex->ino_slabs = n;\n'
    assert s.count(old) == 1
    p.write_text(s.replace(old, '        if (ex->ino_slab_n)\n            fprintf(stderr, "k224-grow tab=%p slabs=%u->%u moved=%d\\n", (void *)ex,\n'
                                '                    ex->ino_slab_n, want, n != ex->ino_slabs);\n' + old))


def patch_report(tree):
    p = tree / 'src/client/write.c'
    s, old = p.read_text(), '    dirty_snap_save_locked(&ds, only_ino);\n'
    assert s.count(old) == 1
    p.write_text(s.replace(old, old + '    if (!only_ino)\n        fprintf(stderr, "k224-wholeset inos=%llu chunks=%llu\\n", (unsigned long long)ds.ino_count,\n'
                                '                (unsigned long long)ds.chunk_count);\n'))


def patch_chunkgrow(tree):
    p = tree / 'src/client/write.c'
    s, old = p.read_text(), '        grow = efs_export_needs_chunk_grow(&g_client.export);\n        pthread_mutex_unlock(&g_client.idx_mu);\n'
    assert s.count(old) == 1
    p.write_text(s.replace(old, old + '        fprintf(stderr, "k224-chunkgrow\\n");\n'))


def mount_b(k, c, n):
    cpus, mine = os.environ.get('K224_CPUS'), os.sched_getaffinity(0)
    if cpus:
        os.sched_setaffinity(0, {int(x) for x in cpus.split(',')})  # inherited by the mount process
    try:
        b = k.Mount(c, 2, 'mntb%d' % n)
    finally:
        os.sched_setaffinity(0, mine)
    b.closing = True  # its death is what is looked for: the helper's watchdog must not end the run
    return b


def one_round(a, b, n, res):
    name = 'r%04d' % n
    (a.path / name).mkdir()
    old = ['g%03d' % i for i in range(OLD)]

    def make(i):
        for x in old[i::CREATE]:
            (a.path / name / x).write_bytes(b'x' * 1024)
    assert not join(parallel(CREATE, make), 120), 'creating the old files hangs'
    held, lock, stop = [], threading.Lock(), threading.Event()
    counts = {'truncate': 0, 'opened': 0, 'errors': {}}

    def count(call, e=None):
        with lock:
            if e is None:
                counts[call] += 1
            else:
                key = '%s %s' % (call, errname(e))
                counts['errors'][key] = counts['errors'].get(key, 0) + 1

    def keep(path):
        fd = os.open(path, os.O_RDONLY)
        with lock:
            held.append(fd)

    def hold_old(i):
        for x in old[i::LOOK]:
            try:
                keep(b.path / name / x)
            except OSError as e:
                count('opened', e)
    join(parallel(LOOK, hold_old), 120)

    def truncate(i):
        mine, j = old[i::TRUNC], 0
        while not stop.is_set():
            path, j = b.path / name / mine[j % len(mine)], j + 1
            try:
                if j & 1:
                    os.truncate(path, (j % 7) * 512)
                else:
                    os.close(os.open(path, os.O_WRONLY | os.O_TRUNC))
                count('truncate')
            except OSError as e:
                count('truncate', e)
                if e.errno == errno.ENOTCONN:
                    return

    made = queue.Queue()

    def create(i):
        for j in range(i, NEW, CREATE):
            if stop.is_set():
                break
            x = 'f%04d' % j
            os.close(os.open(a.path / name / x, os.O_WRONLY | os.O_CREAT, 0o644))
            made.put(x)

    def look(i):
        while not stop.is_set():
            try:
                x = made.get(timeout=0.05)
            except queue.Empty:
                if not any(t.is_alive() for t in creators):
                    return
                continue
            try:
                keep(b.path / name / x)
                count('opened')
            except OSError as e:
                count('opened', e)
                if e.errno == errno.ENOTCONN:
                    return

    dfds = []
    if DIRTY:
        (b.path / name / 'dirty').mkdir()
        for i in range(DIRTY):
            fd = os.open(b.path / name / 'dirty' / ('d%04d' % i), os.O_RDWR | os.O_CREAT, 0o644)
            os.pwrite(fd, b'd' * 16, 0)
            dfds.append(fd)
        counts['dirty_files'] = len(dfds)

    def dirtier(i):
        j = 0
        while not stop.is_set():
            try:
                os.pwrite(dfds[j % len(dfds)], b'x' * 16, (j // len(dfds) % 8) * 16)
                count('dirtied')
            except OSError as e:
                count('dirtied', e)
                if e.errno == errno.ENOTCONN:
                    return
            j += 1

    counts['dirtied'] = 0
    truncators = parallel(TRUNC, truncate)
    dirtiers = parallel(1 if DIRTY else 0, dirtier)
    creators = parallel(CREATE, create)
    lookers = parallel(LOOK, look)
    end = time.monotonic() + 180
    while any(t.is_alive() for t in lookers) and time.monotonic() < end and b.p.poll() is None:
        time.sleep(0.02)
    stop.set()
    stuck = join(truncators + creators + lookers + dirtiers, 120)
    for fd in held + dfds:
        try:
            os.close(fd)
        except OSError as e:
            count('opened', e)
    res.update(counts, stuck=stuck, alive=b.p.poll() is None)


def main():
    if sys.argv[1] == 'patch':
        return patch(Path(sys.argv[2]).resolve())
    if sys.argv[1] == 'patch-report':
        return patch_report(Path(sys.argv[2]).resolve())
    if sys.argv[1] == 'patch-chunkgrow':
        return patch_chunkgrow(Path(sys.argv[2]).resolve())
    tree, out, rounds = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), int(sys.argv[3])
    assert 'EFS_EVIDENCE_PORTS' in os.environ
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    k.EFSD, k.FUSE = tree / 'efsd', tree / 'efs-fuse'
    assert k.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    result = {'old': OLD, 'new': NEW, 'threads': [TRUNC, LOOK, CREATE], 'dirty': DIRTY, 'cpus': os.environ.get('K224_CPUS'), 'rounds': []}
    work, c = w.cluster(k, tree, env, '16G')
    began = time.monotonic()
    try:
        a = k.Mount(c, 1, 'mnta')
        mounts = 1
        b = mount_b(k, c, mounts)
        for n in range(1, rounds + 1):
            res = {'n': n}
            result['rounds'].append(res)
            t = time.monotonic()
            seen = len(b.logp.read_text(errors='replace'))
            one_round(a, b, n, res)
            res['seconds'] = round(time.monotonic() - t, 2)
            time.sleep(0.05 if res['alive'] else 1.0)  # a dying process writes its last line
            text = b.logp.read_text(errors='replace')
            fatal = FATAL.findall(text)
            grows = re.findall(r'k224-grow .*moved=(\d)', text[seen:])
            if grows:
                res.update(grows=len(grows), moved=grows.count('1'))
            wholes = re.findall(r'k224-wholeset inos=(\d+) chunks=(\d+)', text[seen:])
            if wholes:
                res.update(wholeset=len(wholes), wholeset_max_inos=max(int(x) for x, _ in wholes),
                           wholeset_max_chunks=max(int(y) for _, y in wholes))
            holds = text[seen:].count('k224-chunkgrow')
            if holds:
                res['chunkgrow_holds'] = holds
            res['died'] = bool(fatal) or b.p.poll() is not None
            if res['died']:
                res.update(exit=b.p.poll(), log=b.logp.name,
                           fatal=[x for x in b.logp.read_text(errors='replace').splitlines() if FATAL.search(x)][:5])
            (out / 'result.json').write_text(json.dumps(result, indent=1))
            print('round %d %s %.1f s truncates %d new files opened %d errors %s stuck %d grows %s moved %s dirtied %s wholeset %s (max %s inos, %s chunks) chunkgrow %s' %
                  (n, 'DIED' if res['died'] else 'ok', res['seconds'], res['truncate'], res['opened'], res['errors'],
                   res['stuck'], res.get('grows'), res.get('moved'), res.get('dirtied'), res.get('wholeset'),
                   res.get('wholeset_max_inos'), res.get('wholeset_max_chunks'),
                   res.get('chunkgrow_holds')), flush=True)
            if res['stuck']:
                break  # calls still hang: the state is unknown; keep the logs
            if res['died']:
                b.close()
                mounts += 1
                b = mount_b(k, c, mounts)
    finally:
        w.finish(c, work, out)
    done = result['rounds']
    print('DONE %d of %d rounds, %d died, %d truncates, %d new files opened by B, %.0f s' %
          (sum('died' in x for x in done), rounds, sum(x.get('died', False) for x in done),
           sum(x.get('truncate', 0) for x in done), sum(x.get('opened', 0) for x in done), time.monotonic() - began),
          flush=True)


if __name__ == '__main__':
    main()
