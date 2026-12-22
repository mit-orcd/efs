#!/usr/bin/env python3
"""R6 K383 cell: a mounted restart with packed segments on 4 or 6 members. A SIGKILL of one member must lead to a store
recovery that ends (verified, not FAILED, not endless), and stripes written meanwhile must be whole (fsync() 0 means
every fragment is stored, so the degraded counts return to zero and the bytes read back exact).

Loopback members (tests/k33_daemons.py, the EFS_FAULTS build), mounts A on node 1 and B on node 2.
  1. baseline: packed small files and a 1 MiB file are written through A and fsync()ed; recovery of every member is idle.
  2. member 3 gets SIGKILL (no clean store close) and is restarted at once; during the restart a 4 MiB file is written
     through A and fsync()ed. fsync()'s return is recorded (0 means all fragments).
  3. recovery of member 3 is verified (`recovery: verified in N ms`) or the run fails naming the last recovery state
     from `efs-mgmt sync-status`; no fixed sleep, the state is polled.
  4. the degraded chunk and segment counts (`efs-mgmt status`) return to 0 within the stated limit; the three files read
     back exact through A and B.
  5. the gate trigger, named as ruled: a member loses fragment files while it is down (as after a power loss, not a
     SIGKILL: a SIGKILL leaves them in the page cache and recovery forwards nothing, measured "refs checked=30
     missing=0"), and a forwarded recovery reply is dropped. Node 4 gets SIGKILL, its store fragment files are removed
     (test-only fault injection), two odd-inode files are written while it is down (group 0, whose checks node 4
     forwards), and it restarts with EFS_FAULT_FWD_DROP_FILE set (the K383 step-5 hook, claude/k383-hook). The hook
     drops one forwarded degraded check or recovery mark of that recovery after its reply was installed, more than
     400 ms into the call. Green: recovery verified, degraded counts zero, files exact through A and B. The 5r lines
     give what a read of each affected file returns through A and B after the recovery outcome.
The status samples (status-samples.tsv, one `efs-mgmt status` per member each second) cannot see sub-second states:
step 5's kill-to-restart window of node 4 is shorter than one sample, so a run may show no node down at all (the 6-member
sample set does not). `efs-mgmt status` exits 1 when any node is down (cmd_status, src/mgmt/efs_mgmt.c: down_nodes),
and also on a refused connection; a sample with full status text and rc 1 is a node-down view, not a refused call.
Exit 0 pass, 1 fail, 77 NOTRUN (no FUSE).
Run: EFS_STORE_ROOT=<run dir> python3 tests/test_r6_k383_mounted_restart.py --members 4"""
import argparse, hashlib, os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

RECOVERY_BASE_S = 120                 # multiplied by k.SLOW once, in the waits below
DEGRADED_BASE_S = 180
RECOVERY_S = RECOVERY_BASE_S * k.SLOW
DEGRADED_S = DEGRADED_BASE_S * k.SLOW


def payload(tag, size):
    chunks, n, total = [], 0, 0
    while total < size:
        d = hashlib.sha256(f'{tag}:{n}'.encode()).digest()
        chunks.append(d); total += len(d); n += 1
    return b''.join(chunks)[:size]


def sync_state(c, i):
    rc, out = k.mgmt(c.env, 'sync-status', c.ep(i))
    m = re.search(r'^  recovery (\S+)(?: phase=(\S+))?', out, re.M)
    r = re.search(r'^    reason: (.*)$', out, re.M)
    return (m.group(1), m.group(2), r.group(1) if r else '') if m else (None, None, '')


def degraded(c, i):
    rc, out = k.mgmt(c.env, 'status', c.ep(i))
    ch = re.search(r'^Degraded chunks: (\d+)', out, re.M)
    sg = re.search(r'^Degraded segments: (\d+)', out, re.M)
    cs = re.search(r'^Cluster state: (\S+)', out, re.M)
    return (int(ch.group(1)) if ch else None, int(sg.group(1)) if sg else None, cs.group(1) if cs else None)


