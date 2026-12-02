"""Bounded allocated store measurement while obsolete query generations retire."""
import json
import os
import stat
import subprocess
import sys
import time


_BUDGET_SECONDS = 20

# This guard is also shipped as source inside remote Python stdin by monitor.py
# and distributed_profile.py. Keep its worker self-contained: a sibling import
# or __file__ dependency would fail in those existing deployment paths.
# Descriptor traversal follows cgroup-budget/store_inspection.py; initial
# absence confirmation follows k170-linux/disk_measure.py. Unlike that scanner,
# retain the metadata pin when opening a directory, never reopen its old name.
_WALKER = r'''
import errno,json,os,stat,sys

def open_metadata(parent, name):
    if sys.platform != 'linux' or not hasattr(os, 'O_PATH'):
        raise OSError(errno.ENOSYS, 'allocated store scanner requires Linux O_PATH')
    return os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent)

def allocated_bytes(root):
    observed = {}
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    def identity(row): return row.st_dev, row.st_ino
    def charge(row):
        if not hasattr(row, 'st_blocks') or row.st_blocks < 0:
            raise RuntimeError('allocated block count unavailable or invalid')
        key = identity(row)
        blocks = row.st_blocks * 512
        previous = observed.get(key, 0)
        observed[key] = max(previous, blocks)
        # Closed pins allow inode reuse. A set would miss a larger replacement;
        # retain the maximum allocation per key, never a smaller observation.
        return max(0, blocks - previous)
    def pin(parent, name):
        # Only a listed entry's initial lookup may confirm absence. Directory
        # opens/listing, root changes, and all other errors invalidate the walk.
        for attempt in range(2):
            try: return open_metadata(parent, name)
            except FileNotFoundError:
                if os.fstat(parent).st_nlink == 0:
                    raise RuntimeError('store scan parent was unlinked')
        return None
    def visit(fd):
        row = os.fstat(fd)
        own = charge(row)
        total = own
        with os.scandir(fd) as entries:
            names = [entry.name for entry in entries]
        for name in names:
            pinned = pin(fd, name)
            if pinned is None: continue
            try:
                child = os.fstat(pinned)
                if stat.S_ISDIR(child.st_mode):
                    # '.' is relative to the pinned inode, including after a
                    # concurrent rename. Its old parent/name is never reopened.
                    directory = os.open('.', flags, dir_fd=pinned)
                    try:
                        if identity(os.fstat(directory)) != identity(child):
                            raise RuntimeError('store directory pin changed')
                        total += visit(directory)
                    finally: os.close(directory)
                else:
                    blocks = charge(child)  # symlink inode, never its target
                    total += blocks
            finally: os.close(pinned)
        return total
    fd = os.open(root, flags)
    try:
        before = os.fstat(fd)
        probe = open_metadata(fd, '.')  # unsupported O_PATH must refuse even an empty tree
        os.close(probe)
        count = visit(fd)
        after = os.lstat(root)
        if not stat.S_ISDIR(after.st_mode) or identity(after) != identity(before):
            raise RuntimeError('store usage root changed')
        return count
    finally: os.close(fd)
'''


def _directory_identity(root):
    row = os.lstat(root)
    if not stat.S_ISDIR(row.st_mode):
        raise RuntimeError('store usage root is not a directory: ' + root)
    return row.st_dev, row.st_ino


def store_bytes(root, runner=subprocess.run, *, clock=time.monotonic):
    """Measure a fresh descriptor walk; never use a failed walk's subtotal.

    Count allocated blocks, deduplicate stable hardlinks and never follow symlinks,
    matching du -sk on a stable tree (including final KiB rounding). Under churn
    keep each inode key's maximum observed allocation and always visit pinned
    directories, including reused keys: conservative observation, not a snapshot. A twice-absent listed leaf
    in a still-linked directory is no longer in the measured namespace. Pin
    directories before traversal so retirement/rename cannot redirect a reopen.
    No cache exclusion, cap, lease or caller policy change. Linux O_PATH is
    required; unsupported kernels/platforms and unknown errors fail closed.
    """
    root = os.path.abspath(os.fspath(root))
    deadline = clock() + _BUDGET_SECONDS
    identity = _directory_identity(root)
    remaining = deadline - clock()
    if remaining <= 0: raise RuntimeError('store usage inspection exceeded 20 seconds')
    # One fresh traversal, bounded by the original per-walk ten-second limit.
    # No extra retry/time budget is introduced by the new traversal algorithm.
    worker = _WALKER + "\nprint(json.dumps({'root':sys.argv[1], 'bytes':allocated_bytes(sys.argv[1])}))\n"
    result = runner([sys.executable, '-c', worker, root], capture_output=True,
                    text=True, timeout=min(10, remaining), env=dict(os.environ, LC_ALL='C'))
    if _directory_identity(root) != identity:
        raise RuntimeError('store usage root changed: ' + root)
    if clock() >= deadline: raise RuntimeError('store usage inspection exceeded 20 seconds')
    if result.returncode or result.stderr:
        raise RuntimeError('store usage inspection failed: ' + result.stderr[-300:])
    try: value = json.loads(result.stdout)
    except (ValueError, TypeError) as error:
        raise RuntimeError('invalid store usage result') from error
    if (type(value) is not dict or set(value) != {'root', 'bytes'} or value['root'] != root
            or type(value['bytes']) is not int or value['bytes'] < 0):
        raise RuntimeError('invalid store usage result')
    return ((value['bytes'] + 1023) // 1024) * 1024
