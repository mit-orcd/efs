#!/usr/bin/env python3
"""K252 and D93 mounted: what a pwrite() answers when its upload fails, and what the file then holds.

One 4 KiB pwrite() at offset 512 of a stored chunk, with two faults: the mount refuses the direct copy once
(EFS_FAULT_U1_PATCH_REFUSE, so the piece goes to the write-back job), and the job's upload fails
(`refuse`: every member answers the fragment PUT with EIO; `full`: the cluster is at its quota).
The file is made by the writing mount, which holds its cache rights (`cached`), or by the other mount (`shared`:
usually no cache rights at the pwrite(), not guaranteed; shared_take_back=1 shows the call was shared).
Each is flushed by fsync() or by close(). `armed` also runs fsync() while the upload is still refused: if the
pwrite() returned a count, that fsync() must fail. EFS_TRANSPORT defaults to tcp.

Check, whichever way a fix goes: after -1 no later view holds the new bytes; after a count the new bytes are
stored once the flush returned 0.

D93, O_SYNC (`osync-job`, refused direct copy as above) and O_DSYNC (`odsync-direct`, a mount without the hook,
so the write_buf callback and the direct copy): the pwrite() must return -1 EIO, never the count; fsync() with the
upload still refused is -1; with it allowed fsync() is 0 and the other mount reads the new bytes.

Limits: the refusal hook selects the ordinary write callback (main.c), not write_buf, so only the first-piece
-1 form is mounted, not the short count.
Needs `make EFS_FAULTS=1` binaries, tests/faults/fullwait-client and FUSE. NOTRUN without FUSE; exit 77 NOTRUN on
a plain build.
"""
import errno, os, re, sys, tempfile, time
from pathlib import Path
import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok, mgmt, payload

