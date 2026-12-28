#!/usr/bin/env python3
"""Temporary counters for a K401 host round: run in a scratch copy of a tree (patches ./src/client/read.c, never
commit). The same three sites exist on devel and K401. efs-fuse prints at exit 'efs: waits fetched blocked':
fetched = chunk fetches a read() made itself and waited for; blocked = waits on a chunk another fetch still holds
(one per wake-up, so it can count one read twice). gate.sh adds both to each cell's line."""
import re
from pathlib import Path

p = Path("src/client/read.c")
s = p.read_text()


def sub(old, new, count):
    global s
    assert s.count(old) == count, (old, s.count(old))
    s = s.replace(old, new)


# a read's own fetches only: a read-ahead job (owned) answers nobody
s, n = re.subn(r"(?<=\n)(\s+(?:job->)?rc = )(fetch_mapping\(job->ino, [^;]*\));", r"\1(job->owned ? 0 : WC(0), \2);", s)
assert n == 3, n  # the fourth is the owned job's own
# every wait for a chunk another fetch holds (the pool queue's wait is not one)
sub("get_wait_budget(&g_rdcache.cv[", "(WC(1), 0) + get_wait_budget(&g_rdcache.cv[", 2)
last = list(re.finditer(r'^#include .*\n', s, re.M))[-1].end()
s = s[:last] + """#include <stdio.h>
static uint64_t g_wc[2];
#define WC(i) __atomic_add_fetch(&g_wc[i], 1, __ATOMIC_RELAXED)
__attribute__((destructor)) static void wc_print(void)
{
    fprintf(stderr, "efs: waits %llu %llu\\n", (unsigned long long)g_wc[0], (unsigned long long)g_wc[1]);
}
""" + s[last:]
p.write_text(s)
