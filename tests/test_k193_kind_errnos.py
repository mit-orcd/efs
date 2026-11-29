#!/usr/bin/env python3
"""K193: a name changes kind while rename(), unlink() or rmdir() of it is held inside the server.

Each cell: `a` (mount on member 1) starts the call and is held at a server FIFO; `b` (member 2) replaces what the name
is; `a` is released. The kernel of mount `a` looked before `b` changed the name, so the refusal is the server's:
  rename(file, name), name becomes a directory   EISDIR
  rename(dir, name),  name becomes a file        ENOTDIR
  unlink(name),       name becomes a directory   EISDIR, the directory stays (held before routing; and a symlink
                                                 held after the capture, where the refusal is the log apply's)
  rmdir(name),        name becomes a file        ENOTDIR, the file stays
What `b` made is still at the name, read on a new mount on member 3, and a refused rename keeps its source.
The `still` cell has no race: the errnos the kernel answers by itself, listed so a change shows.

usage: test_k193_kind_errnos.py [CELL...]      Needs tests/faults/efsd and efs-fuse. Exit 0: every cell passes.
"""
import errno
import os
import stat
import sys
import threading
import traceback
import k33_daemons as k
import test_k189_name_matrix as m
from test_k154_foreign_retry import wait

# cell: (held call, hold file, name before, name after, errno of the held call)
CELLS = {
    'rename-file-onto-new-dir': ('rename-file', 'EFS_FAULT_RENAME_HOLD_CAPTURED_FILE', None, 'dir', 'EISDIR'),
    'rename-dir-onto-new-file': ('rename-dir', 'EFS_FAULT_RENAME_HOLD_CAPTURED_FILE', None, 'file', 'ENOTDIR'),
    'unlink-of-new-dir': ('unlink', 'EFS_FAULT_UNLINK_HOLD_BEFORE_FILE', 'file', 'dir', 'EISDIR'),
    'unlink-of-new-dir-at-apply': ('unlink', 'EFS_FAULT_UNLINK_HOLD_CAPTURED_FILE', 'symlink', 'dir', 'EISDIR'),
    'rmdir-of-new-file': ('rmdir', 'EFS_FAULT_RMDIR_HOLD_EMPTY_FILE', 'dir', 'file', 'ENOTDIR'),
}


def result(op):
    try:
        op()
        return 'ok'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


def kind(path):
    try:
        st = os.lstat(path)
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))
    return 'dir' if stat.S_ISDIR(st.st_mode) else 'file'


def make(path, what):
    if what == 'dir':
        os.mkdir(path)
    elif what == 'symlink':
        os.symlink('nowhere', path)
    else:
        path.write_bytes(b'x')


def run(cl, cell):
    call, env, before, after, want = CELLS[cell]
    cl.n += 1
    rel = f'd{cl.n}'
    base = cl.b.path / rel
    base.mkdir()
    if before:
        make(base / 'name', before)
    if call.startswith('rename'):
        make(base / 'source', 'dir' if call == 'rename-dir' else 'file')
    p = cl.a.path / rel
    op = {'unlink': lambda: os.unlink(p / 'name'), 'rmdir': lambda: os.rmdir(p / 'name')}.get(
        call, lambda: os.rename(p / 'source', p / 'name'))
    got = {}

    def change():
        if before:
            (os.rmdir if before == 'dir' else os.unlink)(base / 'name')
        make(base / 'name', after)

    ta = threading.Thread(target=lambda: got.__setitem__('a', result(op)), daemon=True)
    tb = threading.Thread(target=lambda: got.__setitem__('b', result(change)), daemon=True)
    gate, held = cl.work / f'{env}.fifo', f'host-fault: {env} held'
    seen, writer = cl.count(held), None
    os.mkfifo(gate)
    try:
        ta.start()
        wait(cl.c, f'a held at {env}', lambda: cl.count(held) > seen or not ta.is_alive())
        assert cl.count(held) > seen, f'a returned {got.get("a")} without reaching {env}'
        writer = os.open(gate, os.O_WRONLY)  # the held reader is now in read()
        gate.unlink()                        # every later arrival passes
        tb.start()
        wait(cl.c, 'b returned', lambda: not tb.is_alive(), 20)
    finally:
        gate.unlink(missing_ok=True)
        if writer is not None:
            os.write(writer, b'1')
            os.close(writer)
    for t in (ta, tb):
        t.join(timeout=60)
        assert not t.is_alive(), f'a call did not return: {got}'
    view = cl.mount(3, f'v{cl.n}')
    try:
        left = kind(view.path / rel / 'name')
        src = kind(view.path / rel / 'source') if call.startswith('rename') else None
    finally:
        view.close()
        cl.mounts.remove(view)
    ok = got == {'a': want, 'b': 'ok'} and left == after and src in (None, 'dir' if call == 'rename-dir' else 'file')
    return ok, f'a={got.get("a")} want {want}; b={got.get("b")}; name is {left}' + (f'; source is {src}' if src else '')


def still(cl):
    """no race: what an application gets when the name already is the wrong kind"""
    cl.n += 1
    d = cl.a.path / f'd{cl.n}'
    d.mkdir()
    (d / 'f').write_bytes(b'x')
    (d / 'dir').mkdir()
    cases = (('unlink(dir)', lambda: os.unlink(d / 'dir'), 'EISDIR'),
             ('rmdir(file)', lambda: os.rmdir(d / 'f'), 'ENOTDIR'),
             ('link(dir)', lambda: os.link(d / 'dir', d / 'l'), 'EPERM'),
             ('rename(file, dir)', lambda: os.rename(d / 'f', d / 'dir'), 'EISDIR'),
             ('rename(dir, file)', lambda: os.rename(d / 'dir', d / 'f'), 'ENOTDIR'),
             ('rename(dir, own subdirectory)', lambda: os.rename(d / 'dir', d / 'dir' / 'in'), 'EINVAL'))
    got = [(what, result(op), want) for what, op, want in cases]
    return all(g == w for _, g, w in got), '; '.join(f'{x}={g}' + ('' if g == w else f' want {w}') for x, g, w in got)


def main():
    names = sys.argv[1:] or [*CELLS, 'still']
    assert set(names) <= {*CELLS, 'still'}, names
    if not k.fuse_ok():
        print('NOTRUN: K193 kind errnos need FUSE')
        return 0
    os.umask(0)
    failed, cl = [], m.Cluster('root', hooks=tuple({c[1] for c in CELLS.values()}))
    try:
        for name in names:
            try:
                ok, detail = still(cl) if name == 'still' else run(cl, name)
            except Exception as e:  # a held or half-done call must not reach the next cell
                traceback.print_exc()
                print(f'K193 cell {name} ERROR {e}', flush=True)
                failed.append(name)
                break
            print(f'K193 cell {name} {"PASS" if ok else "FAIL"} {detail}', flush=True)
            if not ok:
                failed.append(name)
        else:
            k.assert_replicas_identical(cl.c)
            print('K193 replicas identical', flush=True)
    except BaseException:
        failed.append('run')
        raise
    finally:
        cl.close(keep=bool(failed))
    print(f'K193 kind errnos: {len(names)} cells, failed {failed} {"FAIL" if failed else "PASS"}')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
