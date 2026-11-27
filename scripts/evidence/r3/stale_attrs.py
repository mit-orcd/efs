#!/usr/bin/env python3
"""What does mount A (the writer or holder) read after mount B changes a file by path? No verdict: prints `R3C {json}` per case.
Run from a built tree's root (with ports.py on nuc). CASES=state:op[:action],... selects, default all; POLL=<s> how long A is
polled; an action is the ONE thing A does if still stale (see act()); NOACT=1 with END_UMOUNT=1 reads B again after A unmounts.
EFS_R3_CLIENT=<binary under the tree> (default efs-fuse); KEEP=<dir> receives the mount logs."""
import itertools, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k  # noqa: E402

# A's state when B changes the file
STATES = ('closed', 'fsync_closed', 'open_written', 'open_synced', 'open_readonly', 'never_opened',
          'renamed_new', 'renamed_over', 'renamed_dir',  # A wrote and closed, then renamed (new name, over a file, across dirs)
          'renamed_only', 'renamed_held',  # B wrote the file; A only renamed it (renamed_held: A also holds it open read-only)
          'mknod',  # A created it with mknod (no open, no write); B then wrote it
          'selftrunc', 'selfutime', 'selfchmod',  # A wrote and closed, then A changed it by path (truncate / utime / chmod)
          'open_written_renamed',  # A wrote, renamed with the descriptor open and nothing flushed (safety control)
          # other operations on A, then B changes: does any of them leave a dirty mark without data?
          'selflink', 'selfchown', 'selfotrunc',  # B wrote it, A hard-linked / chowned it; A rewrote it with O_TRUNC
          'otrunc_held', 'ftrunc_held')  # A opened it with O_TRUNC (B then rewrote it) / ftruncated it, and holds it
# renamed_held_rw / renamed_held_ap: renamed_held with a read-write (append) descriptor, for the write actions
OPS = ('trunc_down', 'trunc_up', 'rewrite_short', 'utime_back', 'utime_fwd', 'chmod')
SIZE = 8192


def view(x):
    try: st = os.stat(x) if not isinstance(x, int) else os.fstat(x)
    except OSError as e: return {'err': e.errno}
    return {'size': st.st_size, 'mtime': int(st.st_mtime), 'mode': st.st_mode & 0o777}


def change(op, p):
    """apply op by path; returns (field, value) a fresh view must show"""
    if op == 'trunc_down': os.truncate(p, 5000); return 'size', 5000
    if op == 'trunc_up': os.truncate(p, 20000); return 'size', 20000
    if op == 'rewrite_short': p.write_bytes(b'R' * 3000); return 'size', 3000  # O_TRUNC, write, close
    if op == 'none': return 'size', SIZE
    if op == 'utime_back': os.utime(p, (1000000000, 1000000000)); return 'mtime', 1000000000
    if op == 'utime_fwd':
        t = int(time.time()) + 100000
        os.utime(p, (t, t)); return 'mtime', t
    os.chmod(p, 0o600); return 'mode', 0o600


def act(action, pa, parent, fd):
    """One thing mount A does; returns what A's stat shows afterwards (at once and 5 s later)"""
    kept = None
    out = {'rc': 'ok'}
    try:
        if action == 'listdir': os.listdir(parent)
        elif action == 'open_only': kept = os.open(pa, os.O_RDONLY)
        elif action == 'open_close': os.close(os.open(pa, os.O_RDONLY))
        elif action == 'write_new':
            n = os.open(pa, os.O_WRONLY); os.pwrite(n, b'W', 0); out['after_write_before_close'] = view(pa); os.close(n)
        elif action == 'fsync_new':
            n = os.open(pa, os.O_WRONLY); os.fsync(n); os.close(n)
        elif action == 'fsync_held': os.fsync(fd)
        elif action == 'close_held': os.close(fd)
        elif action == 'write_held': os.pwrite(fd, b'W', 0)
        elif action == 'append_held': os.write(fd, b'W' * 10)
    except OSError as e: out['rc'] = e.errno
    out['now'] = view(pa)
    time.sleep(5)
    out['after_5s'] = view(pa)
    if kept is not None: os.close(kept); out['after_its_close'] = view(pa)
    return out


