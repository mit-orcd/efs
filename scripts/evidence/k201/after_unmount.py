"""K201: what `read()` returns after a full mount is unmounted (ior shape).

Run once from the root of a THROWAWAY copy of a built tree: it edits that copy's scripts/evidence/ior/ior_scaling.py.
Then run scripts/evidence/k201/ior.sh on that copy. After the writing mounts are stopped, the tool waits for
their efs-fuse processes to exit, mounts fresh, and reads every range their logs name as force-discard that lies below
the file's size. Result: the `AFTER-UNMOUNT` lines and after-unmount.log in the run's output directory.
"""
from pathlib import Path
p = Path('scripts/evidence/ior/ior_scaling.py')
s = p.read_text()
fn = '''def after_unmount(cell):
    # fusermount3 -uz returns first; the discard runs on until the client exits
    for pid in sh(['pgrep', '-f', f'efs-fuse .*{cell.work}/']).stdout.split():
        rc = sh(['tail', f'--pid={pid}', '-f', '/dev/null'], timeout=90).returncode
        print('AFTER-UNMOUNT writer', pid, 'gone rc', rc, flush=True)
    fresh = cell.work / 'mnt-after'
    one = copy.copy(cell)
    one.mnts = [fresh]
    one.mount()
    try:
        rows = []
        for path in sorted(fresh.glob('ior*/easy/*')):
            st = os.stat(path)
            want = {}
            for lg in cell.work.glob('efs-fuse-mnt*.log'):
                for m in re.finditer(r'force-discard ino=(\\d+) ci=(\\d+) off=(\\d+) len=(\\d+) cause=', lg.read_text(errors='replace')):
                    ino, ci, off, n = map(int, m.groups())
                    if ino == st.st_ino:
                        want[(ci * 131072 + off, n)] = 1
            row = {'file': path.parent.parent.name, 'size': st.st_size, 'blocks_512': st.st_blocks, 'discarded': len(want),
                   'below_size': 0, 'zeros': 0, 'other_bytes': 0, 'short': 0, 'errno': {}, 'first': None}
            fd = os.open(path, os.O_RDONLY)
            try:
                for off, n in sorted(want):
                    if off >= st.st_size:
                        continue
                    row['below_size'] += 1
                    n = min(n, st.st_size - off)
                    try:
                        b = os.pread(fd, n, off)
                    except OSError as e:
                        row['errno'][str(e.errno)] = row['errno'].get(str(e.errno), 0) + 1
                        continue
                    kind = 'short' if len(b) != n else 'zeros' if b.count(0) == n else 'other_bytes'
                    row[kind] += 1
                    if row['first'] is None:
                        row['first'] = {'offset': off, 'asked': n, 'got': len(b), 'head': b[:16].hex()}
            finally:
                os.close(fd)
            rows.append(row)
        for row in rows:
            print('AFTER-UNMOUNT', json.dumps(row), flush=True)
        (cell.work / 'after-unmount.log').write_text(json.dumps(rows, indent=1))
        logged = {m.group(1) for lg in cell.work.glob('efs-fuse-mnt*.log')
                  for m in re.finditer(r'force-discard ino=(\\d+) ', lg.read_text(errors='replace'))}
        matched = sum(1 for row in rows if row['discarded'])
        assert matched == len(logged), f'inode mapping failed: {len(logged)} inodes discarded, {matched} files matched'
    finally:
        one.unmount()


def finish_run(cell, res, mon, seen, rundir, keep):'''
a = 'def finish_run(cell, res, mon, seen, rundir, keep):'
b = "        res['unmount_rc'] = attempt('unmount', cell.unmount, 124)\n"
assert s.count(a) == 1 and s.count(b) == 1
s = s.replace(a, fn).replace(b, b + "        attempt('after-unmount read', lambda: after_unmount(cell))\n")
p.write_text(s)
