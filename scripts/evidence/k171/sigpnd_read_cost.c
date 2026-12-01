/* K171 step 2: what one read of a blocked thread's pending signals costs, as the
 * mount does it at each look of an interrupted request (efs_fuse/write.c,
 * sigkill_pending: open /proc/<tid>/status, read up to SigPnd:, close).
 *   cc -O2 -Wall -pthread sigpnd_read_cost.c -o sigpnd_read_cost && ./sigpnd_read_cost [reads]
 * Prints the mean of five rounds' per-read times. Linux. */
#define _GNU_SOURCE
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static int waiter_tid;
static void *waiter(void *arg)
{
    (void)arg;
    __atomic_store_n(&waiter_tid, (int)gettid(), __ATOMIC_RELEASE);
    pause();
    return NULL;
}

static int sigkill_pending(int tid)
{
    char path[32], line[256];
    snprintf(path, sizeof(path), "/proc/%d/status", tid);
    FILE *status = fopen(path, "re");
    if (!status) {
        perror(path);
        exit(1);
    }
    int pending = 0;
    while (fgets(line, sizeof(line), status))
        if (!strncmp(line, "SigPnd:", 7)) {
            pending = (int)(strtoull(line + 7, NULL, 16) >> (SIGKILL - 1) & 1);
            break;
        }
    fclose(status);
    return pending;
}

static double now_us(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e6 + t.tv_nsec / 1e3;
}

int main(int argc, char **argv)
{
    int reads = argc > 1 ? atoi(argv[1]) : 100000;
    pthread_t thread;
    if (reads < 1 || pthread_create(&thread, NULL, waiter, NULL))
        return 1;
    while (!__atomic_load_n(&waiter_tid, __ATOMIC_ACQUIRE))
        sched_yield();
    for (int round = 0; round < 5; round++) {
        double start = now_us();
        int pending = 0;
        for (int i = 0; i < reads; i++)
            pending += sigkill_pending(waiter_tid);
        printf("round %d: %d reads, %.2f us each, pending %d\n", round, reads, (now_us() - start) / reads, pending);
    }
    return 0;
}