def main():
    k.FUSE = k.root / os.environ.get('EFS_R3_CLIENT', 'efs-fuse')
    assert k.fuse_ok()
    poll = float(os.environ.get('POLL', '3'))
    cases = [tuple(c.split(':')) for c in os.environ['CASES'].split(',')] if os.environ.get('CASES') else \
        [(s, o) for s in STATES for o in OPS]
    keep = Path(os.environ['KEEP']); keep.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='efs-r3a-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    deadline = time.time() + float(os.environ.get('BUDGET', '240'))
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')
        (a.path / 'd').mkdir()
        held = []  # NOACT: A takes no action; END_UMOUNT then unmounts A and B reads again
        for state, op, *action in cases:
            action = action[0] if action else None
            if time.time() > deadline: print('R3C budget reached, not run from', state, op, flush=True); break
            name = f'{state}-{op}-{action}'
            pa, pb = a.path / f'd/{name}', b.path / f'd/{name}'
            fd = None
            if state in ('selftrunc', 'selfutime', 'selfchmod'):
                pa.write_bytes(b'A' * 12000)
                if state == 'selftrunc': os.truncate(pa, SIZE)
                else:
                    os.truncate(pa, SIZE)  # same size as the others
                    pa.read_bytes()        # open and close: whatever the truncate left is published
                    if state == 'selfutime': os.utime(pa, (int(time.time()), int(time.time())))
                    else: os.chmod(pa, 0o640)
            elif state == 'open_written_renamed':
                src = a.path / f'd/src-{state}-{op}'
                fd = os.open(src, os.O_CREAT | os.O_RDWR, 0o644)
                os.write(fd, b'A' * SIZE)
                os.rename(src, pa)
            elif state in ('selflink', 'selfchown'):
                src = b.path / f'd/src-{state}-{op}' if state == 'selflink' else pb
                src.write_bytes(b'B' * SIZE)
                if state == 'selflink': os.link(a.path / 'd' / src.name, pa)
                else: os.chown(pa, -1, os.getgid())
            elif state == 'selfotrunc':
                pa.write_bytes(b'A' * 12000)
                pa.write_bytes(b'A' * SIZE)
            elif state in ('otrunc_held', 'ftrunc_held'):
                pb.write_bytes(b'B' * SIZE)
                if state == 'otrunc_held':
                    fd = os.open(pa, os.O_RDWR | os.O_TRUNC)
                    pb.write_bytes(b'B' * SIZE)
                else:
                    fd = os.open(pa, os.O_RDWR)
                    os.ftruncate(fd, SIZE)
            elif state == 'mknod':
                os.mknod(pa, 0o100644)
                pb.write_bytes(b'B' * SIZE)
            elif state.startswith(('renamed_only', 'renamed_held')):
                src = b.path / f'd/src-{state}-{op}'
                src.write_bytes(b'B' * SIZE)
                if state.startswith('renamed_held'):
                    flags = {'renamed_held': os.O_RDONLY, 'renamed_held_rw': os.O_RDWR,
                             'renamed_held_ap': os.O_RDWR | os.O_APPEND}[state]
                    fd = os.open(a.path / 'd' / src.name, flags)
                os.rename(a.path / 'd' / src.name, pa)
            elif state.startswith('renamed'):
                (a.path / 's').mkdir(exist_ok=True)
                src = a.path / (('s/' if state == 'renamed_dir' else 'd/') + f'src-{op}')
                if state != 'renamed_new': pa.write_bytes(b'T' * 100)
                src.write_bytes(b'A' * SIZE)
                os.rename(src, pa)
            elif state in ('closed', 'fsync_closed', 'open_written', 'open_synced'):
                fd = os.open(pa, os.O_CREAT | os.O_RDWR, 0o644)
                os.write(fd, b'A' * SIZE)
                if state in ('fsync_closed', 'open_synced'): os.fsync(fd)
                if state.endswith('closed'): os.close(fd); fd = None
            else:
                pb.write_bytes(b'B' * SIZE)
                if state == 'open_readonly': fd = os.open(pa, os.O_RDONLY)
                else: os.stat(pa)
            r = {'state': state, 'op': op, 'action': action, 'path': name, 'ino': view(pa) and os.stat(pa).st_ino,
                 'A_before': view(pa), 'B_before': view(pb)}
            try: field, want = change(op, pb)
            except OSError as e:
                r['B_op_errno'] = e.errno; print('R3C ' + json.dumps(r), flush=True)
                if fd is not None: os.close(fd)
                continue
            t0 = time.time()
            r['want'] = [field, want]; r['B_after'] = view(pb)
            fresh = lambda v: v.get(field) == want
            first = {}  # how -> seconds until fresh, or None
            reads = {'path': pa} if fd is None else {'path': pa, 'fd': fd}
            seen = {}
            while True:
                for how, x in reads.items():
                    v = view(x); seen.setdefault(how, v)
                    if how not in first and fresh(v): first[how] = round(time.time() - t0, 3)
                    seen[how + '_last'] = v
                if len(first) == len(reads) or time.time() - t0 > poll: break
                time.sleep(0.05)
            r['A_first'] = {h: seen[h] for h in reads}
            r['A_fresh_after_s'] = {h: first.get(h) for h in reads}
            r['A_stale_last'] = {h: seen[h + '_last'] for h in reads if h not in first}
            if fd is not None:
                data = os.pread(fd, 40000, 0)
                r['A_fd_read_len'] = len(data)
                if op == 'trunc_down': r['A_fd_bytes_past_new_end'] = sorted({chr(x) for x in data[5000:]})
            if os.environ.get('NOACT'):
                held.append((r, pb, fd)); continue
            if action and (r['A_stale_last'] or action.startswith(('append', 'write'))):  # writes also check what reaches B
                r['A_action'] = act(action, pa, a.path / 'd', fd)
                if action == 'close_held': fd = None
            r['A_end'] = view(pa)
            if fd is not None: os.close(fd); fd = None
            time.sleep(1)
            r['A_after_close'] = view(pa)
            r['B_end'] = view(pb)  # differs from B_after: B's change was lost
            data = pb.read_bytes()
            r['B_len_end'] = len(data)
            r['B_data_end'] = [[chr(c) if c else '0', len(list(g))] for c, g in itertools.groupby(data)][:8]
            print('R3C ' + json.dumps(r), flush=True)
        if held:
            for r, pb, fd in held:
                if fd is not None: os.close(fd)
                r['B_before_umount'] = view(pb)
            a.log.flush(); shutil.copy(a.logp, keep / a.logp.name)
            a.close()
            time.sleep(1)
            for r, pb, fd in held:
                r['B_after_A_umount'] = view(pb); r['B_len_end'] = len(pb.read_bytes())
                print('R3C ' + json.dumps(r), flush=True)
    finally:
        for m in list(c.mounts):
            m.log.flush()
        logs = [m.logp for m in c.mounts]
        for p in logs: shutil.copy(p, keep / p.name)
        c.stop_all()
        for p in logs:
            if p.exists(): shutil.copy(p, keep / p.name)
        subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)], stdout=subprocess.DEVNULL)


if __name__ == '__main__':
    main()
