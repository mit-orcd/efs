#!/usr/bin/env python3
"""K166: a rename into a HASHED directory that an rmdir is about to commit over.

The rename handler's `two_dseq = !(ssh == dsh && s_lane == d_lane)` ignored whether the two parents are one directory: for `mv A/x B/x`
(same name, so the same lane number) with lane_shard(A,L) == lane_shard(B,L), it bumped only A's lane dseq and never B's. An rmdir of B whose
emptiness check ran before the rename applied (its witnesses are B's lane dseq values) then committed over the moved child.
Fault build (`make tests/faults/symlink-replay-client tests/faults/efsd`), FUSE, TMPDIR on the test host, 3 loopback members, two mounts,
EFS_FAULT_DIR_SPREAD_MIN=4. Fixture: directories are made empty first, a pair (A, B) and a lane L with lane_shard(A,L) == lane_shard(B,L) is
chosen by the lane functions of src/kv/kv_key.c (ported below), (for example two directories whose inode numbers share their low 12 bits: lane_shard is then equal for every lane; about 1 pair in 4096, so K166_DIRS=400 directories) A and B are made HASHED (16 seed files), A gets the file x (lane L), B's lane L
is established (x created and unlinked) and B is emptied.
  1. the rmdir of B (second mount) is parked right after its emptiness check (EFS_FAULT_RMDIR_HOLD_EMPTY_FILE);
  2. rename(A/x, B/x) on the first mount while it is parked;
  3. the hold is released.
Prints `K166 {json}` and a verdict. DEFECT (exit 1): the rename returned 0 and the rmdir returned 0 (stat(B) ENOENT, x unreachable).
Exit 0: no defect (the rmdir was refused). Exit 2: setup failure (no pair found, a hold never held, or the rename did not return while parked).
The fault build logs `k166: rename same=.. ssh=.. dsh=.. s_lane=.. d_lane=.. two_dseq=..` (printed under `trace`).

Strict exit (Codex 501), POSIX terms. Calls: rmdir(B) on mount 2 parked after its emptiness check; rename(A/x, B/x) on mount 1.
POSIX and Linux on xfs serialise them: rename wins -> rename() 0, rmdir() ENOTEMPTY, stat(B) 0, x only in B; rmdir wins ->
rmdir() 0, rename() ENOENT, stat(B) ENOENT, x still in A with its bytes. Exit 0 ONLY for one of those two outcomes; any other
errno or pair (EIO, EBUSY, ESTALE, both 0, both refused), x lost or in both places, or a hung call exits 1; a setup that
did not produce the order exits 2 and is never a pass.

Cases (argv[1], default rename; Codex review-2466/578): the same parked rmdir(B) against an entry added in B's already-used lane by
create (open O_CREAT), link (link(A/x, B/x), hard link), symlink or mkdir (subdirectory), and `control` with no add. POSIX and Linux on xfs:
add first -> the add returns 0, rmdir() ENOTEMPTY, the new entry remains accessible (right type, bytes or target; the link is A/x's inode);
rmdir first -> the add ENOENT, rmdir() 0, stat(B) ENOENT (the link source A/x intact); control -> rmdir() 0, stat(B) ENOENT.
Only `rename` needs the same-lane-shard pair; the other cases use two directories."""
import errno, json, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

RH = 'EFS_FAULT_RMDIR_HOLD_EMPTY_FILE'
NDIRS = int(os.environ.get('K166_DIRS', '400'))


def lane(name):
    h = 2166136261
    for b in name.encode():
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h % 64


def lane_shard(ino, ln):
    h = (ino * 2654435761) & 0xffffffff
    return ((ino & 0xfff) + ln * (2 * (h & 0x7ff) + 1)) & 0xfff


def release(gate):
    if gate.exists():
        fd = os.open(gate, os.O_RDWR | os.O_NONBLOCK); gate.unlink(); os.close(fd)


CASES = ('rename', 'create', 'link', 'symlink', 'mkdir', 'control')


def add_entry(case, A, B, x):
    if case == 'rename': os.rename(A / x, B / x)
    elif case == 'create': os.close(os.open(B / x, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o644))
    elif case == 'link': os.link(A / x, B / x)
    elif case == 'symlink': os.symlink('k166', B / x)
    elif case == 'mkdir': os.mkdir(B / x)


def entry_ok(case, A, B, x):
    """The added entry is reachable in B with the right type and content."""
    try:
        if case == 'rename': return (B / x).read_bytes() == b'k166' and not (A / x).exists()
        if case == 'create': return (B / x).is_file() and (B / x).stat().st_size == 0
        if case == 'link': return (B / x).read_bytes() == b'k166' and os.path.samestat(os.stat(A / x), os.stat(B / x))
        if case == 'symlink': return os.readlink(B / x) == 'k166'
        if case == 'mkdir': return (B / x).is_dir()
    except OSError:
        return False
    return False


