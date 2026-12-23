#!/usr/bin/env python3
"""clientflush piece 2: a read() waits only for PUT windows of the chunks it reads.

A full-image PUT in flight has the chunk's body and no map row yet, so a read of
that chunk waits for its window (put_window.c). A read of another chunk of the
same file has nothing to wait for. The real src/client/put_window.c and
progress.c are linked; every call is made with the argument text cut from its
real call line: the two window openers and the nine closers in
src/client/write.c, the two reader waits in src/client/read.c. So this file runs
unchanged on any tree, and a call line that drops the chunk is caught here.

Count: the reader waits (rc != 0) over the cases; each read runs under a 30 ms
RPC deadline, so a wait ends EFS_ERR_BUSY and is counted, not timed.
  other    read of chunk 0 while a window of chunk 3 of the same inode is open,
           per opener and per reader line: 0 waits expected (devel: every one).
  same     read of chunk 3, or of a range that reaches one byte into it: waits.
  edge     a read that ends exactly at chunk 3's first byte: no wait.
  closers  windows of chunks 3 and 4 open; each closer line closes chunk 4:
           the read of chunk 3 still waits, the read of chunk 4 does not.
  flush    the inode-wide waits (put_win_wait, put_win_busy) still see a window
           of any chunk.
Usage: test_put_window_chunk.py
"""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
write = Path(os.environ.get('EFS_WRITE_SOURCE', root / 'src/client/write.c')).read_text()
read = Path(os.environ.get('EFS_READ_SOURCE', root / 'src/client/read.c')).read_text()
window = Path(os.environ.get('PUT_WINDOW_SOURCE', root / 'src/client/put_window.c'))


def body(src, sig):
    a = src.index(sig)
    return src[a:src.index('\n}', a) + 2]


def args(text, call):
    """Argument text of every `call(...)` in text (no nested parentheses in these lines)."""
    return [m.group(1) for m in re.finditer(r'\b' + call + r'\(([^()]*(?:\([^()]*\)[^()]*)*)\)', text)]


steal = body(write, 'static int dcache_steal_dirty_budgeted(')
slot = body(write, 'static int dcache_flush_slot_inner_budgeted(')
opens = args(steal, 'put_win_open') + args(slot, 'put_win_open')
closes = args(write, 'put_win_close')
refs = args(body(read, 'int efs_client_read_refs('), 'put_win_open_in')
# read(): the production per-chunk wait, its cache probe answering "miss" for every chunk.
misses = body(read, 'static int read_wait_misses(')
assert len(args(body(read, 'static int client_read_run('), 'read_wait_misses')) == 2
assert len(opens) == 2, opens
assert len(closes) == 9, closes
assert len(refs) == 1, refs

code = r'''
#include "put_window.h"
#include <assert.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#define CS 131072u
static uint64_t rpc_deadline;
void efs_buf_pressure_progress(void) {}
uint64_t efs_client_rpc_deadline_ms(void) { return __atomic_load_n(&rpc_deadline, __ATOMIC_ACQUIRE); }
uint64_t efs_net_deadline_ms(void) { return efs_client_rpc_deadline_ms(); } /* progress.c */
static __attribute__((unused)) uint32_t data_chunk_size(void) { return CS; }
static uint64_t now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000 + (uint64_t)t.tv_nsec / 1000000;
}
struct job_s { efs_ino_t ino; uint32_t ci; };
static void *close_four(void *p) { /* after the reader had 20 ms to block */
    for (uint64_t t = now_ms(); now_ms() - t < 20;) sched_yield();
    put_win_close(*(efs_ino_t *)p, 4);
    return NULL;
}
'''
for i, a in enumerate(opens):
    code += ('static int open%d(efs_ino_t ino, uint32_t ci) { uint64_t s0 = 0, *seq_out = &s0, seq = 0; (void)ci; (void)seq_out; '
             '(void)seq; return put_win_open(%s); }\n' % (i, a))
for i, a in enumerate(closes):
    code += ('static void close%d(efs_ino_t ino, uint32_t ci) { struct job_s j = {ino, ci}, *job = &j; '
             '(void)job; (void)ci; (void)ino; put_win_close(%s); }\n') % (i, a)
code += ('static int efs_dcache_probe_mark(efs_ino_t i, uint32_t c, uint32_t o, uint32_t n, uint64_t *mark) '
         '{ (void)i; (void)c; (void)o; (void)n; *mark = put_win_mark(); return -1; }\n') + misses + '\n'
code += ('static int reader0(efs_ino_t ino, uint64_t offset, size_t size) { uint32_t cs = CS; '
         'uint32_t rci0 = (uint32_t)(offset / cs), rci1 = (uint32_t)((offset + size - 1) / cs) + 1; '
         '(void)cs; (void)rci0; (void)rci1; (void)offset; (void)size; return put_win_open_in(%s) ? EFS_ERR_BUSY : 0; }\n') % refs[0]
