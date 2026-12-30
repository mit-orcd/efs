#!/usr/bin/env python3
"""K271 manual TCP comparison on one reserved host. Build normal binaries first.
Give the test mount a small record limit to force pressure in a short stream.
The timing probes and limit override live only in this separate test binary.
"""
import re
import subprocess
from pathlib import Path
import os
import time
import k33_daemons as k

ids = (1, 2, 3)
work = Path(os.environ['TMPDIR'])


def form(c):
    for i in ids:
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters(ids, lambda i, v: k.voters_ok(i, v, 3))
    print('leaders', k.place_leaders(c, 1), 'mount', c.ep(1))


def instrument():
    src = Path('src/client/write.c').read_text()
    for key, value in [
        ('uint64_t limit = report_limit_records;',
         'uint64_t limit = getenv("K271_SMALL") ? 12 : report_limit_records;'),
        ('++report_waits;', '++report_waits; k271_note("block");'),
        ('(void)efs_client_report_dirty_ino(ino, 0);',
         'if (!ino) k271_note("worker");\n        (void)efs_client_report_dirty_ino(ino, 0);'),
        ('rc = report_send_records(crecs,', 'k271_note("send");\n            rc = report_send_records(crecs,'),
        ('int efs_client_report_admit(uint64_t records)\n{', r"""
static void k271_note(const char *event)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    fprintf(stderr, "K271 %s %lld\n", event, (long long)t.tv_sec * 1000000000 + t.tv_nsec);
}

int efs_client_report_admit(uint64_t records)
{""")]:
        assert src.count(key) == 1, key
        src = src.replace(key, value)
    (work / 'timed.c').write_text(src)
    k.FUSE = work / 'timed-fuse'
    subprocess.run(['make', '-f', '-', 'timed'], input="""
include Makefile
timed:
	$(CC) $(CFLAGS) $(INCLUDES) $(FUSE_CFLAGS) -Isrc/client -c $(TMPDIR)/timed.c -o $(TMPDIR)/timed.o
	$(CC) $(CFLAGS) -o $(TMPDIR)/timed-fuse $(filter-out src/client/write.o,$(CLIENT_OBJS)) $(TMPDIR)/timed.o $(LIB) $(LDFLAGS) $(FUSE_LIBS)
""", text=True, stdout=subprocess.DEVNULL, check=True)


def stream(c, small):
    name = 'pressure' if small else 'ordinary'
    m = k.Mount(c, 1, name, env=dict(c.env, K271_SMALL='1') if small else c.env)
    block = b'x' * 131072
    count = 512
    writes = []
    with open(m.path / name, 'xb', buffering=0) as f:
        start = time.monotonic_ns()
        for _ in range(count):
            t = time.monotonic_ns()
            n = f.write(block)
            writes.append(time.monotonic_ns() - t)
            assert n == len(block), n
        t = time.monotonic_ns()
        os.fsync(f.fileno())
        end = time.monotonic_ns()
    assert (m.path / name).stat().st_size == count * len(block)
    m.close()
    log = m.text()
    wait = []
    pending = None
    for event, stamp in re.findall(r'K271 (block|worker) (\d+)', log):
        if event == 'block':
            pending = int(stamp)
        elif pending is not None and int(stamp) > pending:
            wait.append(int(stamp) - pending)
            pending = None
    mib = count * len(block) / 2**20
    reports = log.count('K271 send ')
    writes.sort()
    print(name, 'blocks', log.count('K271 block '), 'dispatches', len(wait),
          'dispatch_mean_ms', sum(wait) / max(1, len(wait)) / 1e6,
          'p95_ms', writes[count*95//100]/1e6, 'p99_ms', writes[count*99//100]/1e6,
          'fsync_ms', (end-t)/1e6, 'reports_per_MiB', reports/mib,
          'MiB/s', mib*1e9/(end-start), 'leaders', c.leader_placement(1))
    assert reports and bool(wait) == small and bool(log.count('K271 block ')) == small


if __name__ == '__main__':
    instrument()
    cluster = k.Cluster(work, 'k271', ids, dict(os.environ))
    try:
        form(cluster)
        stream(cluster, False)
        stream(cluster, True)
    finally:
        cluster.stop_all()