def main():
    case = sys.argv[1] if len(sys.argv) > 1 else 'rename'
    if case not in CASES:
        print(f'usage: rename_into_rmdir.py [{"|".join(CASES)}]'); return 2
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client: not a pass'); return 2
    work = Path(tempfile.mkdtemp(prefix='efs-k166-', dir=os.environ.get('TMPDIR')))
    rg = work / 'empty.fifo'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4', **{RH: str(rg)})
    out, rc = {}, 2
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    logs = lambda: ''.join(c.last_run(i) for i in (1, 2, 3))
    def until(what, fn, seconds=30):
        end = time.monotonic() + seconds
        while not fn():
            c.check_alive()
            if time.monotonic() > end:
                raise AssertionError('timed out: ' + what)
            time.sleep(0.05)  # the poll cadence of k33_daemons.wait_log
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m, rm = k.Mount(c, 1, 'rename'), k.Mount(c, 2, 'remove')
        dirs = []
        for i in range(NDIRS if case == 'rename' else 2):
            d = m.path / f'd{i}'; d.mkdir(); dirs.append((d, d.stat().st_ino))
        pick = (dirs[0][0], dirs[1][0], lane('x0')) if case != 'rename' else None
        for a, ia in (dirs if case == 'rename' else ()):
            for b, ib in dirs:
                if a == b:
                    continue
                for ln in range(64):
                    if lane_shard(ia, ln) == lane_shard(ib, ln):
                        pick = (a, b, ln); break
                if pick: break
            if pick: break
        out['case'] = case
        out['inos'] = [ia for _, ia in dirs][:12]
        assert pick, 'no directory pair with equal lane shards in %d directories' % NDIRS
        A, B, ln = pick
        x = next(n for n in (f'x{j}' for j in range(1 << 14)) if lane(n) == ln)
        out.update(A=A.name, B=B.name, lane=ln, name=x)
        for d in (A, B):
            for i in range(16):
                (d / f'seed{i}').write_bytes(b'x')
        (A / x).write_bytes(b'k166')  # the rename and link source; the other cases leave it unused
        (B / x).write_bytes(b'y'); (B / x).unlink()  # B's lane ln is established
        for ch in B.iterdir():
            ch.unlink()
        out['b_mtime_before'] = B.stat().st_mtime_ns
        os.mkfifo(rg)
        def rmd():
            try: os.rmdir(rm.path / B.name); out['rmdir'] = 0
            except OSError as e: out['rmdir'] = errno.errorcode.get(e.errno, e.errno)
        tr = threading.Thread(target=rmd, daemon=True); tr.start()
        until('the rmdir parked after its emptiness check', lambda: f'host-fault: {RH} held' in logs())
        res = {}
        def ren():
            try: add_entry(case, A, B, x); res['rename'] = 0
            except OSError as e: res['rename'] = errno.errorcode.get(e.errno, e.errno)
        tn = threading.Thread(target=(lambda: res.update(rename='none')) if case == 'control' else ren, daemon=True)
        tn.start(); tn.join(timeout=8)
        out['rename_returned_while_parked'] = not tn.is_alive()
        release(rg)
        tr.join(30); tn.join(30)
        out['rename'] = res.get('rename', 'blocked')
        out['threads_done'] = not tr.is_alive() and not tn.is_alive()
        try: os.stat(B); out['stat_B'] = 'ok'
        except OSError as e: out['stat_B'] = errno.errorcode.get(e.errno, e.errno)
        if out['stat_B'] == 'ok':
            out['b_mtime_after'] = B.stat().st_mtime_ns
            out['b_mtime_moved'] = out['b_mtime_after'] != out['b_mtime_before']
            out['x_in_B'] = os.path.lexists(B / x); out['x_in_A'] = os.path.lexists(A / x)
        else:
            try: (A / x).stat(); out['x_in_A'] = True
            except OSError: out['x_in_A'] = False
        out['trace'] = [l.strip() for l in logs().splitlines() if 'k166:' in l][-3:]
        out['load'] = os.getloadavg()[0]
        defect = out['rename'] == 0 and out.get('rmdir') == 0
        rename_won = out['rename'] == 0 and out.get('rmdir') == 'ENOTEMPTY' and out['stat_B'] == 'ok' \
            and out.get('x_in_B') is True and entry_ok(case, A, B, x) and (case in ('create', 'link', 'symlink', 'mkdir') or out.get('x_in_A') is False)
        rmdir_won = out['rename'] == 'ENOENT' and out.get('rmdir') == 0 and out['stat_B'] == 'ENOENT' \
            and (case in ('create', 'symlink', 'mkdir') or (out.get('x_in_A') is True and (A / x).read_bytes() == b'k166'))
        if case == 'control':
            rename_won = False
            rmdir_won = out['rename'] == 'none' and out.get('rmdir') == 0 and out['stat_B'] == 'ENOENT'
        out['serialised'] = 'rename-first' if rename_won else 'rmdir-first' if rmdir_won else 'NEITHER'
        defect = defect or (out['threads_done'] and not (rename_won or rmdir_won))
        t = re.search(r'k166: rename same=(\d+) ssh=(\d+) dsh=(\d+) s_lane=(\d+) d_lane=(\d+)', ' '.join(out['trace']))
        shard = case != 'rename' or (bool(t) and t.group(1) == '0' and t.group(2) == t.group(3) and t.group(4) == t.group(5))  # two directories on one lane shard
        out['shard_condition_held'] = shard
        if not shard: print('K166 SETUP: the rename trace does not show same=0, ssh==dsh and s_lane==d_lane; not a test of K166')
        rc = (1 if defect else 0) if shard and (case != 'rename' or out['rename_returned_while_parked']) and out['threads_done'] else 2
        print('K166 ' + json.dumps(out), flush=True)
        print('K166 ' + ('DEFECT' if defect else 'no defect in this run'), flush=True)
        m.close(); rm.close()
    except AssertionError as e:
        print('K166 SETUP: %s; out=%s' % (e, out))
    finally:
        release(rg)
        c.stop_all()
        if os.environ.get('K166_KEEP'): print('K166 kept', work)
        else: subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)])
    return rc


if __name__ == '__main__':
    sys.exit(main())