code += 'static int reader1(efs_ino_t ino, uint64_t offset, size_t size) { return read_wait_misses(ino, offset, size); }\n'
code += 'static int (*opens[])(efs_ino_t, uint32_t) = {%s};\n' % ', '.join('open%d' % i for i in range(len(opens)))
code += 'static void (*closes[])(efs_ino_t, uint32_t) = {%s};\n' % ', '.join('close%d' % i for i in range(len(closes)))
code += r'''
static int (*readers[])(efs_ino_t, uint64_t, size_t) = {reader0, reader1};
/* 1 when the read waited (it ends EFS_ERR_BUSY at the 30 ms deadline), 0 when it did not. */
static int waited(int r, efs_ino_t ino, uint64_t off, size_t len)
{
    __atomic_store_n(&rpc_deadline, now_ms() + 30, __ATOMIC_RELEASE);
    int rc = readers[r](ino, off, len);
    __atomic_store_n(&rpc_deadline, 0, __ATOMIC_RELEASE);
    assert(rc == 0 || rc == EFS_ERR_BUSY);
    return rc != 0;
}

int main(void)
{
    unsigned other = 0, other_n = 0, same = 0, same_n = 0, edge = 0, kept = 0, freed = 0, ncl = 0, flush = 0;
    const efs_ino_t ino = 50;

    for (unsigned o = 0; o < sizeof(opens) / sizeof(opens[0]); o++)
        for (int r = 0; r < 2; r++) {
            assert(opens[o](ino, 3) == EFS_OK);
            other += waited(r, ino, 0, CS); /* chunk 0 */
            other += waited(r, ino, 4 * (uint64_t)CS, 2 * CS); /* chunks 4-5 */
            other_n += 2;
            same += waited(r, ino, 3 * (uint64_t)CS, CS); /* chunk 3 */
            same += waited(r, ino, 3 * (uint64_t)CS - 1, 2); /* one byte into chunk 3 */
            same += waited(r, ino, 4 * (uint64_t)CS - 1, 1); /* its last byte */
            same += waited(r, ino, 0, 8 * CS); /* chunks 0-7 */
            same_n += 4;
            edge += waited(r, ino, 2 * (uint64_t)CS, CS); /* ends at chunk 3's first byte */
            edge += waited(r, ino + 1, 3 * (uint64_t)CS, CS); /* another inode */
            flush += put_win_wait(ino, 20) == EFS_ERR_BUSY;
            flush += put_win_busy(ino) == 1;
            closes[0](ino, 3);
            assert(put_win_wait(ino, 20) == 0);
        }
    for (unsigned c = 0; c < sizeof(closes) / sizeof(closes[0]); c++) {
        assert(opens[0](ino, 3) == EFS_OK);
        assert(opens[0](ino, 4) == EFS_OK);
        closes[c](ino, 4);
        kept += waited(0, ino, 3 * (uint64_t)CS, CS); /* chunk 3's PUT is still in flight */
        freed += waited(0, ino, 4 * (uint64_t)CS, CS);
        ncl++;
        closes[c](ino, 3);
        assert(put_win_wait(ino, 20) == 0);
    }
    { /* chunk 4's window closes while chunk 3's stays open: a read() waiting for chunk 4 goes on */
        efs_ino_t i = ino;
        pthread_t t;
        assert(put_win_open(ino, 3, 0) == EFS_OK && put_win_open(ino, 4, 0) == EFS_OK);
        assert(!pthread_create(&t, NULL, close_four, &i));
        __atomic_store_n(&rpc_deadline, now_ms() + 2000, __ATOMIC_RELEASE);
        assert(reader1(ino, 4 * (uint64_t)CS, CS) == 0);
        __atomic_store_n(&rpc_deadline, 0, __ATOMIC_RELEASE);
        assert(!pthread_join(t, NULL));
        put_win_close(ino, 3);
    }
    printf("other_chunk_waits=%u/%u same_chunk_waits=%u/%u edge_waits=%u closer_kept=%u/%u closer_freed_waits=%u flush=%u/8\n",
           other, other_n, same, same_n, edge, kept, ncl, freed, flush);
    fflush(stdout);
    assert(other == 0);
    assert(same == same_n);
    assert(edge == 0);
    assert(kept == ncl);
    assert(freed == 0);
    assert(flush == 8);
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-put-window-chunk-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    cc = os.environ.get('CC', 'cc')
    extra = os.environ.get('EFS_HARNESS_CFLAGS', '').split()
    subprocess.run([cc, '-std=gnu11', '-pthread', '-Wall', '-Wextra', '-Werror', '-I' + str(root / 'include'),
                    '-I' + str(root / 'src/client')] + extra + [str(p), str(window), str(root / 'src/client/progress.c'),
                   '-o', str(p.with_suffix(''))], check=True)
    r = subprocess.run([str(p.with_suffix(''))], timeout=30)
    if r.returncode:
        sys.exit('put window by chunk: FAIL rc=%d' % r.returncode)
print('put window by chunk: a read waits for the windows of its own chunks only; closers end their own chunk; flush waits see every chunk PASS')
