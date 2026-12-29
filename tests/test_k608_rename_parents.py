#!/usr/bin/env python3
"""K608: after rename() the parent directories show the change on the renaming mount and on a second mount.

Cases: rename in one directory, into another directory, over an existing name. For each parent, stat() and fstat()
show a newer mtime and ctime, opendir()/readdir() show the new names, and the .efs/stats entry (which replaced
.stats) counts the files and bytes the directory now holds. The second mount sees the same.
Needs efsd, efs-mgmt and efs-fuse. Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

# name: (files before, source, destination, {parent: {name: size}} after)
CASES = {
    'same': ({'same-a/f': 10}, 'same-a/f', 'same-a/g', {'same-a': {'g': 10}}),
    'other': ({'other-a/f': 20, 'other-b/keep': 3}, 'other-a/f', 'other-b/f',
              {'other-a': {}, 'other-b': {'f': 20, 'keep': 3}}),
    'over': ({'over-a/f': 30, 'over-a/g': 7}, 'over-a/f', 'over-a/g', {'over-a': {'g': 30}}),
}
red = []


def check(what, ok, seen):
    print(f'{"PASS" if ok else "FAIL"} {what}: {seen}', flush=True)
    if not ok:
        red.append(what)


def times(st):
    return st.st_mtime_ns, st.st_ctime_ns


def stats(d, want):
    """(files, bytes) of d/.efs/stats once its catalog shows want, or what it last said."""
    end, seen = time.monotonic() + 60 * k.SLOW, None
    while time.monotonic() < end:
        r = subprocess.run([sys.executable, str(d / '.efs' / 'stats'), '--json'], cwd='/', capture_output=True,
                           text=True, timeout=60 * k.SLOW, **k.NO_COPY)
        if r.returncode == 0:
            s = json.loads(r.stdout)['stats']
            seen = (s['imm_files'], s['imm_bytes'])
            if seen == want:
                break
        else:
            seen = (r.returncode, r.stderr.strip()[-200:])
        time.sleep(0.25)
    return seen


def main():
    if not k.fuse_ok():
        print('NOTRUN: no /dev/fuse, fusermount3 or efs-fuse')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k608-')).resolve()
    env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = k.run_transport(env)
    env['EFS_QUERY_REFRESH_MS'] = '500'  # the default 60 s catalog refresh would be the whole run time
    k.EFSD = k.root / 'efsd'
    c = k.Cluster(work, 'k608', (1, 2, 3), env)
    fds, done = {}, False
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_members([1, 2, 3], 3)
        a, b = k.Mount(c, 1, 'a').path, k.Mount(c, 2, 'b').path
        parents = {p: names for *_, after in CASES.values() for p, names in after.items()}
        for p in parents:
            (a / p).mkdir()
        for files, *_ in CASES.values():
            for f, size in files.items():
                (a / f).write_bytes(b'x' * size)
        before = {}
        for p in parents:
            fds[p] = os.open(a / p, os.O_RDONLY | os.O_DIRECTORY)
            before[p] = times(os.stat(a / p))
            os.listdir(b / p)
            os.stat(b / p)
        time.sleep(1.06)  # past one second, as tests/posix dir_times_rename waits
        for _, src, dst, _ in CASES.values():
            os.rename(a / src, a / dst)
        for p, names in parents.items():
            now = times(os.stat(a / p))
            check(f'{p} stat', now[0] > before[p][0] and now[1] > before[p][1], f'{before[p]} -> {now}')
            held = times(os.fstat(fds[p]))
            check(f'{p} fstat', held == now, held)
            listed = sorted(os.listdir(a / p))
            check(f'{p} readdir', listed == sorted(names), listed)
            peer = (times(os.stat(b / p)), sorted(os.listdir(b / p)))
            fd = os.open(b / p, os.O_RDONLY | os.O_DIRECTORY)
            peer_held = times(os.fstat(fd))
            os.close(fd)
            check(f'{p} second mount', peer == (now, listed) and peer_held == now, (peer, peer_held))
        for p, names in parents.items():
            want = (len(names), sum(names.values()))
            for label, root in (('stats', a), ('second mount stats', b)):
                seen = stats(root / p, want)
                check(f'{p} {label}', seen == want, seen)
        done = not red
    finally:
        for fd in fds.values():
            os.close(fd)
        c.stop_all()
        if done:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print('kept', work)
    print(f'K608 rename parents: {"FAIL " + ", ".join(red) if red else "PASS"}')
    return 1 if red else 0


if __name__ == '__main__':
    sys.exit(main())
