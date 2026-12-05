#!/usr/bin/env python3
"""clientflush K249 review D: what put_win_marked adds to each upload of the mount.

Every PUT that returns OK calls put_win_marked (dcache_put_now): under put_win_mu it walks the mount's open windows
and, before review D, always broadcast put_win_cv, waking every thread asleep in a window wait. After D it broadcasts
only while a thread sleeps in put_win_wait_marked (put_win_mark_waiters).
This times one upload's window work, put_win_open + put_win_marked + put_win_close, with the REAL put_window.c and
progress.c, on one thread, while `others` windows of another inode stay open and `sleepers` threads sleep in
put_win_wait on that inode (a window wait no mark can end: before D each mark woke them all).
Rows: others 0 / 64, sleepers 0 / 4. Median ns per upload over the rounds (each round 20000 uploads).
Before: PUT_WINDOW_SOURCE of the tree before D (e.g. git show 9ba18b009:src/client/put_window.c with its
put_window.h beside it). Built as the product: -O3 -march=native.
Usage: mark_cost.py [ROUNDS]
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
put_window = os.environ.get('PUT_WINDOW_SOURCE', str(root / 'src/client/put_window.c'))
rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 15

source = r'''
#include "client_internal.h"
#include "put_window.h"
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
uint64_t efs_net_deadline_ms(void) { return 0; }
void efs_buf_pressure_progress(void) {}
void efs_buf_pressure_renew(void) {}
#define N 20000
static uint64_t ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec; }
static void *sleeper(void *a) { (void)a; (void)put_win_wait(2, 600000u); return NULL; } /* ino 2's windows stay open */
static int cmp(const void *a, const void *b) { uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b; return x < y ? -1 : x > y; }
int main(int argc, char **argv)
{
    int rounds = argc > 1 ? atoi(argv[1]) : 15;
    static const unsigned others[] = {0, 64}, sleepers[] = {0, 4};
    for (int oi = 0; oi < 2; oi++)
        for (int si = 0; si < 2; si++) {
            for (unsigned i = 0; i < others[oi]; i++) if (put_win_open(2, i, 1 + i) != EFS_OK) abort();
            if (!others[oi] && sleepers[si] && put_win_open(2, 999, 1) != EFS_OK) abort(); /* something to sleep on */
            pthread_t t[4];
            for (unsigned i = 0; i < sleepers[si]; i++) pthread_create(&t[i], NULL, sleeper, NULL);
            for (uint64_t s = ns(); ns() - s < 50000000u;) ; /* let them fall asleep */
            uint64_t med[64];
            for (int r = 0; r < rounds && r < 64; r++) {
                uint64_t s = ns();
                for (uint64_t q = 1; q <= N; q++) {
                    if (put_win_open(1, 0, q) != EFS_OK) abort();
                    put_win_marked(1, 0, q);
                    put_win_close(1, 0);
                }
                med[r] = (ns() - s) / N;
            }
            qsort(med, (size_t)(rounds < 64 ? rounds : 64), sizeof(med[0]), cmp);
            printf("others=%u sleepers=%u ns_per_upload=%llu\n", others[oi], sleepers[si],
                   (unsigned long long)med[(rounds < 64 ? rounds : 64) / 2]);
            fflush(stdout);
            for (unsigned i = 0; i < others[oi]; i++) put_win_close(2, i);
            if (!others[oi] && sleepers[si]) put_win_close(2, 999);
            for (unsigned i = 0; i < sleepers[si]; i++) pthread_join(t[i], NULL);
        }
    return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='efs-k249-mark-cost-') as d:
    p = Path(d) / 't.c'
    p.write_text(source)
    exe = str(p.with_suffix(''))
    subprocess.run(['cc', '-O3', '-march=native', '-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror', '-pthread',
                    '-I' + str(Path(put_window).resolve().parent), '-I' + str(root / 'include'),
                    '-I' + str(root / 'src/client'), put_window, str(root / 'src/client/progress.c'), str(p), '-o', exe],
                   check=True)
    sys.stdout.write(subprocess.run([exe, str(rounds)], check=True, capture_output=True, text=True).stdout)
