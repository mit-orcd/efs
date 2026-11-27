#!/usr/bin/env python3
"""After a rename on mount A, are the file's bytes what the completed operations say? Product efsd and efs-fuse with no
settings beyond TCP, 3 members on loopback. Final bytes are read through mount C, started after A and B are unmounted.
Prints `R3B {json}` per case and a verdict; exit 1 if any case's bytes are wrong. Run from a built tree's root (on nuc
through ports.py). The `cap` case is not a default setting: a third mount with EFS_CLIENT_META_MB=16 writes and renames
R3_CAP_FILES files, one per directory (so they spread over many staging tabs), so the staging evictor runs, and fails
if it dropped nothing."""
import json, os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, os.getcwd() + '/tests')
import k33_daemons as k  # noqa: E402

N = 8192


def one_byte_after_truncate(a, b, renamed, writer):
    """rename on A (or not); truncate to 5000 on B; 1-byte write on A. Expected: B's truncate stands."""
    name = f'd/{writer}-{int(renamed)}'
    src = name + '.src' if renamed else name
    fill = b'A' if writer == 'a' else b'B'
    ((a if writer == 'a' else b).path / src).write_bytes(fill * N)
    if renamed:
        os.rename(a.path / src, a.path / name)
    else:
        os.stat(a.path / name)
    os.truncate(b.path / name, 5000)
    assert os.stat(b.path / name).st_size == 5000, 'B did not see its own truncate'
    # renamed_only does nothing on A between B's truncate and the open: the bare sequence
    seen = {'A_size_after_truncate': os.stat(a.path / name).st_size} if writer == 'a' or not renamed else {}
    fd = os.open(a.path / name, os.O_WRONLY)
    os.pwrite(fd, b'W', 0)
    os.close(fd)
    return name, b'W' + fill * 4999, seen


def unflushed(a, over):
    """A writes, renames with the descriptor open and nothing flushed, writes on, closes: every byte must arrive."""
    name = f'd/unflushed-{int(over)}'
    if over:
        (a.path / name).write_bytes(b'T' * 100)
    fd = os.open(a.path / (name + '.src'), os.O_CREAT | os.O_WRONLY, 0o644)
    os.write(fd, b'A' * N)
    os.rename(a.path / (name + '.src'), a.path / name)
    os.write(fd, b'Z' * 100)
    os.close(fd)
    return name, b'A' * N + b'Z' * 100, {}


def main():
    k.EFSD = k.root / 'efsd'  # the product daemon, not the fault build
    assert k.fuse_ok()
    keep = Path(os.environ['KEEP']); keep.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='efs-r3b-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_', 'EFS_CLIENT_'))}
    env.update(EFS_TRANSPORT='tcp')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    bad = 0
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'ma'), k.Mount(c, 2, 'mb')
        (a.path / 'd').mkdir()
        expect = {}  # case -> [(path, bytes)], extra
        for case, fn in (('renamed_only', lambda: one_byte_after_truncate(a, b, True, 'b')),
                         ('wrote_then_renamed', lambda: one_byte_after_truncate(a, b, True, 'a')),
                         ('never_renamed', lambda: one_byte_after_truncate(a, b, False, 'b')),
                         ('unflushed_renamed', lambda: unflushed(a, False)),
                         ('unflushed_renamed_over', lambda: unflushed(a, True))):
            name, data, extra = fn()
            expect[case] = ([(name, data)], extra)
        cap = k.Mount(c, 1, 'mcap', env=dict(c.env, EFS_CLIENT_META_MB='16', EFS_STAGE_DBG='1'))
        files = []
        for i in range(int(os.environ.get('R3_CAP_FILES', '800'))):
            name, data = f'd/cap-{i}/f', (b'%d.' % i) * 200
            (cap.path / f'd/cap-{i}').mkdir()
            (cap.path / (name + '.src')).write_bytes(data)
            os.rename(cap.path / (name + '.src'), cap.path / name)
            files.append((name, data))
        seen_ok = sum((cap.path / n).read_bytes() == d for n, d in files)
        cap.log.flush(); shutil.copy(cap.logp, keep / cap.logp.name)
        evicted = sum(int(x) for x in re.findall(r'stage-evict: pass cand=\d+ evicted=(\d+)', cap.text()))
        tabs = sum(int(x) for x in re.findall(r'stage-evict: tabs .* dropped=(\d+)', cap.text()))
        expect['cap'] = (files, {'rows_evicted': evicted, 'tabs_dropped': tabs, 'read_ok_on_the_renaming_mount': seen_ok})
        for m in (a, b, cap):
            m.log.flush(); shutil.copy(m.logp, keep / m.logp.name)
            m.close()
        cm = k.Mount(c, 3, 'mc')
        for case, (want, extra) in expect.items():
            wrong = []
            for name, data in want:
                got = (cm.path / name).read_bytes()
                size = os.stat(cm.path / name).st_size
                if got != data or size != len(data):
                    at = next((i for i, (x, y) in enumerate(zip(got, data)) if x != y), min(len(got), len(data)))
                    wrong.append({'path': name, 'size': size, 'want_size': len(data), 'first_difference': at,
                                  'zeros_from_5000': got[5000:].count(0)})
            ok = not wrong
            if case == 'cap':
                ok = ok and evicted + tabs > 0 and seen_ok == len(want)
            bad += not ok
            one = {'size': os.stat(cm.path / want[0][0]).st_size, 'want_size': len(want[0][1])} if len(want) == 1 else {}
            print('R3B ' + json.dumps({'case': case, 'ok': ok, 'files': len(want), **one, 'wrong': len(wrong),
                                       'first_wrong': wrong[:1], **extra}), flush=True)
        shutil.copy(cm.logp, keep / cm.logp.name)
    finally:
        logs = [m.logp for m in c.mounts]
        c.stop_all()
        for p in logs:
            if p.exists(): shutil.copy(p, keep / p.name)
        subprocess.run([os.path.expanduser('~/bin/edelete'), '--force', '--delete', str(work)], stdout=subprocess.DEVNULL)
    print('R3B verdict', 'FAIL' if bad else 'PASS', bad, 'of 6 cases wrong', flush=True)
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
