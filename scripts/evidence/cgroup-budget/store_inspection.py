"""Bounded allocated-block inspection, never traversing child mounts."""
import ctypes
import errno
import platform
import json
import os
import stat
import sys
import re
from pathlib import Path
import subprocess
import time


def mounted_children(path, text):
    """Parse mountinfo without statting a possibly unavailable FUSE root."""
    result = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 10 or ' - ' not in line:
            raise ValueError('malformed mountinfo')
        mount = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), fields[4])
        if mount == str(path):
            raise ValueError('inspection root is mounted')
        if mount.startswith(str(path).rstrip('/') + '/'):
            result.append(mount)
    return sorted(set(result))


class OpenHow(ctypes.Structure):
    _fields_ = [('flags', ctypes.c_uint64), ('mode', ctypes.c_uint64),
                ('resolve', ctypes.c_uint64)]


_libc = ctypes.CDLL(None, use_errno=True)


def open_local_entry(parent, name):
    """Pin an entry without crossing a mount or following a final symlink.

    This evidence collector requires Linux openat2. Unsupported kernels fail
    closed; there is no stat-first fallback into a possibly stalled FUSE mount.
    """
    if sys.platform != 'linux' or platform.machine() not in ('x86_64', 'aarch64'):
        raise OSError(errno.ENOSYS, 'openat2 collector requires Linux x86_64/aarch64')
    how = OpenHow(os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, 0, 0x01 | 0x08)
    # RESOLVE_NO_XDEV | RESOLVE_BENEATH; these architectures use syscall 437.
    fd = _libc.syscall(437, parent, os.fsencode(name), ctypes.byref(how), ctypes.sizeof(how))
    if fd < 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), name)
    return fd


def allocated_bytes(root, excluded=(), removals=None):
    """Count local blocks through pinned descriptors, independent of mount churn.

    The historical excluded list is not an authority: an unmounted directory
    must be counted. openat2 refuses every current child mount, including bind
    mounts on the same device, before getattr/open can enter that filesystem.
    """
    if removals is None: removals = {"count": 0, "examples": []}
    def removed(path):
        removals["count"] += 1
        if len(removals["examples"]) < 32: removals["examples"].append(path)
    seen = set()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    def visit(fd, path):
        row = os.fstat(fd)
        key = (row.st_dev, row.st_ino)
        if key in seen: return 0
        seen.add(key)
        total = row.st_blocks * 512
        with os.scandir(fd) as entries:
            for entry in entries:
                name = path + '/' + entry.name
                try: pinned = open_local_entry(fd, entry.name)
                except FileNotFoundError:
                    removed(name); continue
                except OSError as error:
                    if error.errno == errno.EXDEV: continue  # kernel refused a mount crossing
                    raise
                try:
                    row = os.fstat(pinned)
                    if stat.S_ISDIR(row.st_mode):
                        # '.' resolves from the pinned local inode, not its path.
                        child = os.open('.', flags, dir_fd=pinned)
                        try: total += visit(child, name)
                        finally: os.close(child)
                    else:
                        key = (row.st_dev, row.st_ino)
                        if key not in seen:
                            seen.add(key); total += row.st_blocks * 512
                finally: os.close(pinned)
        return total
    fd = os.open(root, flags)
    try: return visit(fd, str(root).rstrip('/'))
    finally: os.close(fd)


