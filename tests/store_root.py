"""Where test daemons keep their backing stores (AGENTS.md, "EFS backing storage").

EFS_STORE_ROOT names the run's directory on the host's data volume: /data1/efs/runs/<run>, or /data1/NN on a
numbered slot. There is no fallback. Work directories and the tests' logs stay under TMPDIR; so do FUSE mount points,
except that a TMPDIR inside a run directory mounts under /data1/efs/mounts (mount_path).
"""
import atexit, os, re, shutil, sys, tempfile
from pathlib import Path

DESIGNATED = re.compile(r'/data1/(efs/runs/[^/]+|\d\d)(/|$)')


def mount_path(path):
    """Where a mount point that would be PATH goes (AGENTS.md "EFS client mount points"):
    /data1/efs/runs/<run>/X -> /data1/efs/mounts/<run>/X; anywhere else, PATH."""
    root = os.environ.get('EFS_MOUNT_ROOT')   # D117: a fcstor host mounts under /tmp/efs/mounts/<run>
    slot = re.match(r'/data1/\d\d/(.+)$', str(path))
    if root and slot:
        return Path(root.rstrip('/')) / slot.group(1)
    return Path(re.sub(r'^/data1/efs/runs/', '/data1/efs/mounts/', str(path)))


def live_path(path):
    """Under /data1/efs but in no run directory: the live cluster's and the host's own paths."""
    real = os.path.realpath(path)
    return (real + '/').startswith('/data1/efs/') and not DESIGNATED.match(real)


def refusal(path, mounts=None):
    """Why `path` may not hold a daemon store, or None. `mounts` is /proc/mounts text."""
    real = os.path.realpath(path)
    if not DESIGNATED.match(real):
        return f'{real} is not under /data1/efs/runs/<run> or /data1/NN'
    point, fstype = '', ''
    for line in (Path('/proc/mounts').read_text() if mounts is None else mounts).splitlines():
        field = line.split()
        if len(field) > 2:
            p = field[1].replace('\\040', ' ')
            if len(p) >= len(point) and (real + '/').startswith(p.rstrip('/') + '/'):
                point, fstype = p, field[2]
    if not (point + '/').startswith('/data1/'):
        return f'{real}: the data volume is not mounted (it is on the file system at {point or "?"})'
    if fstype in ('tmpfs', 'ramfs') or fstype.startswith('nfs'):
        return f'{real} is on {fstype}'
    return None


def store_root():
    """EFS_STORE_ROOT, checked. Call before starting a daemon."""
    path = os.environ.get('EFS_STORE_ROOT')
    if not path:
        raise RuntimeError('EFS_STORE_ROOT is not set: set it to an existing writable run directory on the data '
                           'volume, /data1/efs/runs/<run> or /data1/NN, before starting test daemons')
    why = refusal(path)
    if not why and not (os.path.isdir(path) and os.access(path, os.W_OK | os.X_OK)):
        why = f'{os.path.realpath(path)} is not an existing writable directory'
    if why:
        raise RuntimeError(f'EFS_STORE_ROOT={path}: {why}')
    return os.path.realpath(path)


def store_dir(link):
    """A new directory under the store root, also reachable as `link` (in the test's work directory).
    It is removed at exit if the test removed `link` with its work directory; otherwise both are kept and the store's
    path is printed, so whoever cleans up removes it by name (a killed test prints nothing)."""
    d = Path(tempfile.mkdtemp(prefix=link.name + '-', dir=store_root()))
    link.symlink_to(d)
    atexit.register(lambda: print(f'kept store {d}', file=sys.stderr, flush=True) if os.path.lexists(link)
                    else shutil.rmtree(d, ignore_errors=True))
    return d
