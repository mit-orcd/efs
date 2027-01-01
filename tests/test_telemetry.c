#include "efs/telemetry.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/socket.h>
#include <sys/eventfd.h>
#include <sys/stat.h>

static uint64_t renders;
static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec/1e9;
}
static void render(FILE *out, const void *data)
{
    fprintf(out, "sample=%llu\n", (unsigned long long)*(const uint64_t *)data);
    __atomic_add_fetch(&renders, 1, __ATOMIC_RELEASE);
}
static void *produce(void *arg)
{
    struct efs_telemetry *r = arg;
    for (uint64_t i=0; i<1000; i++) {
        efs_telemetry_submit(r, &i, sizeof(i));
        efs_telemetry_printf(r, "event=%llu\n", (unsigned long long)i);
        efs_telemetry_log(0, "transport-event=%llu\n", (unsigned long long)i);
    }
    return NULL;
}
static void blocked(int recover, int socket_sink)
{
    int fds[2], saved = dup(2);
    if (socket_sink) {
        assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0, fds)==0);
        int capacity=4096;
        assert(!setsockopt(fds[1], SOL_SOCKET, SO_SNDBUF, &capacity, sizeof(capacity)));
    } else {
        assert(pipe2(fds, O_CLOEXEC|O_NONBLOCK) == 0);
        assert(fcntl(fds[1], F_SETPIPE_SZ, 4096) == 4096);
    }
    char fill[4096]; memset(fill, 'X', sizeof(fill));
    while (write(fds[1], fill, sizeof(fill))>0) {}
    assert(errno==EAGAIN);
    int flags = fcntl(fds[1], F_GETFL);
    assert(fcntl(fds[1], F_SETFL, flags & ~O_NONBLOCK) == 0);
    assert(dup2(fds[1], 2) == 2);
    int original = fcntl(2, F_GETFL);
    struct efs_telemetry *r = efs_telemetry_start(render);
    assert(r);
    assert(fcntl(2, F_GETFL) == original); /* critical path stays blocking */
    uint64_t v = 7, before = __atomic_load_n(&renders, __ATOMIC_ACQUIRE);
    efs_telemetry_submit(r, &v, sizeof(v));
    double end = now()+1;
    while (__atomic_load_n(&renders, __ATOMIC_ACQUIRE) == before && now()<end) usleep(1000);
    pthread_t producers[4];
    double start = now();
    for (unsigned i=0;i<4;i++) assert(!pthread_create(&producers[i], NULL, produce, r));
    for (unsigned i=0;i<4;i++) pthread_join(producers[i], NULL);
    double submit_s = now()-start;
    int overflow = 0;
    if (recover) {
        char capture[131072]; size_t used=0;
        end = now()+2;
        while (now()<end && used<sizeof(capture)-1) {
            ssize_t n = read(fds[0], capture+used, sizeof(capture)-used-1);
            if (n>0) used+=(size_t)n;
            else { assert(n<0 && errno==EAGAIN); usleep(1000); }
            capture[used]=0;
            char *p = strstr(capture, "telemetry: overflow=");
            if (p && strtoull(p+20, NULL, 10)>0) { overflow=1; break; }
        }
    }
    start=now();
    efs_telemetry_stop(r);
    double stop_s=now()-start;
    dup2(saved, 2); close(saved); close(fds[0]); close(fds[1]);
    assert(submit_s<1);
    assert(stop_s<.5);
    assert(!recover || overflow);
}
static void regular(void)
{
    FILE *f = tmpfile(); assert(f);
    int saved = dup(2);
    fflush(stderr);
    dup2(fileno(f), 2);
    fprintf(stderr, "critical-before\n");
    struct efs_telemetry *r = efs_telemetry_start(render); assert(r);
    uint64_t n=19, before=__atomic_load_n(&renders, __ATOMIC_ACQUIRE);
    efs_telemetry_submit(r, &n, sizeof(n));
    char text[512]={0};
    double end=now()+2;
    while (now()<end) {
        assert(pread(fileno(f), text, sizeof(text)-1, 0)>=0);
        if (strstr(text,"sample=19\n")) break;
        /* Admission may deliberately drop on a contended mailbox. Repeat a
         * periodic snapshot until one is rendered; do not assume lossless
         * first delivery when testing the shared file offset. */
        if (__atomic_load_n(&renders, __ATOMIC_ACQUIRE) == before)
            efs_telemetry_submit(r, &n, sizeof(n));
        usleep(1000);
    }
    efs_telemetry_stop(r);
    efs_telemetry_log(1, "critical-after\n"); fflush(stderr);
    memset(text,0,sizeof(text));
    assert(pread(fileno(f), text, sizeof(text)-1, 0)>=0);
    dup2(saved,2); close(saved); fclose(f);
    const char *last = strstr(text,"critical-after\n");
    if (strncmp(text,"critical-before\n",16) || !strstr(text,"sample=19\n") ||
        !last || last[15]) printf("unexpected regular-sink contents: %s\n", text);
    assert(!strncmp(text,"critical-before\n",16));
    assert(strstr(text,"sample=19\n"));
    assert(last && !last[15]);
}
/* K79 fault exits: every routine line queued before efs_telemetry_flush() is
 * on the sink when it returns (no stop, the reporter keeps running). */
