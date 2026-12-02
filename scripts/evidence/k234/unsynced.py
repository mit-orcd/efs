#!/usr/bin/env python3
"""K234, an independent witness: an orderly unmount returns, are the files written without fsync() stored?

  unsynced.py run <built tree> <out dir> <files> <nosync|sync> [wait|early]

One cluster of three members on one host (TCP). One mount (on member 1) gets <files> new files of 1 to 8 chunks
(file i has 1 + i % 8 chunks, the last one cut at an odd length), each written with write() calls of 128 KiB by 8
threads and closed; `nosync` calls no fsync(), `sync` calls fsync() on every file before close(). Then at once
`fusermount3 -u` (the orderly unmount): its exit status and time are recorded, then the client's exit status and the
time until the efs-fuse process has gone (`wait`, default), and the `UNMOUNT DATA LOSS` / unmount lines of its log.
`wait`: a new mount on member 2 reads every file after the client has gone. `early`: the new mount is made as soon as
fusermount3 returns (the old client may still be draining) and every file is read then, and read again after the old
client has gone. Every file is compared byte for byte; counted: missing (ENOENT), short (size below expected), wrong
(the right size, other bytes), longer, and other errors. Ports from EFS_EVIDENCE_PORTS; stores deleted with EFS_RUN_RM.
K234_CHUNKS=3 gives every file exactly three chunks and K234_ONE_WRITE=1 one write() per file. K234_MEMBER_CPUS=0 starts every member under `taskset -c 0` (a throttle: the three members share that CPU, the mount and the writers do not). Linux, FUSE, Python 3.9.
"""
import hashlib, json, os, re, subprocess, sys, threading, time
from pathlib import Path

CHUNK = 128 * 1024
THREADS = 8


FIXED = int(os.environ.get('K234_CHUNKS', '0'))  # 3: every file is exactly 3 chunks of 128 KiB (the K190 shape)
ONE = os.environ.get('K234_ONE_WRITE') == '1'     # one write() per file instead of one per chunk


def chunks(i):
    return FIXED or 1 + i % 8


def size_of(i):
    return FIXED * CHUNK if FIXED else (chunks(i) - 1) * CHUNK + 1 + (i * 7919) % CHUNK


def data_of(i):
    seed = hashlib.shake_256(b'k234-%d' % i).digest(32)
    block = hashlib.shake_256(seed).digest(CHUNK)
    return (block * chunks(i))[:size_of(i)]


def write_all(path, n, sync):
    errs, mu = {}, threading.Lock()

    def one(t):
        for i in range(t, n, THREADS):
            try:
                fd = os.open(str(path / ('f%05d' % i)), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                d = data_of(i)
                step = len(d) if ONE else CHUNK
                for off in range(0, len(d), step):
                    assert os.write(fd, d[off:off + step]) == len(d[off:off + step])
                if sync:
                    os.fsync(fd)
                os.close(fd)
            except OSError as e:
                with mu:
                    errs[e.errno] = errs.get(e.errno, 0) + 1
    ts = [threading.Thread(target=one, args=(t,)) for t in range(THREADS)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return errs


def verify(path, n):
    res = {'missing': 0, 'short': 0, 'wrong': 0, 'longer': 0, 'error': 0, 'bad': []}
    for i in range(n):
        p = path / ('f%05d' % i)
        try:
            with open(p, 'rb') as f:
                got = f.read()
        except FileNotFoundError:
            kind = 'missing'
        except OSError as e:
            kind = 'error'
            res.setdefault('errnos', {})[e.errno] = res.setdefault('errnos', {}).get(e.errno, 0) + 1
        else:
            want = data_of(i)
            if got == want:
                continue
            kind = 'short' if len(got) < len(want) else 'longer' if len(got) > len(want) else 'wrong'
        res[kind] += 1
        if len(res['bad']) < 30:
            res['bad'].append([i, kind])
    return res


def main():
    assert sys.argv[1] == 'run' and 'EFS_EVIDENCE_PORTS' in os.environ
    where, out = Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve()
    n, sync = int(sys.argv[4]), sys.argv[5] == 'sync'
    early = len(sys.argv) > 6 and sys.argv[6] == 'early'
    for sub in ('tests', 'scripts/evidence/two-restart'):
        sys.path.insert(0, str(where / sub))
    import k33_daemons as K
    import window as w
    assert K.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    K.EFSD, K.FUSE = where / 'efsd', where / 'efs-fuse'
    cpus = os.environ.get('K234_MEMBER_CPUS')
    if cpus:  # throttle: the three members share these CPUs; the mount and the writers do not
        wrapper = out / 'efsd-throttled'
        wrapper.write_text('#!/bin/sh\nexec taskset -c %s %s "$@"\n' % (cpus, where / 'efsd'))
        wrapper.chmod(0o755)
        K.EFSD = wrapper
    work, c = w.cluster(K, where, env, '8G')
    r = {'chunks': FIXED, 'one_write': ONE, 'files': n, 'sync': sync, 'mode': 'early' if early else 'wait', 'member_cpus': cpus}
    try:
        m = K.Mount(c, 1, 'mnta')
        t0 = time.time()
        r['write_errnos'] = write_all(m.path, n, sync)
        r['write_s'] = round(time.time() - t0, 2)
        r['bytes'] = sum(size_of(i) for i in range(n))
        m.closing = True
        t1 = time.time()
        u = subprocess.run([K.tool('fusermount3'), '-u', str(m.path)], capture_output=True, text=True, timeout=600)
        r['umount_rc'], r['umount_s'], r['umount_err'] = u.returncode, round(time.time() - t1, 2), u.stderr.strip()
        r['still_mounted_after_umount'] = m.mounted()
        r['client_running_at_umount_return'] = m.p.poll() is None
        mb = None
        if early:
            mb = K.Mount(c, 2, 'mntb')
            r['early_read'] = verify(mb.path, n)
            r['early_read_s'] = round(time.time() - t1, 2)
        try:
            m.p.wait(timeout=300)
            r['client_exit'] = m.p.returncode
        except subprocess.TimeoutExpired:
            r['client_exit'] = 'still running after 300 s'
            m.p.kill(); m.p.wait()
        r['client_gone_s'] = round(time.time() - t1, 2)
        r['log_loss_lines'] = len(re.findall('UNMOUNT DATA LOSS', m.text()))
        r['log_unmount_lines'] = [l for l in m.text().splitlines() if 'unmount' in l.lower()][:10]
        c.mounts.remove(m); m.log.close()
        if mb is None:
            mb = K.Mount(c, 2, 'mntb')
        r['read'] = verify(mb.path, n)
        r['short_or_missing'] = r['read']['missing'] + r['read']['short']
    finally:
        for x in list(c.mounts):
            x.close()
        w.finish(c, work, out)
        (out / 'result.json').write_text(json.dumps(r, indent=1))
        print(json.dumps({k: v for k, v in r.items() if k not in ('read', 'early_read', 'log_unmount_lines')}))
        for k in ('early_read', 'read'):
            if k in r:
                print(k, json.dumps({x: v for x, v in r[k].items() if x != 'bad'}))


if __name__ == '__main__':
    main()
