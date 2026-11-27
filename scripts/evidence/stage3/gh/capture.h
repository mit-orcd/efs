/* Private generated raft_host.c only. No normal build includes this file.
 * Fixed process-lifetime storage; bounded lock-free reservation, immutable rows.
 * No event-path allocation, output, mutex, or product decision. */
#ifndef STAGE3_GH_CAPTURE_H
#define STAGE3_GH_CAPTURE_H
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <errno.h>
#include <time.h>
#include <fcntl.h>
#include <unistd.h>
#include <string.h>
#ifndef GH_CAPACITY
#define GH_CAPACITY 65536u
#endif
struct gh_row {
    atomic_uint ready;
    uint64_t thread, ns, a, b, c, d;
    unsigned kind;
};
static struct gh_row gh_rows[GH_CAPACITY];
static atomic_uint gh_count, gh_lost, gh_clock_bad, gh_closed, gh_threads, gh_active;
static _Thread_local unsigned gh_thread;
static int gh_fd = -1;
static uint64_t gh_clock(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) {
        atomic_store(&gh_clock_bad, 1); return 0;
    }
    return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec;
}
static void gh_emit(unsigned kind, uint64_t a, uint64_t b, uint64_t c, uint64_t d)
{
    int saved = errno;
    atomic_fetch_add(&gh_active, 1);
    if (atomic_load(&gh_closed)) goto done;
    /* Saturate rather than wrapping a sequence. An exhausted buffer is fatal
     * to evidence, never to the observed application. */
    unsigned slot = atomic_load(&gh_count);
    for (unsigned tries = 0; tries != 32; ++tries) {
        if (slot >= GH_CAPACITY) { atomic_store(&gh_lost, 1); goto done; }
        if (atomic_compare_exchange_weak(&gh_count, &slot, slot + 1)) {
            if (!gh_thread) gh_thread = atomic_fetch_add(&gh_threads, 1) + 1;
            struct gh_row *r = &gh_rows[slot];
            r->thread = gh_thread; r->ns = gh_clock(); r->kind = kind;
            r->a = a; r->b = b; r->c = c; r->d = d;
            atomic_store_explicit(&r->ready, 1, memory_order_release);
            goto done;
        }
    }
    atomic_store(&gh_lost, 1);
done:
    atomic_fetch_sub(&gh_active, 1);
    errno = saved;
}
/* Kinds: 1 committed callback (group,index,term,tag); 2 phase (id,us,0,0);
 * 3/4 server verdict wait begin/end (group,index,term,rc). Never writer waits. */
static void __attribute__((constructor)) gh_start(void)
{
    char path[4096], host[256] = {0}, host_hex[513] = {0};
    if (gethostname(host, sizeof(host)-1)) atomic_store(&gh_lost, 1);
    for (size_t i = 0; i < strlen(host); ++i)
        snprintf(host_hex + 2*i, 3, "%02x", (unsigned char)host[i]);
    int n = snprintf(path, sizeof(path), "%s.%ld.jsonl", GH_OUTPUT, (long)getpid());
    if (n < 0 || (size_t)n >= sizeof(path)) { atomic_store(&gh_lost, 1); return; }
    gh_fd = open(path, O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW, 0600);
    if (gh_fd < 0) { atomic_store(&gh_lost, 1); return; }
    /* Prefault all rows before workers start. */
    for (unsigned i = 0; i < GH_CAPACITY; ++i) atomic_init(&gh_rows[i].ready, 0);
    dprintf(gh_fd, "{\"kind\":\"start\",\"schema\":1,\"session\":\"%s\",\"source\":\"%s\",\"host\":\"%s\",\"pid\":%ld,\"capacity\":%u}\n",
            GH_SESSION, GH_SOURCE, host_hex, (long)getpid(), GH_CAPACITY);
}
static void __attribute__((destructor)) gh_finish(void)
{
    atomic_store(&gh_closed, 1);
    unsigned incomplete = atomic_load(&gh_active) != 0;
    unsigned count = atomic_load(&gh_count);
    if (gh_fd < 0) return;
    for (unsigned i = 0; i < count; ++i) {
        struct gh_row *r = &gh_rows[i];
        if (!atomic_load_explicit(&r->ready, memory_order_acquire)) { incomplete++; continue; }
        if (dprintf(gh_fd, "{\"seq\":%u,\"kind\":%u,\"thread\":%llu,\"ns\":%llu,\"a\":%llu,\"b\":%llu,\"c\":%llu,\"d\":%llu}\n",
                    i + 1, r->kind, (unsigned long long)r->thread, (unsigned long long)r->ns,
                    (unsigned long long)r->a, (unsigned long long)r->b,
                    (unsigned long long)r->c, (unsigned long long)r->d) < 0) incomplete++;
    }
    dprintf(gh_fd, "{\"kind\":\"end\",\"events\":%u,\"lost\":%u,\"clock_bad\":%u,\"incomplete\":%u}\n",
            count, atomic_load(&gh_lost), atomic_load(&gh_clock_bad), incomplete);
    close(gh_fd);
}
#endif
