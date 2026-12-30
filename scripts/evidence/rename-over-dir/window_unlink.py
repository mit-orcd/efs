#!/usr/bin/env python3
"""A call that removes a name, held between its read of the row and its read of the row's version.

    python3 scripts/evidence/rename-over-dir/window_unlink.py symlink|fifo|rename|leak

symlink, fifo: unlink("a") of a one-name symlink or FIFO is held (EFS_FAULT_UNLINK_HOLD_CAPTURED_FILE), link("a", "b")
  from the other mount, release. POSIX: link() answers 0 and "b" works, or it fails. The hold stays armed after the
  release: a removal that lost is run again and is held a second time ("ran_again"); it must then remove "a" alone.
rename: the same with rename("r", "a") over the symlink (EFS_FAULT_RENAME_HOLD_PRECHECK_FILE).
leak: a regular file with names "a" and "b", unlink() of both held together, released. POSIX: the file is gone; a row left
  with link count 0 and no reap record is never reclaimed. Built rowread next to this file (see rowread.c).
Fault build, FUSE, EFS_STORE_ROOT and TMPDIR on the data volume, 3 loopback members, two mounts. Exit 1 DEFECT, 2 no order."""
import errno, json, os, shutil, stat, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

ARM = sys.argv[1]
assert ARM in ('symlink', 'fifo', 'rename', 'leak')
HOOK = 'EFS_FAULT_RENAME_HOLD_PRECHECK_FILE' if ARM == 'rename' else 'EFS_FAULT_UNLINK_HOLD_CAPTURED_FILE'
ROWREAD = Path(__file__).with_name('rowread')


def release(gate):
    if gate.exists():
        fd = os.open(gate, os.O_RDWR | os.O_NONBLOCK); gate.unlink(); os.close(fd)


def call(out, key, fn):
    try:
        fn(); out[key] = 0
    except OSError as e:
        out[key] = errno.errorcode.get(e.errno, e.errno)


def look(mount, rel):
    try:
        st = os.lstat(mount.path / rel)
    except OSError as e:
        return errno.errorcode.get(e.errno, e.errno)
    if stat.S_ISLNK(st.st_mode):
        try:
            return 'link->' + os.readlink(mount.path / rel)
        except OSError as e:
            return 'link, readlink ' + errno.errorcode.get(e.errno, e.errno)
    return 'fifo' if stat.S_ISFIFO(st.st_mode) else 'reg nlink=%d' % st.st_nlink


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client: not a pass'); return 2
    work = Path(tempfile.mkdtemp(prefix='efs-unwin-', dir=os.environ.get('TMPDIR')))
    gate = work / 'hold.fifo'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', **{HOOK: str(gate)})
    out, rc = {'arm': ARM}, 2
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    held = lambda: ''.join(c.last_run(i) for i in (1, 2, 3)).count(f'host-fault: {HOOK} held')

    def until(what, fn, seconds=30):
        end = time.monotonic() + seconds
        while not fn():
            c.check_alive()
            if time.monotonic() > end:
                raise AssertionError('timed out: ' + what)
            time.sleep(0.05)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m, o = k.Mount(c, 1, 'other'), k.Mount(c, 2, 'held')
        # the names live in a directory of the other parity than the file, so the removal is a transaction
        dirs = {}
        for i in range(64):
            d = m.path / f'd{i}'; d.mkdir()
            dirs.setdefault(d.stat().st_ino & 1, d)
            if len(dirs) == 2:
                break
        born, home = dirs[0], dirs[1]
        if ARM == 'fifo':
            os.mkfifo(born / 'a')
        elif ARM == 'leak':
            (born / 'a').write_bytes(b'x' * 4096)
        else:
            os.symlink('target', born / 'a')
        os.rename(born / 'a', home / 'a')
        ino = os.lstat(home / 'a').st_ino
        out.update(ino=ino, ino_parity=ino & 1, dir_parity=home.stat().st_ino & 1)
        a, b = f'{home.name}/a', f'{home.name}/b'
        if ARM == 'leak':
            os.link(home / 'a', home / 'b')
        if ARM == 'rename':
            os.symlink('newer', home / 'r')
        time.sleep(2)
        os.mkfifo(gate)
        if ARM == 'leak':
            ts = [threading.Thread(target=call, args=(out, 'unlink_a', lambda: os.unlink(o.path / a)), daemon=True),
                  threading.Thread(target=call, args=(out, 'unlink_b', lambda: os.unlink(m.path / b)), daemon=True)]
            for t in ts:
                t.start()
            until('both unlinks held', lambda: held() >= 2, 15)
            release(gate)
        else:
            if ARM == 'rename':
                first = ('rename', lambda: os.rename(o.path / home.name / 'r', o.path / a))
            else:
                first = ('unlink_a', lambda: os.unlink(o.path / a))
            ts = [threading.Thread(target=call, args=(out, first[0], first[1]), daemon=True)]
            ts[0].start()
            until('the removal held', lambda: held() >= 1)
            t = threading.Thread(target=call, daemon=True,
                                 args=(out, 'link', lambda: os.link(m.path / a, m.path / b, follow_symlinks=False)))
            t.start(); t.join(timeout=4); ts.append(t)
            out['link_returned_while_held'] = not t.is_alive()
            os.close(os.open(gate, os.O_RDWR | os.O_NONBLOCK))  # free the holder, the gate stays
            end = time.monotonic() + 15
            while held() < 2 and ts[0].is_alive() and time.monotonic() < end:
                time.sleep(0.05)
            out['ran_again'] = held() >= 2
            release(gate)
        for t in ts:
            t.join(30)
        out['threads_done'] = not any(t.is_alive() for t in ts)
        time.sleep(3)  # past the mounts' name caches
        for label, mount in (('other_mount', m), ('held_mount', o)):
            out[label] = {'a': look(mount, a), 'b': look(mount, b)}
        m.close(); o.close()
        if ARM == 'leak':
            time.sleep(20)  # reap passes
            c.stop_all()
            kvs = sorted(str(p) for p in Path(c.dir).rglob('kv') if p.parent.name == 'mdraft')
            out['members'] = []
            for n, kv in enumerate(kvs):
                copy = work / f'kv{n}'
                shutil.copytree(kv, copy)
                r = subprocess.run([str(ROWREAD), str(copy), str(ino)], capture_output=True, text=True, timeout=120)
                out['members'].append(r.stdout.strip() or 'rowread rc=%d' % r.returncode)
            defect = any('row_rc=0 nlink=0 reap=no' in x for x in out['members'])
            setup = len(kvs) == 3 and out.get('unlink_a') == 0 and out.get('unlink_b') == 0
        else:
            works = 'fifo' if ARM == 'fifo' else 'link->target'
            linked = out.get('link') == 0
            left = 'link->newer' if ARM == 'rename' else 'ENOENT'  # what "a" is once one name is removed
            want = {'a': left, 'b': works}
            removed = out.get('rename' if ARM == 'rename' else 'unlink_a') == 0
            defect = linked and not (removed and all(out[x] == want for x in ('other_mount', 'held_mount')))
            setup = out['threads_done'] and linked and out['ran_again']
        print('UNWIN ' + json.dumps(out), flush=True)
        print('UNWIN ' + ('DEFECT' if defect else 'no defect in this run'), flush=True)
        rc = 1 if defect else (0 if setup else 2)
    except AssertionError as e:
        print('UNWIN SETUP: %s; out=%s' % (e, out))
    finally:
        release(gate)
        c.stop_all()
        print('logs:', work)
    return rc


if __name__ == '__main__':
    sys.exit(main())
