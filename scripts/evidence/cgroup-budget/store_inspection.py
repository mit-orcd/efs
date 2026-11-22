"""Bounded du rescan when this fixture removes a file during inspection."""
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


def du_literal(path):
    # GNU du exclusions are fnmatch patterns; do not turn fixture names into globs.
    return ''.join({'*': '[*]', '?': '[?]', '[': '[[]', '\\': '[\\]'}.get(c, c) for c in path)


def inspect_store(path, run=subprocess.run, clock=time.monotonic,
                  mount_reader=lambda: Path('/proc/self/mountinfo').read_text()):
    deadline = clock() + 4
    attempts = []
    for _ in range(3):
        remaining = deadline - clock()
        if remaining <= 0:
            raise TimeoutError('store inspection deadline')
        mounts = mounted_children(path, mount_reader())
        # -x still stats mount roots before checking their device. Exclude them
        # before that stat; physical backing stores elsewhere remain counted.
        args = ['du', '-sx', '-B1'] + ['--exclude=' + du_literal(p) for p in mounts] + [str(path)]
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
        prefix = "du: cannot access '" + str(path) + '/'
        suffix = "': No such file or directory"
        if p.returncode != 1 or not errors or not all(
                line.startswith(prefix) and line.endswith(suffix) and
                '/../' not in line[len("du: cannot access '"):-len(suffix)]
                for line in errors):
            break
    return {'ok': False, 'attempts': attempts}
