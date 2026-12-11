#!/usr/bin/env python3
"""Metadata round counter: driver. usage: run.py TREE OUT PLACEMENT SERIES...
TREE is a tree built after probe.py. OUT is a new directory for logs (not a store). PLACEMENT is `split` (member 1
leads metadata group 0, member 2 leads group 2), `dual` (member 2 leads both) or `neither` (members 1 and 4 lead, so
the member that runs a cross-group rename leads no group). SERIES: `direct` (efs-bench rename
driver, one process: same, xgroup, sgroup), `mount` (one efs-fuse, POSIX calls), `conc` (1 then 8 efs-bench processes,
xgroup then same, no gap). Four members on loopback TCP, 2+1, stores under $EFS_STORE_ROOT (a /data1/efs/runs/<run>
directory that exists). One cluster per invocation, stopped at the end. MR_OPS limits the mounted operations.
CONC_LOG=0 runs with the probes silent. MR_OPS=ac_chmod,ac_utime,ac_rename,ac_unlink (space separated; K301, not in
the default list): a new file gets 4 KiB, fsync() and close(), and the call follows at once, beside its FUSE RELEASE."""
import ctypes, json, os, shutil, subprocess, sys, time
from pathlib import Path

N, WARM, GAP = 200, 20, 0.02
tree, out, placement, series = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3], sys.argv[4:]
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, place_leaders  # noqa: E402

k33_daemons.EFSD, k33_daemons.FUSE, k33_daemons.MGMT = tree / 'efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
logs = out / 'mr'
logs.mkdir(parents=True)
# CONC_LOG=0: no process writes probe lines (rates only, to see what the logging costs)
env = dict(os.environ, EFS_TRANSPORT='tcp', EFS_MR_DIR='' if os.environ.get('CONC_LOG') == '0' else str(logs))
results = open(out / 'results.log', 'a')


def say(s):
    s = '%s | load %.1f %.1f %.1f' % (s, *os.getloadavg())
    print(s, flush=True)
    print(s, file=results, flush=True)


def mark(s):
    with open(logs / 'driver.0.log', 'a') as f:
        f.write('%d 0 %s\n' % (time.monotonic_ns(), s))


def group(ino):  # efs_raft_shard_group(efs_kv_inode_shard(ino)): odd shard -> group 0
    return 0 if ino & 1 else 2


libc = ctypes.CDLL(None, use_errno=True)


class Timespec(ctypes.Structure):
    _fields_ = [('sec', ctypes.c_long), ('nsec', ctypes.c_long)]


def set_mtime(path, sec):
    """utimensat() of the mtime only; atime is UTIME_OMIT."""
    ts = (Timespec * 2)(Timespec(0, (1 << 30) - 2), Timespec(sec, 123456789))
    if libc.utimensat(-100, os.fsencode(path), ts, 0):
        raise OSError(ctypes.get_errno(), 'utimensat', path)


def make(path):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    ino = os.fstat(fd).st_ino
    os.close(fd)
    return ino


