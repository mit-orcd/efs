#!/usr/bin/env python3
"""Temporary counters for the K265 cells: run in a scratch copy of a tree (patches ./src/client/read.c, never commit).
efs-fuse prints at exit 'efs: rdc copy_hit copy_miss acq_hit acq_miss': read-cache lookups by efs_rdcache_copy()
(a read's own look) and rdcache_acquire() (a fetch job's look; a miss means it fetches)."""
from pathlib import Path

p = Path("src/client/read.c")
s = p.read_text()


def sub(old, new, count=1):
    global s
    assert s.count(old) == count, (old, s.count(old))
    s = s.replace(old, new)


sub("int efs_rdcache_get(efs_ino_t ino, uint32_t ci, uint8_t *dst, uint32_t len)\n", """static uint64_t g_rdc[4];
#define RDC(i) __atomic_add_fetch(&g_rdc[i], 1, __ATOMIC_RELAXED)
__attribute__((destructor)) static void rdc_print(void)
{
    fprintf(stderr, "efs: rdc %llu %llu %llu %llu\\n", (unsigned long long)g_rdc[0], (unsigned long long)g_rdc[1],
            (unsigned long long)g_rdc[2], (unsigned long long)g_rdc[3]);
}

int efs_rdcache_get(efs_ino_t ino, uint32_t ci, uint8_t *dst, uint32_t len)
""")
head, tail = s.split("int efs_rdcache_copy(", 1)
body, rest = tail.split("\n}\n", 1)
for old, new in (("        pthread_mutex_unlock(mu);\n        return 0;\n", "        pthread_mutex_unlock(mu);\n        RDC(0);\n        return 0;\n"),
                 ("    pthread_mutex_unlock(mu);\n    return -1;", "    pthread_mutex_unlock(mu);\n    RDC(1);\n    return -1;")):
    assert body.count(old) == 1, old
    body = body.replace(old, new)
s = head + "int efs_rdcache_copy(" + body + "\n}\n" + rest
sub("            pthread_mutex_unlock(mu);\n            return 0;\n        }\n        if (pend) {",
    "            pthread_mutex_unlock(mu);\n            RDC(2);\n            return 0;\n        }\n        if (pend) {")
sub("            e->gen = 0;\n        }\n        pthread_mutex_unlock(mu);\n        return 1;\n",
    "            e->gen = 0;\n        }\n        pthread_mutex_unlock(mu);\n        RDC(3);\n        return 1;\n")
p.write_text(s)
