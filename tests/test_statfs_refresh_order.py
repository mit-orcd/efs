#!/usr/bin/env python3
"""K379: interleave the real statfs path after a STATUS copy, without FUSE or a server."""
import os
from pathlib import Path
import subprocess
import tempfile

from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
namespace = (root / 'src/client/efs_fuse/namespace.c').read_text()
placement = (root / 'src/common/placement.c').read_text()
refresh = namespace[namespace.index('/* Refresh node used/quota'):namespace.index('int efs_rc_to_errno(')]
copy = 'memcpy(&r, payload, sizeof(r));'
assert refresh.count(copy) == 1
refresh = refresh.replace(copy, copy + '\n            after_copy(nid);')
capacity = placement[placement.index('static int cap_fits('):]
capacity = capacity[:capacity.index('\n}', capacity.index('uint64_t efs_capacity_logical(')) + 2]

code = r'''
#include "efs/protocol.h"
#include "efs/placement.h"
#include <assert.h>
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef __APPLE__
/* Model the Linux 64-bit output fields (Darwin fsfilcnt_t is 32-bit). */
struct statvfs {
    uint64_t f_bsize, f_frsize, f_blocks, f_bfree, f_bavail, f_files, f_ffree, f_favail, f_namemax;
};
#else
#include <sys/statvfs.h>
#endif
#include <time.h>

static struct {
    pthread_mutex_t lock;
    struct efs_node nodes[EFS_MAX_NODES];
    uint32_t node_count;
} g_client = {.lock = PTHREAD_MUTEX_INITIALIZER, .node_count = 4};

static const char *test;
#define CASE(name) (strcmp(test, name) == 0)
#define UNIT UINT64_C(65536)
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t wake = PTHREAD_COND_INITIALIZER;
static int paused, resume;
static _Thread_local int a;
static _Thread_local uint64_t ms;
static _Thread_local unsigned requests, drops, releases;
struct efs_conn { efs_node_id_t id; };
static struct efs_conn slots[2];

static int tick(clockid_t clock, struct timespec *ts, pthread_mutex_t *reservation)
{
    assert(clock == CLOCK_MONOTONIC);
    if (CASE("locked-clock"))
        assert(pthread_mutex_trylock(reservation) == EBUSY);
    ts->tv_sec = ms / 1000;
    ts->tv_nsec = (ms % 1000) * 1000000;
    return 0;
}
#define clock_gettime(id, ts) tick(id, ts, &ref_mu)

static void after_copy(efs_node_id_t id)
{
    if (!a || id != 1 || paused)
        return;
    pthread_mutex_lock(&gate);
    paused = 1;
    pthread_cond_signal(&wake);
    while (!resume)
        pthread_cond_wait(&wake, &gate);
    pthread_mutex_unlock(&gate);
}

static struct efs_conn *efs_client_conn_get(efs_node_id_t id)
{
    assert(pthread_mutex_trylock(&g_client.lock) == 0);
    pthread_mutex_unlock(&g_client.lock);
    assert(!slots[a].id);
    requests++;
    if (!a && id == 1 && CASE("missing"))
        return NULL;
    slots[a].id = id;
    return &slots[a];
}
static void efs_client_conn_release(efs_node_id_t id, struct efs_conn *conn)
{
    assert(conn == &slots[a] && conn->id == id);
    conn->id = 0;
    releases++;
}
static void efs_client_conn_drop(efs_node_id_t id, struct efs_conn *conn)
{
    assert(conn == &slots[a] && conn->id == id);
    conn->id = 0;
    drops++;
}
int efs_conn_send_msg(struct efs_conn *c, uint8_t type, const void *data, uint32_t len)
{
    assert(c == &slots[a] && type == EFS_MSG_STATUS && !data && !len);
    return 0;
}
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *type, void **data, uint32_t *len)
{
    if (!a && c->id == 1 && CASE("failed"))
        return -1;
    struct efs_msg_status_reply *r = calloc(1, sizeof(*r));
    assert(r);
    int older = (a && (c->id == 1 || (CASE("failed") && c->id == 2))) ||
                (CASE("successive") && ms == 15000 && c->id == 1);
    r->quota = (older ? 128 : 144) * UNIT;
    r->used = (older ? 32 : 39) * UNIT;
    r->capacity_bytes = (older ? 126 : 140) * UNIT;
    r->available_bytes = (older ? 96 : 105) * UNIT;
    r->capacity_valid = !CASE("quota") && !(CASE("fallback") && !older);
    if (CASE("unknown") && c->id == 1)
        r->capacity_valid = r->quota = 0;
    *type = EFS_MSG_STATUS_REPLY;
    *len = sizeof(*r) - (!a && c->id == 1 && CASE("malformed"));
    *data = r;
    return 0;
}
''' + capacity + '\n' + refresh + r'''
static uint64_t read_at(uint64_t when)
{
    struct statvfs st;
    ms = when;
    assert(efs_fuse_statfs("/", &st) == 0);
    assert(st.f_bfree == st.f_bavail && st.f_frsize == 512);
    return st.f_bavail;
}
static uint64_t result_a;
static void *first(void *unused)
{
    (void)unused;
    a = 1;
    result_a = read_at(10000);
    assert(!slots[a].id && releases == 4);
    return NULL;
}
int main(int argc, char **argv)
{
    assert(argc == 2);
    test = argv[1];
    for (unsigned i = 0; i < 4; i++)
        g_client.nodes[i].id = i + 1;
    if (CASE("timer") || CASE("locked-clock") || CASE("successive") || CASE("unknown")) {
        uint64_t want = CASE("unknown") ? 0 : 35840;
        assert(read_at(10000) == want && requests == 4);
        if (CASE("timer"))
            assert(read_at(9999) == want && requests == 4);
        assert(read_at(14999) == want && requests == 4);
        assert(read_at(15000) == (CASE("successive") ? 35072 : want) && requests == 8 && releases == 8);
        return 0;
    }

    pthread_t thread;
    assert(pthread_create(&thread, NULL, first, NULL) == 0);
    pthread_mutex_lock(&gate);
    while (!paused)
        pthread_cond_wait(&wake, &gate);
    pthread_mutex_unlock(&gate);
    assert(slots[1].id == 1);
    assert(read_at(14999) == 0 && !requests); /* No views yet. */
    uint64_t result_b = 0;
    if (CASE("late-reorder"))
        result_b = read_at(15100);
    pthread_mutex_lock(&g_client.lock);
    if (CASE("reorder") || CASE("late-reorder")) {
        struct efs_node tmp = g_client.nodes[0];
        g_client.nodes[0] = g_client.nodes[1];
        g_client.nodes[1] = tmp;
    }
    if (CASE("replace"))
        g_client.nodes[0].id = 5;
    pthread_mutex_unlock(&g_client.lock);
    if (!CASE("ordered") && !CASE("late-reorder"))
        result_b = read_at(15100);
    pthread_mutex_lock(&gate);
    resume = 1;
    pthread_cond_signal(&wake);
    pthread_mutex_unlock(&gate);
    assert(pthread_join(thread, NULL) == 0);
    if (CASE("ordered"))
        result_b = read_at(15100);
    uint64_t result_c = read_at(15400);
    printf("%s B=%llu A=%llu suppressed-C=%llu\n", test,
           (unsigned long long)result_b, (unsigned long long)result_a, (unsigned long long)result_c);
    fflush(stdout);
    int failed = CASE("failed") || CASE("malformed") || CASE("missing");
    assert(requests == 4 && drops == (unsigned)(failed && !CASE("missing")));
    assert(releases == 4u - failed && !slots[0].id);
    assert(result_b == (failed ? 0 : 35840));
    assert(result_a == (failed || CASE("ordered") ? 35072 : 35840));
    assert(result_c == (failed ? 35072 : 35840));
    for (unsigned i = 0; i < 4; i++) {
        struct efs_node *node = &g_client.nodes[i];
        int old = failed && node->id == 1;
        assert(node->used == (old ? 32 : 39) * UNIT && node->quota == (old ? 128 : 144) * UNIT);
        unsigned j = 0;
        while (j < EFS_MAX_NODES && statfs_capacity[j].id != node->id)
            j++;
        assert(j < EFS_MAX_NODES);
        assert(statfs_capacity[j].capacity == (old ? 126 : 140) * UNIT);
        assert(statfs_capacity[j].available == (old ? 96 : 105) * UNIT);
        assert(statfs_capacity[j].valid == (uint64_t)(!CASE("quota") && !CASE("fallback")));
    }
    return 0;
}
'''
cases = ('capacity', 'quota', 'fallback', 'failed', 'malformed', 'missing', 'ordered',
         'reorder', 'late-reorder', 'replace', 'successive', 'unknown', 'timer', 'locked-clock')
with tempfile.TemporaryDirectory(prefix='efs-statfs-') as tmp:
    source = Path(tmp) / 'statfs.c'
    source.write_text(code)
    exe = str(source.with_suffix(''))
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                    *cflags(), '-I' + str(root / 'include'), str(source), '-pthread', '-o', exe], check=True)
    failed = [case for case in cases
              if subprocess.run(wrap() + [exe, case], cwd=tmp, timeout=timeout(5)).returncode]
    if failed:
        raise SystemExit(f'failed statfs cases: {failed}')
print(f'statfs refresh order: {len(cases)} cases PASS')
