#!/usr/bin/env python3
"""K171 F6: what the wait bookkeeping of src/client/progress.c costs a write().

usage: write_cost_bench.py [seconds per row]   (from the source root)

Part 1: N threads, each its own record, lock and condition (N files), repeat the
progress.c calls one write makes. Only progress.c's one lock is shared.
  mutex   the baseline before K171: the append lock as a pthread mutex
  write   a buffered write: scope, one event, leave
  append  an O_APPEND write: scope, append lock, event, unlock, leave
  job     a writeback pool job (submit, pop, join, inode lock, event, done), as
          writeback.c calls it, run inline
Part 1b: the same with some microseconds of the thread's own work between the
writes; mean and 99th percentile of the time inside the calls (two clock reads
included, as in the mutex rows).
Part 2: M waiters on one condition watch a set of K records (a drain's), each
rebuilding its set after a wake; K threads stamp their record once a
millisecond. Wakes per second and process CPU.
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
C = r'''
#include "progress.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

uint64_t efs_net_deadline_ms(void) { return 0; }

static uint64_t ns(clockid_t id)
{
    struct timespec t;
    clock_gettime(id, &t);
    return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
}

static int stop;
static const char *mode;
static uint64_t think; /* ns of the thread's own work between writes; 0 none */
#define BUCKETS 4096 /* of 25 ns; the last takes the rest */

struct file {
    pthread_mutex_t plain;
    struct efs_qlock lock;
    struct efs_watch busy[1], queued, running;
    struct efs_line room;
    struct efs_cv left;
    uint64_t ops, in_ns;
    uint32_t hist[BUCKETS];
} __attribute__((aligned(128)));

static void *writer(void *p)
{
    struct file *f = p;
    uint64_t n = 0;
    for (; !__atomic_load_n(&stop, __ATOMIC_RELAXED); n++) {
        uint64_t t0 = 0;
        if (think) {
            for (uint64_t end = ns(CLOCK_MONOTONIC) + think;
                 ns(CLOCK_MONOTONIC) < end;)
                ;
            t0 = ns(CLOCK_MONOTONIC);
        }
        if (mode[0] == 'm') {
            pthread_mutex_lock(&f->plain);
            pthread_mutex_unlock(&f->plain);
            goto timed;
        }
        struct efs_wait_scope s;
        efs_wait_scope_enter(&s, 0);
        if (mode[0] == 'w') {
            efs_wait_event();
        } else if (mode[0] == 'a') {
            if (efs_qlock_lock(&f->lock, 1, "append") != EFS_OK)
                abort();
            efs_wait_event();
            efs_qlock_unlock(&f->lock);
        } else {
            struct efs_progress *rec = efs_wait_record();
            efs_watch_set(&f->queued, rec, &f->left);
            efs_line_served(&f->room);
            efs_watch_set(&f->running, rec, &f->left);
            efs_watch_drop(&f->queued);
            efs_line_busy(&f->room, 0, rec);
            efs_line_wake(&f->room);
            struct efs_wait_scope joined;
            efs_wait_scope_join(&joined, rec, 0);
            if (efs_qlock_lock(&f->lock, 1, "writeback") != EFS_OK)
                abort();
            efs_wait_event();
            efs_qlock_unlock(&f->lock);
            efs_wait_scope_leave(&joined);
            efs_line_idle(&f->room, 0);
            efs_watch_drop(&f->running);
            efs_cv_broadcast(&f->left);
        }
        efs_wait_scope_leave(&s);
    timed:
        if (think) {
            uint64_t d = ns(CLOCK_MONOTONIC) - t0;
            f->in_ns += d;
            f->hist[d / 25 < BUCKETS ? d / 25 : BUCKETS - 1]++;
        }
    }
    f->ops = n;
    return NULL;
}

/* part 2 */
#define MAXREC 64
static pthread_mutex_t set_mu = PTHREAD_MUTEX_INITIALIZER;
static struct efs_cv set_cv = EFS_CV_INIT;
static struct efs_watch watched[MAXREC];
static int nrec, ready;
static uint64_t wakes;

static void *source(void *p)
{
    struct efs_wait_scope s;
    efs_wait_scope_enter(&s, 0);
    efs_watch_set(p, efs_wait_record(), &set_cv);
    __atomic_add_fetch(&ready, 1, __ATOMIC_ACQ_REL);
    while (!__atomic_load_n(&stop, __ATOMIC_RELAXED)) {
        efs_wait_event();
        usleep(1000);
    }
    pthread_mutex_lock(&set_mu); /* waiters read the watch under it */
    efs_watch_drop(p);
    pthread_mutex_unlock(&set_mu);
    efs_wait_scope_leave(&s);
    return NULL;
}

static void *set_waiter(void *p)
{
    struct efs_wait_scope s;
    efs_wait_scope_enter(&s, 0);
    struct efs_wait w;
    efs_wait_begin(&w);
    pthread_mutex_lock(&set_mu);
    while (!__atomic_load_n(&stop, __ATOMIC_RELAXED)) {
        struct efs_progress set;
        efs_progress_set(&set, &set_cv);
        for (int i = 0; i < nrec; i++)
            if (watched[i].rec)
                efs_progress_merge(&set, watched[i].rec, &set_cv);
        if (efs_wait_cond(&w, &set_cv, &set_mu, &set,
                          efs_wait_now_ms() + 100) != EFS_OK)
            abort();
        __atomic_add_fetch(&wakes, 1, __ATOMIC_RELAXED);
    }
    pthread_mutex_unlock(&set_mu);
    efs_wait_end(&w, NULL);
    efs_wait_scope_leave(&s);
    return p;
}

int main(int argc, char **argv)
{
    if (argc < 4)
        return 2;
    int secs = atoi(argv[2]);
    pthread_t t[256];
    if (argv[1][0] != 's') {
        mode = argv[1];
        int n = atoi(argv[3]);
        think = argc > 4 ? strtoull(argv[4], NULL, 10) : 0;
        struct file *f = calloc((size_t)n, sizeof(*f));
        for (int i = 0; i < n; i++) {
            pthread_mutex_init(&f[i].plain, NULL);
            if (efs_qlock_init(&f[i].lock) != EFS_OK)
                abort();
            f[i].room = (struct efs_line)EFS_LINE_INIT(f[i].busy, 1);
            efs_cv_init(&f[i].left);
        }
        uint64_t start = ns(CLOCK_MONOTONIC), cpu = ns(CLOCK_PROCESS_CPUTIME_ID);
        for (int i = 0; i < n; i++)
            if (pthread_create(&t[i], NULL, writer, &f[i]))
                abort();
        sleep((unsigned)secs);
        __atomic_store_n(&stop, 1, __ATOMIC_RELAXED);
        uint64_t total = 0, in_ns = 0, hist[BUCKETS] = { 0 };
        for (int i = 0; i < n; i++) {
            pthread_join(t[i], NULL);
            total += f[i].ops;
            in_ns += f[i].in_ns;
            for (int b = 0; b < BUCKETS; b++)
                hist[b] += f[i].hist[b];
        }
        double wall = (double)(ns(CLOCK_MONOTONIC) - start) / 1e9;
        double used = (double)(ns(CLOCK_PROCESS_CPUTIME_ID) - cpu) / 1e9;
        if (!think) {
            printf("%-7s %7d %12.0f %12.0f %10.2f\n", mode, n,
                   (double)total / wall, used * 1e9 / (double)total, used / wall);
            return 0;
        }
        int p99 = 0;
        for (uint64_t seen = 0; p99 < BUCKETS - 1; p99++)
            if ((seen += hist[p99]) * 100 >= total * 99)
                break;
        printf("%-7s %7d %8llu %12.0f %12.0f %12d\n", mode, n,
               (unsigned long long)think / 1000, (double)total / wall,
               (double)in_ns / (double)total, (p99 + 1) * 25);
        return 0;
    }
    int m = atoi(argv[3]);
    nrec = atoi(argv[4]);
    for (int i = 0; i < nrec; i++)
        if (pthread_create(&t[i], NULL, source, &watched[i]))
            abort();
    while (__atomic_load_n(&ready, __ATOMIC_ACQUIRE) < nrec)
        usleep(1000);
    for (int i = 0; i < m; i++)
        if (pthread_create(&t[nrec + i], NULL, set_waiter, NULL))
            abort();
    usleep(200000);
    uint64_t w0 = __atomic_load_n(&wakes, __ATOMIC_RELAXED);
    uint64_t start = ns(CLOCK_MONOTONIC), cpu = ns(CLOCK_PROCESS_CPUTIME_ID);
    sleep((unsigned)secs);
    double wall = (double)(ns(CLOCK_MONOTONIC) - start) / 1e9;
    double used = (double)(ns(CLOCK_PROCESS_CPUTIME_ID) - cpu) / 1e9;
    uint64_t w1 = __atomic_load_n(&wakes, __ATOMIC_RELAXED);
    __atomic_store_n(&stop, 1, __ATOMIC_RELAXED);
    for (int i = 0; i < nrec + m; i++)
        pthread_join(t[i], NULL);
    printf("%7d %7d %12.0f %8.3f\n", m, nrec, (double)(w1 - w0) / wall,
           used / wall);
    return 0;
}
'''

seconds = sys.argv[1] if len(sys.argv) > 1 else '3'
with tempfile.TemporaryDirectory(prefix='efs-k171-cost-') as d:
    c, exe = Path(d) / 'bench.c', Path(d) / 'bench'
    c.write_text(C)
    subprocess.run(['cc', '-std=gnu11', '-O2', '-pthread', '-Wall', '-Wextra', '-Werror',
                    '-D_GNU_SOURCE', f'-I{root}/include', f'-I{root}/src/client', str(c),
                    str(root / 'src/client/progress.c'), '-o', str(exe)], check=True)

    def row(*args):
        r = subprocess.run([str(exe), *map(str, args)], check=True, timeout=60,
                           stdout=subprocess.PIPE, text=True)
        print(r.stdout, end='', flush=True)

    print(f'cpus {os.cpu_count()}, {seconds} s per row')
    print(f'{"mode":<7} {"threads":>7} {"ops/s":>12} {"cpu ns/op":>12} {"cores":>10}')
    for mode in ('mutex', 'write', 'append', 'job'):
        for n in (1, 8, 16, 48):
            row(mode, seconds, n)
    print(f'{"mode":<7} {"threads":>7} {"think us":>8} {"ops/s":>12} {"mean ns":>12} {"p99 ns":>12}')
    for think in (2000, 20000):
        for mode in ('mutex', 'write', 'append', 'job'):
            for n in (1, 16):
                row(mode, seconds, n, think)
    print(f'{"waiters":>7} {"records":>7} {"wakes/s":>12} {"cores":>8}')
    for m, k in ((0, 48), (1, 8), (1, 48), (8, 48), (48, 48)):
        row('set', seconds, m, k)
