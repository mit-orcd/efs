"""Fail-closed allocated store measurement for a deleting Linux fixture."""
import os
import re
import shlex
import stat
import subprocess
import time


_WALKS = 4
_BUDGET_SECONDS = 20  # The original two walks each had a ten-second limit.
_VANISHED = re.compile(r"du: cannot (?:access|read directory) (.+): No such file or directory")


def _directory_identity(root):
    row = os.lstat(root)
    if not stat.S_ISDIR(row.st_mode):
        raise RuntimeError('store usage root is not a directory: ' + root)
    return row.st_dev, row.st_ino


def _only_vanished_descendants(root, diagnostic):
    """Unknown diagnostics are refusals, not permission to retry a count."""
    lines = diagnostic.splitlines()
    if not lines:
        return False
    for line in lines:
        match = _VANISHED.fullmatch(line)
        if not match:
            return False
        try:
            paths = shlex.split(match.group(1))
        except ValueError:
            return False
        if len(paths) != 1:
            return False
        path = os.path.abspath(paths[0])
        if path == root or os.path.commonpath((root, path)) != root:
            return False
    return True


def _complete_total(root, result):
    # GNU du --null makes a root containing spaces/newlines unambiguous. A
    # numeric prefix alone cannot prove that the measured root was ours.
    if result.stderr or result.stdout.count('\0') != 1 or not result.stdout.endswith('\0'):
        raise RuntimeError('invalid store usage result')
    number, tab, measured_root = result.stdout[:-1].partition('\t')
    if not tab or not re.fullmatch(r'[0-9]+', number) or measured_root != root:
        raise RuntimeError('invalid store usage result')
    return int(number) * 1024


def store_bytes(root, runner=subprocess.run, *, clock=time.monotonic):
    """Return only a fresh complete walk of the same existing store directory.

    Concurrent reclamation may unlink a descendant between du's enumeration
    and stat. Retry only that diagnosed race, at most four fresh walks within
    the original twenty-second worst-case budget. Discard every failed total.
    Missing/replaced roots, unknown errors and timeouts remain failures; the
    caller's fixed store thresholds and lease policy are unchanged.
    """
    root = os.path.abspath(os.fspath(root))
    deadline = clock() + _BUDGET_SECONDS
    identity = _directory_identity(root)
    environment = dict(os.environ, LC_ALL='C')
    failures = []
    for attempt in range(_WALKS):
        if _directory_identity(root) != identity:
            raise RuntimeError('store usage root changed: ' + root)
        remaining = deadline - clock()
        if remaining <= 0:
            raise RuntimeError('store usage inspection exceeded 20 seconds')
        result = runner(['du', '-sk', '--null', '--', root], capture_output=True,
                        text=True, timeout=min(10, remaining), env=environment)
        if _directory_identity(root) != identity:
            raise RuntimeError('store usage root changed: ' + root)
        if clock() >= deadline:
            raise RuntimeError('store usage inspection exceeded 20 seconds')
        if result.returncode == 0:
            return _complete_total(root, result)
        failures.append('walk %d rc=%d: %s' % (attempt + 1, result.returncode,
                                              result.stderr[-300:]))
        if result.returncode != 1 or not _only_vanished_descendants(root, result.stderr):
            raise RuntimeError('store usage inspection failed: ' + failures[-1])
    raise RuntimeError('store usage inspection failed after four fresh walks: ' +
                       '; '.join(failures))