def inspect_store(path, run=subprocess.run, clock=time.monotonic,
                  mount_reader=lambda: Path('/proc/self/mountinfo').read_text()):
    deadline = clock() + 4
    attempts = []
    for _ in range(3):
        remaining = deadline - clock()
        if remaining <= 0:
            raise TimeoutError('store inspection deadline')
        mounts = mounted_children(path, mount_reader())
        # The worker's kernel-enforced no-crossing rule handles mount changes.
        # The inventory is retained for diagnosis, not as a race-prone allowlist.
        remaining = deadline - clock()
        if remaining <= 0:
            raise TimeoutError('store inspection deadline')
        args = [sys.executable, str(Path(__file__).resolve()), '--walk', str(path)] + mounts
        p = run(args, capture_output=True,
                text=True, timeout=remaining, env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'})
        attempts.append({'rc': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr,
                         'excluded_mounts': mounts})
        if p.returncode == 0:
            fields = p.stdout.rstrip('\n').split('\t')
            if len(fields) != 2 or fields[1] != str(path) or not fields[0].isdigit():
                return {'ok': False, 'attempts': attempts}
            return {'ok': True, 'bytes': int(fields[0]), 'attempts': attempts}
        errors = p.stderr.splitlines()
        prefix = "inspection: cannot access '" + str(path) + '/'
        suffix = "': No such file or directory"
        if p.returncode != 1 or not errors or not all(
                line.startswith(prefix) and line.endswith(suffix) and
                '/../' not in line[len("inspection: cannot access '"):-len(suffix)]
                for line in errors):
            break
    return {'ok': False, 'attempts': attempts}

def inspect_stores(paths, run=subprocess.run, clock=time.monotonic,
                   mount_reader=lambda: Path('/proc/self/mountinfo').read_text()):
    """Run the same independent pinned walks in one bounded worker process."""
    paths=list(map(str,paths))
    if not 1<=len(paths)<=8 or len(set(paths))!=len(paths):raise ValueError('batch path bound')
    deadline=clock()+4
    mounts={path:mounted_children(path,mount_reader()) for path in paths}
    remaining=deadline-clock()
    if remaining<=0:raise TimeoutError('store inspection deadline')
    p=run([sys.executable,str(Path(__file__).resolve()),'--walk-many',*paths],
          capture_output=True,text=True,timeout=remaining,env={'LC_ALL':'C','PATH':'/usr/bin:/bin'})
    if clock()>=deadline:raise TimeoutError('store inspection deadline')
    attempts=[dict(rc=p.returncode,stdout=p.stdout,stderr=p.stderr,excluded_mounts=mounts)]
    if p.returncode:return {'ok':False,'attempts':attempts}
    try:counts=json.loads(p.stdout)
    except ValueError:return {'ok':False,'attempts':attempts}
    if type(counts) is not dict or set(counts)!=set(paths) or not all(type(n) is int and n>=0 for n in counts.values()):
        return {'ok':False,'attempts':attempts}
    return {'ok':True,'bytes':counts,'attempts':attempts}


def walk_many(paths):
    if not 1<=len(paths)<=8 or len(set(paths))!=len(paths):raise ValueError('batch path bound')
    counts={};removed={}
    for path in paths:
        mounted_children(path,Path('/proc/self/mountinfo').read_text())
        removals={'count':0,'examples':[]}
        counts[path]=allocated_bytes(path,removals=removals)
        if removals['count']:removed[path]=removals
    if removed:print(json.dumps({'removed_before_stat_or_open':removed}),file=sys.stderr)
    return counts

if __name__ == '__main__':
    if len(sys.argv)>=3 and sys.argv[1]=='--walk-many':
        print(json.dumps(walk_many(sys.argv[2:])));raise SystemExit(0)
    assert len(sys.argv) >= 3 and sys.argv[1] == '--walk'
    try:
        removals = {'count': 0, 'examples': []}
        count = allocated_bytes(sys.argv[2], sys.argv[3:], removals)
        print(str(count) + '\t' + sys.argv[2])
        if removals['count']: print(json.dumps({'removed_before_stat_or_open': removals}), file=sys.stderr)
    except FileNotFoundError as e:
        # dirfd operations report a relative filename. Preserve a safe owned
        # path only for the caller's whole-walk retry; never accept its subtotal.
        name = str(e.filename)
        if not name.startswith('/'):
            name = sys.argv[2].rstrip('/') + '/' + name
        print("inspection: cannot access '" + name + "': No such file or directory", file=sys.stderr)
        sys.exit(1)