def sample_status(c, ids, path, done):
    # observation only (no effect on the run): `efs-mgmt status` of every member once a second, from formation to the
    # end, one line per member: wall time, call duration, member, rc, output joined by ' | '
    with open(path, 'w') as f:
        while not done.is_set():
            t0 = time.time()
            for i in ids:
                try:
                    rc, out = k.mgmt(c.env, 'status', c.ep(i))
                except subprocess.TimeoutExpired:
                    rc, out = 'TIMEOUT', ''
                f.write(f'{t0:.3f}\t{time.time() - t0:.3f}\t{i}\t{rc}\t{" | ".join(out.splitlines())}\n')
            f.flush()
            done.wait(max(0.0, 1.0 - (time.time() - t0)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--members', type=int, choices=(4, 6), required=True)
    args = ap.parse_args()
    tag = f'K383 {args.members}-member mounted restart, packed segments'
    if not k.fuse_ok():
        print(f'{tag}: NOTRUN (no FUSE)'); return 77
    work = Path(tempfile.mkdtemp(prefix='efs-r6-k383-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_') and not x.startswith('EFS_TEST_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    # small files are packed into segments (K36 settings), as in tests/test_k383c_recovery_hold.py
    env.update(EFS_FAULT_PACK_MIN_AGE_MS='500', EFS_FAULT_PACK_INTERVAL_MS='200',
               EFS_FAULT_PACK_COMPACT_IDLE_S='1000000',
               EFS_FAULT_PACK_COMPACT_DAILY_START_MIN=str((time.gmtime().tm_hour * 60 + time.gmtime().tm_min
                                                     + 720) % 1440))
    ids = tuple(range(1, args.members + 1))
    c = k.Cluster(work, 'c', ids, env)
    bad, notes, mounts = [], [], []
    done, sampler = threading.Event(), None
    try:
        c.start(1)
        for i in ids[1:]:
            c.start(i, join=1)
        for i in ids:
            c.wait_log(i, rf'raft-host: formed: {args.members} members')
        sampler = threading.Thread(target=sample_status, args=(c, ids, work / 'status-samples.tsv', done))
        sampler.start()
        a = k.Mount(c, 1, 'a'); mounts.append(a)
        b = k.Mount(c, 2, 'b'); mounts.append(b)

        # 1. baseline
        base = payload('base', 1024 * 1024)
        (a.path / 'base.dat').write_bytes(base)
        smalls = {}
        for j in range(24):
            name = f'small-{j}.dat'
            smalls[name] = payload(name, (1, 300, 512, 4096, 5000, 9000, 12000, 16384)[j % 8])
            (a.path / name).write_bytes(smalls[name])
        os.sync()
        time.sleep(4 * k.SLOW)            # packer minimum age and interval (no pass/fail depends on it)
        base_deg = degraded(c, 1)
        print(f'1. baseline: degraded chunks/segments/state {base_deg}', flush=True)
        # 1a. the small files are in packed segments. The packer's files_packed counter (not the fragmentation
        # summary, which refreshes on a timer and reads segments=0 here) is the same on every member (each
        # reports the group's count), so the largest value must cover all the small files.
        pk = {i: k.mgmt(c.env, 'pack-compact', c.ep(i), '0')[1] for i in ids}
        packed = {i: sum(int(x) for x in re.findall(r'files_packed=(\d+)', o)) for i, o in pk.items()}
        segs = {i: sum(int(x) for x in re.findall(r'segments=(\d+)', o)) for i, o in pk.items()}
        print(f'1a. files packed per member: {packed} (summary segments {segs})', flush=True)
        if max(packed.values()) < len(smalls):
            bad.append(f'1a. small files not packed after the baseline ({max(packed.values())} of {len(smalls)}): {pk}')
        # the full status output, logged as a run artifact (step 1)
        art = work / 'status-step1.txt'
        art.write_text(k.mgmt(c.env, 'status', c.ep(1))[1])
        print(f'1b. efs-mgmt status artifact: {art}', flush=True)
        if base_deg[0] or base_deg[1]:
            bad.append(f'1. baseline already degraded: {base_deg}')

        # 2. SIGKILL member 3 and restart it at once; write a stripe-spanning file while it recovers
        c.stop(3, sig=signal.SIGKILL)
        c.restart(3)
        during = payload('during', 4 * 1024 * 1024)
        fe = 'OK'
        fd = os.open(a.path / 'during.dat', os.O_RDWR | os.O_CREAT, 0o644)
        try:
            os.write(fd, during)
            try:
                os.fsync(fd)
            except OSError as e:
                fe = str(e)
        finally:
            os.close(fd)
        print(f'2. during restart: fsync={fe}', flush=True)

        # 3. recovery of member 3 verified (polled through the log, no fixed sleep)
        try:
            c.wait_log(3, r'recovery: verified in \d+ ms', timeout=RECOVERY_BASE_S)
            print('3. recovery of node 3 verified', flush=True)
        except AssertionError:
            bad.append(f'3. recovery of node 3 not verified within {RECOVERY_S:.0f} s; last sync-status '
                       f'{sync_state(c, 3)}')

        # 4. degraded counts return to zero; bytes exact through A and B
        end, n = time.time() + DEGRADED_S, (None, None, None)
        while time.time() < end:
            n = degraded(c, 1)
            if n[0] == 0 and n[1] == 0:
                break
            time.sleep(1)
        (work / 'status-step4.txt').write_text(k.mgmt(c.env, 'status', c.ep(1))[1])
        print(f'4a. efs-mgmt status artifact: {work / "status-step4.txt"}', flush=True)
        if not (n[0] == 0 and n[1] == 0):
            bad.append(f'4. degraded chunks/segments still {n[:2]} {DEGRADED_S:.0f} s after restart (fsync={fe})')
        else:
            print(f'4. degraded counts back to zero (fsync={fe})', flush=True)
        for name, want in (('base.dat', base), ('during.dat', during)):
            if (a.path / name).read_bytes() != want:
                bad.append(f'4. {name} not exact through A')
            if (b.path / name).read_bytes() != want:
                bad.append(f'4. {name} not exact through B')
        if any((b.path / nm).read_bytes() != v for nm, v in smalls.items()):
            bad.append('4. packed files not exact through B')
        # 5. the second event: one forwarded degraded check or mark of node 4's recovery loses its connection after its
        #    reply was installed, more than 400 ms into the call (EFS_FAULT_FWD_DROP_FILE, the K383 step-5 hook,
        #    commit bad438350 on claude/k383-hook). Node 4 does not host group 0, so its checks are forwarded.
        drop = work / 'fwd.drop'
        drop.write_text('1\n')
        c.stop(4, sig=signal.SIGKILL)
        # A SIGKILL alone leaves node 4's written fragments in the page cache, and recovery forwards nothing for them
        # (measured: refs checked=30 missing=0). To give recovery missing fragments whose checks are forwarded, the
        # fragment files of node 4's store are removed while it is down (test-only fault injection, see the docstring).
        removed = 0
        for dp, dn, fn in os.walk(c.dir / 'n4'):
            if '/mdraft/' in dp + '/' or '/meta/' in dp + '/':
                continue
            for f in fn:
                if re.match(r'^\d+\.\d+\.\d+$', f):
                    os.remove(os.path.join(dp, f))
                    removed += 1
        print(f'5w. removed {removed} fragment files from node 4 store while it was down', flush=True)
        if removed == 0:
            bad.append('5. no fragment file found in node 4 store to remove')
        # written while node 4 is down: its recovery must check and mark these fragments (the forwarded work)
        # Node 4 hosts only group 2, so its checks for group 0 (odd inode shards) are the forwarded ones: write files
        # until two odd-inode files exist (the inode numbers come from the mount, see tests/test_r6_k379_space_returns.py).
        down4 = {}
        for j in range(8):
            if len([x for x in down4.values() if x[1] % 2]) >= 2:
                break
            name = f'down4-{j}.dat'
            data = payload(name, 2 * 1024 * 1024)
            fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
            try:
                os.write(fd, data)
                os.fsync(fd)
                ino = os.fstat(fd).st_ino
            finally:
                os.close(fd)
            down4[name] = (data, ino)
        if len([x for x in down4.values() if x[1] % 2]) < 2:
            bad.append('5. could not write two odd-inode files while node 4 was down (group 0 forwards)')
        print('5x. written while node 4 down: ' + ', '.join(f'{n} ino={v[1]}' for n, v in down4.items()), flush=True)
        c.restart(4, extra_env={'EFS_FAULT_FWD_DROP_FILE': str(drop)})
        end = time.time() + RECOVERY_S
        while drop.exists() and time.time() < end:
            time.sleep(0.5)
        if drop.exists():
            bad.append('5. the hook did not fire: node 4 made no forwarded degraded check or mark')
        else:
            print('5a. one forwarded degraded check or mark lost its connection after its reply (hook fired)', flush=True)
        try:
            c.wait_log(4, r'recovery: verified in \d+ ms', timeout=RECOVERY_BASE_S)
            print('5b. recovery of node 4 verified after the dropped forward', flush=True)
        except AssertionError:
            bad.append(f'5. recovery of node 4 not verified after the dropped forward; last sync-status {sync_state(c, 4)}')
        # caller-visible result right after the recovery outcome: what a read of each affected file returns through
        # mount A and through mount B (bytes exact, or the errno the read raised)
        for name, want in [(n, v[0]) for n, v in down4.items()]:
            for label, mnt in (('A', a), ('B', b)):
                try:
                    got = (mnt.path / name).read_bytes()
                    res = 'exact' if got == want else f'WRONG BYTES ({len(got)} B)'
                except OSError as e:
                    res = f'errno {e.errno} ({os.strerror(e.errno)})'
                print(f'5r. read {name} through {label}: {res}', flush=True)
        end, n = time.time() + DEGRADED_S, (None, None, None)
        while time.time() < end:
            n = degraded(c, 1)
            if n[0] == 0 and n[1] == 0:
                break
            time.sleep(1)
        if not (n[0] == 0 and n[1] == 0):
            bad.append(f'5. degraded chunks/segments still {n[:2]} {DEGRADED_S:.0f} s after the dropped forward')
        for name, want in [('base.dat', base), ('during.dat', during)] + [(n, v[0]) for n, v in down4.items()]:
            if (a.path / name).read_bytes() != want or (b.path / name).read_bytes() != want:
                bad.append(f'5. {name} not exact after the dropped forward')
    finally:
        done.set()
        if sampler:
            sampler.join()
        for m in mounts:
            m.close()
        c.stop_all()
    for n in notes:
        print('note: ' + n, flush=True)
    if bad:
        print(f'{tag}: FAIL: ' + '; '.join(bad), flush=True)
        return 1
    print(f'{tag}: PASS (status samples: {work / "status-samples.tsv"})', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
