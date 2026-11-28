#!/usr/bin/env python3
"""tests/test_k122_late_report.py with the background REPORT forced to own the first copy: the first write made while
the hold is armed returns only once node 3 holds a REPORT, so close() has not started. The product and the test's
checks are unchanged. Exits 3 when no REPORT came within 1 s (the PUT had not landed 10 ms after the write; run
again): the run then continued as a natural one. Evidence only.

usage, from the root of a built tree: python3 <path>/k122_forced.py [mode]"""
import os, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k122_late_report as t  # noqa: E402  (reads its mode from argv)

box = {}


class Cluster(k.Cluster):
    def __init__(self, work, *a, **kw):
        super().__init__(work, *a, **kw)
        box.update(c=self, work=work)


def layout(work):
    box['layout'] = real_layout(work)
    return box['layout']


class Os:
    def __getattr__(self, name):
        return getattr(os, name)

    def pwrite(self, fd, data, off):
        n = os.pwrite(fd, data, off)
        if 'forced' not in box and (box['work'] / 'hold').exists():
            line = 'EFS_FAULT_HOLD_REQUEST_FILE holds type=%d' % box['layout']['report']
            end = time.monotonic() + 1
            while line not in box['c'].last_run(3) and time.monotonic() < end:
                time.sleep(0.005)
            box['forced'] = line in box['c'].last_run(3)
            print('forced: node 3 holds a REPORT before close()' if box['forced'] else 'order not forced', flush=True)
        return n


real_layout, k.Cluster, t.layout, t.os = t.layout, Cluster, layout, Os()
began = time.monotonic()
try:
    rc = t.main()
finally:
    print(f'forced run: {time.monotonic() - began:.1f} s', flush=True)
sys.exit(rc if box.get('forced') else 3)