if not fuse_ok():
    print('K252 mounted: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
if b'EFS_FAULT_U1_PATCH_REFUSE' not in k33_daemons.FUSE.read_bytes():
    print('K252 mounted: NOTRUN (plain build: efs-fuse has no EFS_FAULT_U1_PATCH_REFUSE hook; needs make EFS_FAULTS=1); '
          'not a pass')
    raise SystemExit(77)
CS = 128 * 1024
AT, N = 512, 4096
OLD, NEW = b'o' * N, b'P' * N
QUOTA = 24 << 20


def call(fn, *args):
    try:
        got = fn(*args)
    except OSError as e:
        return None, errno.errorcode.get(e.errno, str(e.errno))
    return got, 'OK'


def view(path):
    got, e = call(lambda: Path(path).read_bytes()[AT:AT + N])
    return e if got is None else what(got)


def what(b):
    return 'OLD' if b == OLD else 'NEW' if b == NEW else f'OTHER({len(b)})'


def used(env, c, node):
    rc, text = mgmt(env, 'gc-status', c.ep(node))
    m = re.search(r'\bdata_usage_bytes=(\d+)', text)
    assert rc == 0 and m, text
    return int(m[1])


def run(work, upload, quota):
    base = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    dest, refuse = work / f'{upload}-dest', work / f'{upload}-patch'
    base.setdefault('EFS_TRANSPORT', 'tcp')
    env = dict(base, EFS_FAULT_DEST_FILE=str(dest), EFS_FAULT_PACK_MIN_AGE_MS='600000')
    c = Cluster(work, upload, [1, 2, 3], env)
    bad, fds = [], {}   # fds: what the test holds open on the mounts
    try:
        c.start(1, quota=quota); c.start(2, join=1, quota=quota); c.start(3, join=1, quota=quota)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        prod = k33_daemons.FUSE
        if upload == 'full':    # as K176: the full verdict is final after 1 s, not 30
            k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
        a = Mount(c, 1, 'a', env=dict(env, EFS_FAULT_U1_PATCH_REFUSE=str(refuse), EFS_FAULT_FULL_WAIT_MS='1000'))
        k33_daemons.FUSE = prod
        b = Mount(c, 2, 'b')
        direct = Mount(c, 3, 'direct') if upload == 'refuse' else None
        # armed: fsync() with the upload still refused (or the store still full), then again without
        cases = [('cached', 'armed')]
        if upload == 'refuse':
            cases += [(mode, flush) for mode in ('cached', 'shared') for flush in ('fsync', 'close')]
            cases += [('osync-job', 'armed'), ('odsync-direct', 'armed')]
        sync_flag = {'osync-job': os.O_SYNC, 'odsync-direct': os.O_DSYNC}
        mount_of = lambda mode: direct if mode == 'odsync-direct' else a
        for mode, flush in cases:
            name = f'{mode}-{flush}'
            if mode == 'shared':    # stored by the other mount: this mount's first calls get no cache rights
                with open(b.path / name, 'xb') as f:
                    f.write(b'o' * CS)
                    f.flush()
                    os.fsync(f.fileno())
                fds[name] = os.open(a.path / name, os.O_RDWR)
            else:
                fds[name] = fd = os.open(mount_of(mode).path / name,
                                         os.O_RDWR | os.O_CREAT | os.O_EXCL | sync_flag.get(mode, 0), 0o644)
                for _ in range(3):
                    assert os.pwrite(fd, b'o' * CS, 0) == CS
                os.fsync(fd)
        if upload == 'full':    # a file to free later, then each quota cut to what its member uses now
            with open(b.path / 'fill', 'xb') as f:
                f.write(payload('fill', 8 << 20))
                f.flush()
                os.fsync(f.fileno())
            seen, still = None, 0
            while still < 20:   # superseded copies are freed seconds later: cut only once the ledgers rest
                now = [used(env, c, i) for i in (1, 2, 3)]
                still = still + 1 if now == seen else 0
                seen = now
                time.sleep(0.25)
            for i in (1, 2, 3):
                rc, text = mgmt(env, 'shrink-quota', c.ep(i), f'{(QUOTA - used(env, c, i)) // 1024}K')
                assert rc == 0, text
            quotas = [used(env, c, i) for i in (1, 2, 3)]
            print(f'full: quotas cut to the ledgers {quotas}', flush=True)
        for mode, flush in cases:
            name, fd = f'{mode}-{flush}', fds[f'{mode}-{flush}']
            m, hooked = mount_of(mode), mode != 'odsync-direct'
            mark = len(m.text())
            if upload == 'refuse':
                dest.write_text('refuse put\n')
            if hooked:
                refuse.write_text('0\n')
            t = time.monotonic()
            n, e = call(os.pwrite, fd, NEW, AT)
            took = time.monotonic() - t
            same, se = call(os.pread, fd, N, AT)
            same = se if same is None else what(same)
            armed = call(os.fsync, fd)[1] if flush == 'armed' else None
            if upload == 'refuse':
                dest.unlink()
            else:   # room again: remove the file and wait until the members freed it
                os.unlink(b.path / 'fill')
                end = time.monotonic() + 120
                while max(used(env, c, i) for i in (1, 2, 3)) > max(quotas) - (3 << 20):
                    assert time.monotonic() < end, 'the members did not free the file'
                    time.sleep(0.2)
            if flush != 'close':
                flushed = call(os.fsync, fd)[1]
                closed = call(os.close, fd)[1]
            else:
                flushed = closed = call(os.close, fd)[1]
            del fds[name]
            reopen = view(m.path / name)
            peer = view(b.path / name)
            lines = m.text()[mark:]
            assert lines.count('u1-patch-refused') == int(hooked), lines[-3000:]
            took_back = 'shared-take-back' in lines
            if mode in sync_flag:
                wrong = (n is not None or e != 'EIO' or armed == 'OK' or flushed != 'OK' or
                         (reopen, peer) != ('NEW', 'NEW'))
            elif n is None:
                wrong = 'NEW' in (same, reopen, peer)
            else:
                # armed: the failed upload must reach the caller, not a 0 from fsync()
                wrong = n != N or (flushed == 'OK' and (reopen, peer) != ('NEW', 'NEW')) or armed == 'OK'
            print(f'{upload} {name}: pwrite={e if n is None else n} ({took:.1f} s) pread={same} '
                  f'fsync={flushed if flush != "close" else "-"} fsync_armed={armed or "-"} close={closed} reopen={reopen} peer={peer} '
                  f'shared_take_back={int(took_back)} -> {"FAIL" if wrong else "ok"}', flush=True)
            if wrong:
                bad.append(f'{upload} {name}')
            if upload == 'full':
                break       # one case per fill: the file that made room is gone
        return bad
    finally:
        for fd in fds.values():   # a failed assert leaves them open, and stop_all() unmounts
            call(os.close, fd)
        c.stop_all()
        for p in sorted(c.dir.glob('*.log')):
            print(f'log: {p}')


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k252-', dir=os.environ.get('TMPDIR')))
    which = sys.argv[1:] or ['refuse', 'full']
    bad = []
    for upload in which:
        bad += run(work, upload, '1G' if upload == 'refuse' else str(QUOTA >> 20) + 'M')
    print(f'work tree: {work}')
    if bad:
        print(f'K252 mounted: FAIL: {bad}')
        return 1
    print('K252 mounted: PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