static void flushed(void)
{
    FILE *f = tmpfile(); assert(f);
    int saved = dup(2);
    fflush(stderr);
    dup2(fileno(f), 2);
    struct efs_telemetry *r = efs_telemetry_start(render); assert(r);
    for (int i = 0; i < 24; i++) efs_telemetry_log(0, "queued=%d\n", i);
    efs_telemetry_flush();
    char text[8192]={0};
    assert(pread(fileno(f), text, sizeof(text)-1, 0)>=0);
    int seen = 0;
    for (int i = 0; i < 24; i++) { char l[32]; snprintf(l, sizeof(l), "queued=%d\n", i); seen += !!strstr(text, l); }
    efs_telemetry_stop(r);
    dup2(saved,2); close(saved); fclose(f);
    if (seen != 24) printf("flush: %d of 24 queued lines on the sink\n", seen);
    assert(seen == 24);
    efs_telemetry_flush();   /* unbound: returns at once */
}
/* K447: a rare event record (a role or term change) is never dropped. EMIT is efs_telemetry_event; built with
 * -DK447_EMIT=efs_telemetry_printf (the call the raft host made) the same cases are red: records missing. */
#ifndef K447_EMIT
#define K447_EMIT efs_telemetry_event
#endif
static void *noise(void *arg)
{
    struct efs_telemetry *r = arg; (void)r;
    for (int i = 0; i < 3000; i++) efs_telemetry_log(0, "noise=%d\n", i);
    return NULL;
}
static int count_events(const char *text, int n)
{
    int seen = 0;
    for (int i = 0; i < n; i++) { char l[48]; snprintf(l, sizeof(l), "raft-obs: g0 term %d->%d\n", i, i+1); seen += !!strstr(text, l); }
    return seen;
}
/* K534: events have 16 reserved slots and never wait for room, so the case may send the next batch only after the
 * reporter has taken the last one: a marker event after the batch is on the sink (FIFO). pread and fstat only: the
 * reporter writes at this descriptor's shared offset. */
static void wait_on_sink(int fd, const char *line)
{
    double end = now() + 30;
    for (;;) {
        struct stat st;
        assert(!fstat(fd, &st));
        char *text = calloc(1, (size_t)st.st_size + 1); assert(text);
        assert(pread(fd, text, (size_t)st.st_size, 0) >= 0);
        int there = strstr(text, line) != NULL;
        free(text);
        if (there) return;
        assert(now() < end);
        usleep(200);
    }
}
/* (a) the mailbox is busy under four threads' lines (lock contention and a full queue): all 200 events arrive. */
static void events_contended(void)
{
    FILE *f = tmpfile(); assert(f);
    int saved = dup(2);
    fflush(stderr);
    dup2(fileno(f), 2);
    struct efs_telemetry *r = efs_telemetry_start(render); assert(r);
    pthread_t th[4];
    for (int i = 0; i < 4; i++) assert(!pthread_create(&th[i], NULL, noise, r));
    for (int i = 0; i < 200; i++) {
        K447_EMIT(r, "raft-obs: g0 term %d->%d\n", i, i+1);
        if (i % 8 != 7) continue;
        char mark[32]; snprintf(mark, sizeof(mark), "batch-done=%d\n", i);
        efs_telemetry_event(r, "%s", mark);   /* never the call under test: it must arrive in the red build too */
        wait_on_sink(fileno(f), mark);
    }
    for (int i = 0; i < 4; i++) pthread_join(th[i], NULL);
    efs_telemetry_flush();
    efs_telemetry_stop(r);
    fflush(stderr);
    long size = lseek(fileno(f), 0, SEEK_END);
    char *text = calloc(1, (size_t)size + 1); assert(text);
    assert(pread(fileno(f), text, (size_t)size, 0) == size);
    int seen = count_events(text, 200);
    dup2(saved, 2); close(saved); fclose(f);
    printf("K447 contended: %d of 200 event records on the sink%s\n", seen, strstr(text, "telemetry: overflow=") ? " (overflow line printed)" : "");
    fflush(stdout);
    free(text);
    assert(seen == 200);
}
struct drain { int fd; long after_us; char *buf; size_t used; int stop; };
static void *drainer(void *arg)
{
    struct drain *d = arg;
    usleep((useconds_t)d->after_us);
    while (!__atomic_load_n(&d->stop, __ATOMIC_ACQUIRE)) {
        ssize_t n = read(d->fd, d->buf + d->used, 1048576 - 1 - d->used);
        if (n > 0) d->used += (size_t)n; else usleep(1000);
    }
    return NULL;
}
/* (b) a sink blocked while printf lines flood the mailbox to its line capacity: 10 event records are taken at once
 * (no wait: each submit is timed), and once the sink is read again all 10 print, in order, with the overflow line. */
