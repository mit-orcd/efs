#!/usr/bin/env python3
"""Temporary counters for the K401 host block: run in a scratch copy of a tree (patches ./src/client/read.c, never
commit). efs-fuse prints at exit 'efs: map drops read_pulls': mapping-ahead asks dropped (no room, no memory) and
mapping pulls made on a read's own thread. gate.sh adds both to each cell's line."""
import re
from pathlib import Path

p = Path("src/client/read.c")
s = p.read_text()


def sub(old, new, count=1):
    global s
    assert s.count(old) == count, (old, s.count(old))
    s = s.replace(old, new)


# the job's own pull is not a read's: a parenthesised name is not the macro below
sub("efs_client_pull_chunks_range(job->ino,", "(efs_client_pull_chunks_range)(job->ino,")
a = s.index("static void read_ahead_group(")
b = s.index("\n}\n", a) + 3
body = s[a:b]
# one statement each: several arms have these exits as an unbraced if body
body, n = re.subn(r"\n(\s+)(free\(job\);|return;)\n",
                  lambda m: f"\n{m[1]}{'return (void)MC(0);' if m[2] == 'return;' else 'MC(0), free(job);'}\n", body)
assert n == 2, n
s = s[:a] + body + s[b:]
last = list(re.finditer(r'^#include .*\n', s, re.M))[-1].end()
s = s[:last] + """#include <stdio.h>
static uint64_t g_mc[2];
#define MC(i) __atomic_add_fetch(&g_mc[i], 1, __ATOMIC_RELAXED)
__attribute__((destructor)) static void mc_print(void)
{
    fprintf(stderr, "efs: map %llu %llu\\n", (unsigned long long)g_mc[0], (unsigned long long)g_mc[1]);
}
#define efs_client_pull_chunks_range(...) (MC(1), efs_client_pull_chunks_range(__VA_ARGS__))
#define efs_client_pull_chunks_range_mine(...) (MC(1), efs_client_pull_chunks_range_mine(__VA_ARGS__))
#define efs_client_pull_layout_miss(...) (MC(1), efs_client_pull_layout_miss(__VA_ARGS__))
""" + s[last:]
p.write_text(s)
