#!/usr/bin/env python3
"""K231, an independent witness: rename() or unlink() over a file that another thread has open and keeps writing.

  rename_open.py run <built tree> <out> <variant> <layout> <rounds>

variant: rename  thread B renames a new temporary file over the name, in a loop
         unlink  thread B unlinks the name and creates it again with a new file, in a loop
         link    the victim also has a second name; A opens and writes through that name; B renames over the first
layout:  one     both threads use one mount
         two     A writes through mount a, B works on the same directory through mount b
Each round, in a new directory: the victim is a file of 4 KiB; thread A opens it (the second name for `link`) and
writes 64 blocks of 1 KiB at offsets 0 to 63 KiB (the first four inside the old size, the rest past its end), then goes
on rewriting the same blocks until B has finished; thread B starts after A's 8th write and does 100 iterations. Then
A calls fsync(fd), fstat(fd), reads every block back through the descriptor and calls close(); the checks follow.
POSIX expects: every write() returns 1024, fsync 0, st_size 65536, every block reads back as written, close 0, B's calls
return 0, and the name holds B's last file. Anything else is recorded with the call and the errno.
EFS_EVIDENCE_PORTS=lo-hi limits the ports (shared hosts); stores are deleted with EFS_RUN_RM. Linux x86_64, FUSE. Python 3.9.
"""
import collections, errno, json, os, re, sys, threading, time
from pathlib import Path

BLOCK, BLOCKS, OLD, ITER, FIRST = 1024, 64, 4096, 100, 8


def block(j):
    return ('%04d' % j).encode() * (BLOCK // 4)


def en(e):
    return errno.errorcode.get(e.errno, str(e.errno))


def one_round(a_dir, b_dir, variant, n):
    res = {'n': n, 'fail': collections.Counter()}
    F, L = 'victim', 'victim.link'
    (a_dir / F).write_bytes(b'o' * OLD)
    if variant == 'link':
        os.link(a_dir / F, a_dir / L)
    a_path = a_dir / (L if variant == 'link' else F)
    fd = os.open(a_path, os.O_RDWR)
    started, stop, state = threading.Event(), threading.Event(), {'writes': 0, 'last': None}
    last_marker = {}

    def A():
        j = 0
        while True:
            try:
                got = os.pwrite(fd, block(j % BLOCKS), (j % BLOCKS) * BLOCK)
                state['writes'] += 1
                if got != BLOCK:
                    res['fail']['A.write short %d' % got] += 1
            except OSError as e:
                res['fail']['A.write ' + en(e)] += 1
            j += 1
            if j == FIRST:
                started.set()
            if j >= BLOCKS and (stop.is_set() or j >= 50 * BLOCKS):
                return

    def B():
        started.wait(60)
        for i in range(ITER):
            marker = ('b%03d' % i).encode() * 64
            tmp, name = b_dir / ('tmp%03d' % i), b_dir / F
            step = 'B.open'
            try:
                if variant == 'unlink':
                    step = 'B.unlink'
                    os.unlink(name)
                    step = 'B.open'
                    g = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                else:
                    g = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
                step = 'B.write'
                os.write(g, marker)
                step = 'B.close'
                os.close(g)
                if variant != 'unlink':
                    step = 'B.rename'
                    os.rename(tmp, name)
                last_marker['m'] = marker
            except OSError as e:
                res['fail'][step + ' ' + en(e)] += 1
        stop.set()

    ta, tb = threading.Thread(target=A), threading.Thread(target=B)
    ta.start(); tb.start()
    tb.join(300); ta.join(300)
    res['hung'] = ta.is_alive() or tb.is_alive()
    res['A_writes'] = state['writes']
    try:
        os.fsync(fd)
    except OSError as e:
        res['fail']['A.fsync ' + en(e)] += 1
    try:
        size = os.fstat(fd).st_size
        if size != BLOCKS * BLOCK:
            res['fail']['A.fstat size %d' % size] += 1
        res['size'] = size
    except OSError as e:
        res['fail']['A.fstat ' + en(e)] += 1
    bad = 0
    for j in range(BLOCKS):
        try:
            if os.pread(fd, BLOCK, j * BLOCK) != block(j):
                bad += 1
        except OSError as e:
            res['fail']['A.read ' + en(e)] += 1
            bad += 1
    res['bad_blocks'] = bad
    if bad:
        res['fail']['A.read-back wrong blocks'] += 1
    try:
        os.close(fd)
    except OSError as e:
        res['fail']['A.close ' + en(e)] += 1
    if 'm' in last_marker:  # the name holds B's last file
        for label, d in (('a', a_dir), ('b', b_dir)):
            try:
                got = (d / F).read_bytes()
            except OSError as e:
                res['fail']['name.read via %s %s' % (label, en(e))] += 1
                continue
            if got != last_marker['m']:
                res['fail']['name holds another file via %s' % label] += 1
    res['fail'] = dict(res['fail'])
    return res


def main():
    assert sys.argv[1] == 'run'  # EFS_EVIDENCE_PORTS=lo-hi keeps the ports in a range (k33_daemons); unset: any free port
    where, out, variant, layout, rounds = Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve(), sys.argv[4], sys.argv[5], int(sys.argv[6])
    assert variant in ('rename', 'unlink', 'link') and layout in ('one', 'two')
    for sub in ('tests', 'scripts/evidence/two-restart'):
        sys.path.insert(0, str(where / sub))
    import k33_daemons as K
    import window as w
    assert K.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    K.EFSD = where / 'efsd'
    K.FUSE = where / 'efs-fuse'
    result = {'variant': variant, 'layout': layout, 'rounds': []}
    work, c = w.cluster(K, where, env, '2G')
    mounts = []
    try:
        mounts = [K.Mount(c, 1, 'mnta'), K.Mount(c, 2, 'mntb')]
        for n in range(rounds):
            name = 'r%03d' % n
            (mounts[0].path / name).mkdir()
            b_dir = mounts[1].path / name if layout == 'two' else mounts[0].path / name
            seen = len(mounts[0].logp.read_text(errors='replace')), len(mounts[1].logp.read_text(errors='replace'))
            res = one_round(mounts[0].path / name, b_dir, variant, n)
            logs = [m.logp.read_text(errors='replace')[s:] for m, s in zip(mounts, seen)]
            res['refused_reports'] = [len(re.findall(r'report-sync-fail|flush-meta: invalid argument', t)) for t in logs]
            res['dead'] = [m.p.poll() is not None for m in mounts]
            result['rounds'].append(res)
            (out / 'result.json').write_text(json.dumps(result, indent=1))
            print('round', n, json.dumps({k: v for k, v in res.items() if k != 'n'}), flush=True)
            if any(res['dead']) or res['hung']:
                break
    finally:
        for m in mounts:
            m.close()
        w.finish(c, work, out)
        (out / 'result.json').write_text(json.dumps(result, indent=1))
        r = result['rounds']
        kinds = collections.Counter(k for x in r for k in x['fail'])
        print('%s %s: %d rounds, %d clean, %d with a failed call' % (variant, layout, len(r),
              sum(not x['fail'] for x in r), sum(bool(x['fail']) for x in r)))
        for k, v in kinds.most_common():
            print('  %-40s %d of %d rounds' % (k, v, len(r)))
        print('  rounds with refused reports in the mount log: %d' % sum(any(x['refused_reports']) for x in r))


if __name__ == '__main__':
    main()
