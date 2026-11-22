"""Fail-closed authorization callback for an already-owned diagnostic fixture.

Use with run_suite(allow_continue=DiagnosticLease(root, frozen_manifest)).
Does not create/stop services or prove cgroup ownership; launcher must do that.
"""
import json
import math
import os
from pathlib import Path
import re
import stat
import time


def _pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('duplicate JSON key')
        value[key] = item
    return value


def _bad_constant(value):
    raise ValueError('non-finite JSON constant')


def _read(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError('not a bounded regular file')
        data = os.read(fd, limit + 1)
        if len(data) > limit:
            raise ValueError('oversize')
        return json.loads(data, object_pairs_hook=_pairs, parse_constant=_bad_constant)
    finally:
        os.close(fd)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


class DiagnosticLease:
    """Pin the complete manifest and refuse changed, drained or expired runs.

    Bounded local regular-file reads only. Filesystem latency is not a hard
    real-time guarantee; cgroup/runtime limits remain the launcher's concern.
    """
    def __init__(self, root, manifest, clock=time.time):
        self.root = Path(root)
        if (not self.root.is_absolute()
                or manifest.get('remote_root') != str(self.root)
                or not isinstance(manifest.get('identity'), str)
                or not manifest['identity'].startswith('mac-continuous-diagnostic-')
                or any(not isinstance(manifest.get(k), str)
                       or not re.fullmatch('[0-9a-f]{40}', manifest[k])
                       for k in ('source', 'harness_source'))
                or type(manifest.get('guards', {}).get('lease_seconds')) is not int
                or manifest['guards']['lease_seconds'] != 90):
            raise ValueError('invalid diagnostic manifest identity or lease guard')
        self.expected = _canonical(manifest)
        if len(self.expected.encode()) > 65536:
            raise ValueError('manifest too large')
        self.clock = clock

    def __call__(self):
        try:
            if (self.root / 'drain.request').exists():
                return False
            if _canonical(_read(self.root / 'run.json', 65536)) != self.expected:
                return False
            lease = _read(self.root / 'lease.json', 1024)
            if not isinstance(lease, dict) or set(lease) != {'allow_write', 'valid_until'}:
                return False
            until = lease['valid_until']
            now = self.clock()
            return (lease['allow_write'] is True
                    and type(until) in (int, float) and math.isfinite(until)
                    and type(now) in (int, float) and math.isfinite(now)
                    and now < until <= now + 90)
        except (OSError, ValueError, TypeError, OverflowError, RecursionError):
            return False
