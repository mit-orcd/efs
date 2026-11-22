"""Bounded allocated-block inspection, never traversing child mounts."""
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


def allocated_bytes(root, excluded, removals=None):
    """Count local allocated blocks without issuing getattr on child mounts.

    Open directories relative to their parent FD without following symlinks.
    Hard links count once, matching du's physical allocated-block accounting.
    Readdir entries removed before stat/open are recorded as absent. Other
    errors refuse; this is a live allocation sample, not an atomic snapshot.
    """
    if removals is None: removals = {"count": 0, "examples": []}
    def removed(path):
        removals["count"] += 1
        if len(removals["examples"]) < 32: removals["examples"].append(path)
    seen = set()
    excluded = set(excluded)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    def visit(fd, path, device):
        row = os.fstat(fd)
        key = (row.st_dev, row.st_ino)
        if key in seen: return 0
        seen.add(key)
        total = row.st_blocks * 512
        with os.scandir(fd) as entries:
            for entry in entries:
                name = path + '/' + entry.name
                if name in excluded: continue  # before any stat/open of mount root
                try: row = os.stat(entry.name, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    removed(name); continue
                if row.st_dev != device: continue
                if stat.S_ISDIR(row.st_mode):
                    try: child = os.open(entry.name, flags, dir_fd=fd)
                    except FileNotFoundError:
                        removed(name); continue
                    try: total += visit(child, name, device)
                    finally: os.close(child)
                else:
                    key = (row.st_dev, row.st_ino)
                    if key not in seen:
                        seen.add(key); total += row.st_blocks * 512
        return total
    fd = os.open(root, flags)
    try: return visit(fd, str(root).rstrip('/'), os.fstat(fd).st_dev)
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
        # GNU du/fts can stat even excluded mount roots. The worker filters
        # names first and counts only physical backing storage.
        remaining = deadline - clock()
        if remaining <= 0:
            raise TimeoutError('store inspection deadline')
        args = [sys.executable, str(Path(__file__).resolve()), '--walk', str(path)] + mounts
        p = run(args, capture_output=True,
                text=True, timeout=remaining, env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'})
        attempts.append({'rc': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr,
                         'excluded_mounts': mounts})
        if mounted_children(path, mount_reader()) != mounts:
            # Concurrent mounting cannot produce an accepted partial inventory.
            continue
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

if __name__ == '__main__':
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
