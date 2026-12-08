#!/usr/bin/env python3
"""workload.py PATH TRACE: the K190 stream (scripts/evidence/k190/stream_rate.py 1024 16 128) on a mounted file.

Pass "extend" writes a new 1 GiB file in 128 KiB write() calls with fsync() every 16 MiB and at the end; pass
"rewrite" then overwrites it in place with other bytes the same way. Every write(), fsync() and close() is appended
to TRACE as "A pass op t0 t1" (CLOCK_MONOTONIC us, the clock of the client probe). Prints one JSON line.
"""
import hashlib
import json
import os
import struct
import sys
import time

STEP, MIB, EVERY = 128 * 1024, 1024, 16


def now():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000


def main():
    path, trace = sys.argv[1], sys.argv[2]
    base = bytearray(os.urandom(STEP))
    blocks = MIB << 20
    blocks //= STEP
    out = {}
    for salt, name in enumerate(('extend', 'rewrite')):
        calls, sha = [], hashlib.sha256()

        def call(op, fn, *a):
            t = now()
            r = fn(*a)
            calls.append('A %s %s %d %d\n' % (name, op, t, now()))
            return r

        t0 = now()
        fd = os.open(path, os.O_WRONLY | (0 if salt else os.O_CREAT | os.O_EXCL), 0o644)
        for i in range(blocks):
            for off in range(0, STEP, 4096):  # every 4 KiB differs from every other
                base[off:off + 8] = struct.pack('<Q', i * STEP + off + salt * (1 << 50))
            data = bytes(base)
            sha.update(data)
            assert call('write', os.write, fd, data) == STEP, 'short write'
            if (i + 1) * STEP % (EVERY << 20) == 0:
                call('fsync', os.fsync, fd)
        call('close', os.close, fd)
        t1 = now()
        with open(trace, 'a') as f:
            f.write('M %s %d %d\n' % (name, t0, t1) + ''.join(calls))
        got = hashlib.sha256()
        with open(path, 'rb') as f:
            for data in iter(lambda: f.read(1 << 20), b''):
                got.update(data)
        assert got.digest() == sha.digest() and os.stat(path).st_size == MIB << 20, name + ': wrong read-back'
        ms = sorted((int(c.split()[4]) - int(c.split()[3])) / 1000 for c in calls if c.split()[2] == 'fsync')
        out[name] = dict(seconds=round((t1 - t0) / 1e6, 3), mib_s=round(MIB * 1e6 / (t1 - t0), 1),
                         fsync_p50_ms=round(ms[len(ms) // 2], 1), fsyncs=len(ms))
        time.sleep(1)
    os.unlink(path)
    print(json.dumps(out))


if __name__ == '__main__':
    main()