def mounted(c):
    made = finish(bench(c, 'dirs', 1, {'EFS_MR_N': '0'}), 'mkdirs')
    m = Mount(c, 1, 'm', env=env, extra_args=('-d',))
    dirs = {}
    for l in made:  # a: group 0; x: group 2; s: a second one in group 0
        _, name, ino = l.split()
        key = 'x' if group(int(ino)) == 2 else 's' if 'a' in dirs else 'a'
        dirs.setdefault(key, (m.path / name, int(ino)))
    (a, ai), (x, xi), (s, si) = dirs['a'], dirs['x'], dirs['s']
    say('mount dirs a=%d x=%d s=%d (stat: %d %d %d)' % (ai, xi, si, *(os.stat(d).st_ino for d in (a, x, s))))
    total = N + WARM
    every = 'rename_same rename_xgroup rename_sgroup chmod utime_clean utime_dirty utime_newdirty create_excl unlink mkdir'
    for op in os.environ.get('MR_OPS', every).split():
        dst = {'rename_same': a, 'rename_xgroup': x, 'rename_sgroup': s}.get(op, a)
        inos = {}
        if op not in ('create_excl', 'mkdir', 'utime_newdirty') and not op.startswith('ac_'):
            for i in range(total):
                inos[i] = make(a / ('%s.%d' % (op, i)))
        time.sleep(3)
        errors, took = 0, []
        for i in range(total):
            p = str(a / ('%s.%d' % (op, i)))
            q = str(dst / ('%s.%d.to' % (op, i)))
            fd = None
            if op in ('utime_dirty', 'utime_newdirty'):  # 4 KiB written, descriptor still open at the utimensat()
                fd = os.open(p, os.O_WRONLY | (os.O_CREAT | os.O_EXCL if op == 'utime_newdirty' else 0), 0o644)
                os.write(fd, b'd' * 4096)
            if op.startswith('ac_'):
                w = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                os.write(w, b'd' * 4096)
                os.fsync(w)
                os.close(w)
            mark('op begin %s i=%d warm=%d sg=0 dg=%d cg=%d' % (op, i, i < WARM, 2 if dst is x else 0,
                 group(inos[i]) if i in inos else -1))
            t = time.monotonic_ns()
            new = None
            try:
                call = op.removeprefix('ac_')
                if call.startswith('rename'):
                    os.rename(p, q)
                elif call == 'chmod':
                    os.chmod(p, 0o600)
                elif call.startswith('utime'):
                    set_mtime(p, 1500000000 + i)
                elif call == 'create_excl':
                    new = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                elif call == 'unlink':
                    os.unlink(p)
                else:
                    os.mkdir(p)
            except OSError as e:
                errors += 1
                say('%s %d: %s' % (op, i, e))
            took.append(time.monotonic_ns() - t)
            mark('op end %s i=%d rc=0' % (op, i))
            time.sleep(GAP)
            for f in (fd, new):
                if f is not None:
                    os.close(f)
            if fd is not None or new is not None:
                time.sleep(GAP)  # the close is outside both windows
        took = sorted(took[WARM:])
        say('mount %s n=%d errors=%d p50_ms=%.3f p95_ms=%.3f' % (op, N, errors, took[N // 2] / 1e6, took[N * 95 // 100] / 1e6))
    m.close()


def bench(c, op, ident, extra):
    e = dict(env, EFS_MR_OP=op, **extra)
    return subprocess.Popen([str(tree / 'efs-bench'), c.ep(1), '--meta', '--phases', 'rename', '--id', str(ident)],
                            env=e, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def finish(p, label):
    o, err = p.communicate(timeout=600)
    lines = [l for l in o.splitlines() if l.startswith('MR_')]
    say('%s rc=%d %s' % (label, p.returncode, ' ; '.join(lines)))
    if p.returncode:
        say('%s stderr: %s' % (label, err[-600:].replace('\n', ' | ')))
    return lines


def direct(c):
    for k, op in enumerate(('same', 'xgroup', 'sgroup')):
        mark('series direct_%s' % op)
        finish(bench(c, op, 100 + k, {'EFS_MR_N': str(N), 'EFS_MR_GAP_US': str(int(GAP * 1e6))}), 'direct ' + op)


def conc(c):
    k = 0
    for op in ('xgroup', 'same'):
        for workers in (1, 8):
            k += 1
            start = time.monotonic_ns() + 45 * 10**9
            extra = {'EFS_MR_N': '400', 'EFS_MR_START_NS': str(start)}
            label = 'conc %s workers=%d' % (op, workers)
            ps = [bench(c, op, 1000 * k + w, extra) for w in range(workers)]
            done = [finish(p, label) for p in ps]
            ends, starts = [], []
            for lines in done:
                for l in lines:
                    if l.startswith('MR_DONE'):
                        f = dict(x.split('=') for x in l.split()[1:])
                        starts.append(int(f['start_ns']))
                        ends.append(int(f['end_ns']))
            if len(ends) == workers:
                rate = 400 * workers / ((max(ends) - min(starts)) / 1e9)
                say('%s total_per_s=%.1f' % (label, rate))
                mark('conc %s workers=%d start=%d end=%d late=%d' % (op, workers, min(starts), max(ends),
                                                                   min(starts) > start + 10**9))


c = Cluster(out, 'c', [1, 2, 3, 4], env)
try:
    c.start(1, quota='4G')
    for i in (2, 3, 4):
        c.start(i, join=1, quota='4G')
    for i in (1, 2, 3, 4):
        c.wait_log(i, r'raft-host: formed: 4 members', timeout=180)
    place_leaders(c, 2 if placement == 'dual' else 1, groups=(0,))
    place_leaders(c, 4 if placement == 'neither' else 2, groups=(2,))
    led = c.leader_placement(1)
    meta = {'ports': c.ports, 'pids': {i: p.pid for i, p in c.procs.items()},
            'ids': {i: c.node_id(i) for i in c.ports}, 'leaders': led, 'placement': placement}
    (out / 'meta.json').write_text(json.dumps(meta))
    say('cluster %s' % json.dumps(meta))
    time.sleep(5)
    for s in series:
        {'direct': direct, 'mount': mounted, 'conc': conc}[s](c)
        say('leaders after %s: %s' % (s, c.leader_placement(1)))
finally:
    c.stop_all()
