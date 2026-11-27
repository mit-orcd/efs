#!/usr/bin/env python3
"""K171 change 1: what it costs that every rise of a holder's events wakes every
queued waiter of src/client/progress.c.

usage: progress_wake_bench.py [seconds per row]   (from the source root)

N threads queue on one efs_qlock. In "event" rows its holder reports one event
per millisecond; in "step" rows it opens a step on one half millisecond and ends
it with progress on the next, so a record changes twice per millisecond. A "step"
row's step ends within a second, long before any waiter's expiry; a "long" row's
outlasts it (60 s), so every waiter has to count it. Each row
is one window: calls made, process CPU in cores, voluntary switches (Linux), CPU
per switch, and the time the holder spends inside one call.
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
#include <sys/resource.h>
#include <time.h>
#include <unistd.h>

uint64_t efs_net_deadline_ms(void) { return 0; }

static struct efs_qlock lock;
static uint64_t queued;

static uint64_t ns(clockid_t id)
{
    struct timespec t;
    clock_gettime(id, &t);
    return (uint64_t)t.tv_sec * 1000000000u + (uint64_t)t.tv_nsec;
}

static void *waiter(void *p)
{
    struct efs_wait_scope s;
    efs_wait_scope_enter(&s, 0);
    __atomic_add_fetch(&queued, 1, __ATOMIC_ACQ_REL);
    if (efs_qlock_lock(&lock, 1, "waiter") != EFS_OK)
        abort();
    efs_qlock_unlock(&lock);
    efs_wait_scope_leave(&s);
    return p;
}

static int cmp(const void *a, const void *b)
{
    uint64_t x = *(const uint64_t *)a, y = *(const uint64_t *)b;
    return x < y ? -1 : x > y;
}

int main(int argc, char **argv)
{
    if (argc != 4)
        return 2;
    int n = atoi(argv[1]), steps = argv[3][0] != 'e';
    uint64_t bound = argv[3][0] == 'l' ? 60000 : 1000;
    int ms = atoi(argv[2]) * 1000 * (steps ? 2 : 1); /* ticks */
    uint64_t tick = steps ? 500000u : 1000000u;
    struct efs_step step;
    struct efs_wait_scope s;
    efs_wait_scope_enter(&s, 0);
    if (efs_qlock_init(&lock) != EFS_OK ||
        efs_qlock_lock(&lock, 1, "holder") != EFS_OK)
        abort();
    pthread_t t[1024];
    for (int i = 0; i < n; i++)
        if (pthread_create(&t[i], NULL, waiter, NULL))
            abort();
    while (__atomic_load_n(&queued, __ATOMIC_ACQUIRE) < (uint64_t)n)
        usleep(1000);
    usleep(1500000); /* past the one-second report */
    uint64_t *cost = calloc((size_t)ms, sizeof(*cost));
    struct rusage a, b;
    getrusage(RUSAGE_SELF, &a);
    uint64_t start = ns(CLOCK_MONOTONIC), cpu = ns(CLOCK_PROCESS_CPUTIME_ID);
    int sent = 0;
    while (sent < ms) {
        uint64_t due = start + (uint64_t)(sent + 1) * tick;
        uint64_t now = ns(CLOCK_MONOTONIC);
        if (due > now) {
            struct timespec d = { 0, (long)(due - now) };
            nanosleep(&d, NULL);
        }
        now = ns(CLOCK_MONOTONIC);
        if (!steps)
            efs_wait_event();
        else if (sent % 2 == 0)
            efs_step_begin(&step, bound);
        else
            efs_step_progress(&step);
        cost[sent++] = ns(CLOCK_MONOTONIC) - now;
    }
    double wall = (double)(ns(CLOCK_MONOTONIC) - start) / 1e9;
    double used = (double)(ns(CLOCK_PROCESS_CPUTIME_ID) - cpu) / 1e9;
    getrusage(RUSAGE_SELF, &b);
    efs_qlock_unlock(&lock);
    for (int i = 0; i < n; i++)
        pthread_join(t[i], NULL);
    qsort(cost, (size_t)sent, sizeof(*cost), cmp);
    long sw = (b.ru_nvcsw - a.ru_nvcsw);
    printf("%5s %7d %9.0f %8.3f %10ld %12.1f %9.1f %9.1f\n", argv[3], n,
           sent / wall, used / wall, (long)(sw / wall),
           sw ? used * 1e6 / (double)sw : 0.0,
           (double)cost[sent / 2] / 1e3, (double)cost[sent * 99 / 100] / 1e3);
    efs_wait_scope_leave(&s);
    free(cost);
    return 0;
}
'''

seconds = sys.argv[1] if len(sys.argv) > 1 else '5'
with tempfile.TemporaryDirectory(prefix='efs-k171-bench-') as d:
    c, exe = Path(d) / 'bench.c', Path(d) / 'bench'
    c.write_text(C)
    subprocess.run(['cc', '-std=gnu11', '-O2', '-pthread', '-Wall', '-Wextra', '-Werror',
                    '-D_GNU_SOURCE', f'-I{root}/include', f'-I{root}/src/client', str(c),
                    str(root / 'src/client/progress.c'), '-o', str(exe)], check=True)
    print(f'cpus {os.cpu_count()}, {seconds} s per row')
    print(f'{"mode":>5} {"waiters":>7} {"calls/s":>9} {"cores":>8} {"switches/s":>10} '
          f'{"us cpu/sw":>12} {"p50 us":>9} {"p99 us":>9}')
    for mode in ('event', 'step', 'long'):
        for n in (0, 1, 8, 32, 48, 128):
            r = subprocess.run([str(exe), str(n), seconds, mode], check=True, timeout=60,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            print(r.stdout, end='', flush=True)
