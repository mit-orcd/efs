#!/usr/bin/env python3
"""K459: the invalidation of a cut file is never dropped, also with the notify queue full (efs_fuse/support.c)."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/efs_fuse/support.c').read_text()
block = s[s.index('#define LL_INVAL_Q'):s.index('#define EFS_VIRT_STATS')]


def function(name):
    m = re.search(r'^(?:static )?[^\n;=]*\b' + name + r'\([^;]+?\)\n\{', s, re.M)
    return s[m.start():s.index('\n}', m.end()) + 2] if m else ''


has_cut = bool(function('ll_inval_cut'))
cuts = re.search(r'^struct ll_cut \{.*?^static struct ll_cut \*g_cuts;[^\n]*\n', s, re.M | re.S)
if cuts:
    block += cuts.group(0)
code = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#define EFS_MAX_NAME 256
typedef uint64_t fuse_ino_t;
typedef uint64_t efs_ino_t;
static void *g_fuse_se = &g_fuse_se;
static int virt_kind(fuse_ino_t i) { (void)i; return 0; }
static int seen[2];
static off_t from[2];
static int fuse_lowlevel_notify_inval_entry(void *se, fuse_ino_t p, const char *n, size_t l) { (void)se; (void)p; (void)n; (void)l; return 0; }
static int fuse_lowlevel_notify_inval_inode(void *se, fuse_ino_t i, off_t off, off_t len)
{ (void)se; (void)len; if (i == 1001 || i == 1002) { seen[i - 1001]++; from[i - 1001] = off; } return 0; }
''' + block + function('ll_inval_push') + '\n' + function('ll_inval_inode') + '\n' + function('ll_inval_cut') + '\n' + function('ll_inval_thread') + r'''
int main(void)
{
    g_inval.run = 1;
    for (int i = 0; i < LL_INVAL_Q; i++)
        ll_inval_inode(1 + i, 0, 0); /* the sender is blocked: the queue fills */
#if HAS_CUT
    assert(!ll_inval_cut(1001, 8192) && !ll_inval_cut(1002, 100) && !ll_inval_cut(1001, 4096));
#else
    ll_inval_inode(1001, 4096, 0); ll_inval_inode(1002, 100, 0);
#endif
    g_inval.run = 0; /* the thread drains what is queued, then returns */
    ll_inval_thread(NULL);
    printf("cut of 1001 sent %d times from %lld, of 1002 %d times from %lld\n", seen[0], (long long)from[0], seen[1], (long long)from[1]);
    assert(seen[0] >= 1 && from[0] == 4096 && seen[1] >= 1 && from[1] == 100);
    puts("K459 invalidation queue: PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k459i-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-w', '-pthread', '-DHAS_CUT=%d' % has_cut,
                                                    str(p), '-o', str(p.with_suffix(''))]
    subprocess.run(cc, check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=15)