#define NEVENTS 10
static void events_full(void)
{
    int fds[2], saved = dup(2);
    assert(pipe2(fds, O_CLOEXEC|O_NONBLOCK) == 0);
    assert(fcntl(fds[1], F_SETPIPE_SZ, 4096) == 4096);
    char fill[4096]; memset(fill, 'X', sizeof(fill));
    while (write(fds[1], fill, sizeof(fill)) > 0) {}
    int fl = fcntl(fds[1], F_GETFL);
    assert(fcntl(fds[1], F_SETFL, fl & ~O_NONBLOCK) == 0);
    assert(dup2(fds[1], 2) == 2);
    struct efs_telemetry *r = efs_telemetry_start(render); assert(r);
    for (int i = 0; i < 100; i++) efs_telemetry_printf(r, "routine=%d\n", i);   /* the line capacity is 32: the rest is counted */
    double slowest = 0;
    for (int i = 0; i < NEVENTS; i++) {
        double t0 = now();
        K447_EMIT(r, "raft-obs: g0 term %d->%d\n", i, i+1);
        if (now() - t0 > slowest) slowest = now() - t0;
    }
    struct drain d = { fds[0], 0, calloc(1, 1048576), 0, 0 };
    pthread_t t; assert(!pthread_create(&t, NULL, drainer, &d));
    efs_telemetry_flush();
    usleep(300000);
    __atomic_store_n(&d.stop, 1, __ATOMIC_RELEASE);
    pthread_join(t, NULL);
    efs_telemetry_stop(r);
    dup2(saved, 2); close(saved); close(fds[0]); close(fds[1]);
    d.buf[d.used] = 0;
    int seen = count_events(d.buf, NEVENTS), ordered = 1;
    const char *last = d.buf;
    for (int i = 0; i < NEVENTS && ordered; i++) {
        char l[48]; snprintf(l, sizeof(l), "raft-obs: g0 term %d->%d\n", i, i+1);
        const char *p = strstr(last, l);
        if (!p) ordered = 0; else last = p;
    }
    int lost = strstr(d.buf, "telemetry: overflow=") != NULL;
    printf("K447 full mailbox: %d of %d event records present%s, overflow line %s, slowest submit %.6f s\n", seen, NEVENTS,
           ordered ? " in order" : " (MISSING or out of order)", lost ? "printed" : "not printed", slowest);
    fflush(stdout);
    free(d.buf);
    assert(slowest < 1);
    assert(seen == NEVENTS && ordered);
    assert(lost);
}
int main(void)
{
    setenv("EFS_LOG_TS","0",1);
    int saved = dup(2), unsupported = eventfd(0, EFD_NONBLOCK|EFD_CLOEXEC);
    assert(unsupported >= 0);
    assert(dup2(unsupported,2)==2);
    assert(!efs_telemetry_start(render));
    dup2(saved,2); close(saved); close(unsupported);
    events_full(); events_contended();
    regular(); flushed(); blocked(1, 0); blocked(0, 0); blocked(1, 1); blocked(0, 1);
    puts("telemetry: bounded concurrent producers, overflow recovery, critical fd flags, file offsets, flush and blocked stop PASS");
    return 0;
}
