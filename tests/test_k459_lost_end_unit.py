#!/usr/bin/env python3
"""K459: when the lost byte of a file may end. report_lost_end (src/client/write.c) with its callees as stubs: a write()
of the file running, or anything left past the byte, keeps it (the error then stands until a truncate, or the next
REPORT); otherwise the size is cut, the kernel is told, and only then the byte is cleared."""
from pathlib import Path
import os, re, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
s = (root / 'src/client/write.c').read_text()
m = re.search(r'^static void report_lost_end\([^;]+?\)\n\{', s, re.M)
assert m, 'RED: write.c has no report_lost_end: the lost byte ends only by a truncate'
fn = s[m.start():s.index('\n}', m.end()) + 2]

code = r'''
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include "client_internal.h"
static uint64_t lost, pub_size, cut_to;
static int writing, accepting, left, hook_rc;
static char order[8];
static void say(char c) { order[strlen(order)] = c; }
uint64_t efs_client_lost_byte(efs_ino_t i) { (void)i; return lost; }
uint64_t efs_client_published(efs_ino_t i, uint64_t *l) { (void)i; *l = lost; return pub_size; }
int efs_rw_writing(efs_ino_t i) { (void)i; return writing; }
static int pub_accepting(efs_ino_t i) { (void)i; return accepting; }
static uint32_t report_drop_rest(efs_ino_t i, uint32_t *c, uint64_t *b, uint32_t *k) { (void)i; (void)c; (void)b; (void)k; return (uint32_t)left; }
static void report_size_cut(efs_ino_t i, uint64_t to) { (void)i; cut_to = to; say('s'); }
static int hook(efs_ino_t i, uint64_t from) { (void)i; assert(from == cut_to); say('k'); return hook_rc; }
int (*efs_client_size_cut_hook)(efs_ino_t, uint64_t) = hook;
int efs_client_lost_clear_if(efs_ino_t i, uint64_t l) { (void)i; assert(l == lost); say('c'); return 1; }
static void wb_loss_ended(efs_ino_t i) { (void)i; say('w'); }
''' + fn + r'''
static const char *run(uint64_t at, uint64_t pub, int wr, int acc, int rest, int fail)
{
    lost = at; pub_size = pub; writing = wr; accepting = acc; left = rest; hook_rc = fail; cut_to = 0;
    memset(order, 0, sizeof(order));
    report_lost_end(7);
    return order;
}
int main(void)
{
    assert(!*run(UINT64_MAX, 10, 0, 0, 0, 0));            /* no byte lost */
    assert(!*run(100, 10, 1, 0, 0, 0));                   /* a write() of the file is running */
    assert(!*run(100, 10, 0, 1, 0, 0));                   /* one is inside an accept slot */
    assert(!*run(100, 10, 0, 0, 1, 0));                   /* something left past the byte */
    assert(!strcmp(run(100, 10, 0, 0, 0, -1), "sk"));     /* the kernel was not told: the byte stays */
    assert(!strcmp(run(100, 10, 0, 0, 0, 0), "skcw") && cut_to == 100);
    assert(!strcmp(run(100, 300, 0, 0, 0, 0), "skcw") && cut_to == 300); /* never below the published size */
    puts("K459 lost end: PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k459e-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-w', '-I' + str(root / 'include'),
                                                    '-I' + str(root / 'src/client'), str(p), '-o', str(p.with_suffix(''))]
    subprocess.run(cc, check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=15)
