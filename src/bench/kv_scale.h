/* Temporary KV-scale tools (docs/status/2026-12/kv-scale-4b-*.md): the namespace shared by
 * kv_scale_load.c and kv_scale_bench.c. Everything is a function of (files, bigdirs): dirs 0..nbig-1
 * hold BIG_FILES files and are HASHED, the rest are LOCAL with 1..1000 files, log-uniform. All dirs
 * are children of the root, which is HASHED. All mkdirs happen first, then files dir by dir, so inode
 * numbers can be computed without running the creates. */
#ifndef EFS_KV_SCALE_H
#define EFS_KV_SCALE_H

#include "efs/dir_layout.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/meta_apply.h"
#include "efs/opid.h"
#include "efs/session.h"
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

#define BIG_FILES 1000000u
#define T0 1700000000000000000ull
#define SALT 0x6b767363616c6531ull
#define SHARDS 4096u

static const uint8_t UUID[EFS_OPID_UUID_LEN] = {'k', 'v', 's', 'c', 'a', 'l', 'e', 1, 2, 3, 4, 5, 6, 7, 8, 9};

#define OK(x) do { int rc_ = (x); if (rc_ != EFS_OK) { fprintf(stderr, "FAIL %s:%d rc=%d %s\n", \
    __FILE__, __LINE__, rc_, #x); exit(1); } } while (0)

struct plan {
    uint64_t files;
    uint32_t ndirs, nbig;
    uint32_t *size;  /* files in dir i */
    uint64_t *base;  /* global number of dir i's first file; base[ndirs] == files */
    uint64_t *ino;   /* dir inode number */
    uint64_t ndirs_on[SHARDS];
};

static inline uint64_t mix64(uint64_t x)
{
    x += 0x9e3779b97f4a7c15ull;
    x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ull;
    x = (x ^ (x >> 27)) * 0x94d049bb133111ebull;
    return x ^ (x >> 31);
}

static inline double now_s(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

static inline void dir_name(uint32_t i, char *out) { snprintf(out, 16, "d%08u", i); }
static inline void file_name(uint64_t g, char *out) { snprintf(out, 24, "f%012" PRIu64, g); }

/* First inode number of a shard's allocator (init.c load_alloc; the root owns ino 1). */
static inline uint64_t first_ino(uint32_t s)
{
    uint64_t v = s ? s : SHARDS;
    return v == EFS_ROOT_INO ? v + SHARDS : v;
}

static inline void *xmalloc(size_t n)
{
    void *p = malloc(n ? n : 1);
    if (!p) { fprintf(stderr, "FAIL out of memory (%zu bytes)\n", n); exit(1); }
    return p;
}

static inline void plan_build(struct plan *p, uint64_t files, uint32_t nbig)
{
    memset(p, 0, sizeof(*p));
    p->files = files;
    p->nbig = nbig;
    if ((uint64_t)nbig * BIG_FILES > files) { fprintf(stderr, "FAIL too many big dirs\n"); exit(1); }
    size_t cap = nbig + files / 100 + 1024;
    p->size = xmalloc(cap * 4);
    uint64_t left = files - (uint64_t)nbig * BIG_FILES;
    uint32_t n = 0;
    for (; n < nbig; n++) p->size[n] = BIG_FILES;
    while (left) {
        double u = (double)(mix64(n) >> 11) / 9007199254740992.0;
        uint64_t s = (uint64_t)exp(u * log(1001.0));
        if (s < 1) s = 1;
        if (s > 1000) s = 1000;
        if (s > left) s = left;
        if (n == cap) { fprintf(stderr, "FAIL dir cap\n"); exit(1); }
        p->size[n++] = (uint32_t)s;
        left -= s;
    }
    p->ndirs = n;
    p->base = xmalloc((n + 1) * 8ull);
    p->ino = xmalloc(n * 8ull);
    p->base[0] = 0;
    for (uint32_t i = 0; i < n; i++) {
        char name[16];
        dir_name(i, name);
        uint32_t s = efs_kv_mkdir_shard(EFS_ROOT_INO, name, SALT);
        p->ino[i] = first_ino(s) + p->ndirs_on[s]++ * SHARDS;
        p->base[i + 1] = p->base[i] + p->size[i];
    }
}

static inline struct efs_opid_req opid_of(uint64_t seq)
{
    struct efs_opid_req q;
    memset(&q, 0, sizeof(q));
    memcpy(q.id.client_uuid, UUID, sizeof(UUID));
    q.id.session_epoch = 1;
    q.id.seq = seq;
    q.ack = seq - 1;
    return q;
}

/* mkfs, one established session on every shard, HASHED root. Real apply functions only. */
static inline void base_setup(struct efs_kv *kv)
{
    OK(efs_meta_apply_mkfs(kv, T0, SALT, 0, 0));
    OK(efs_session_create(kv, UUID, 1));
    for (uint32_t s = 0; s < SHARDS; s++) OK(efs_session_register_establish(kv, UUID, 1, s));
    OK(efs_meta_dir_begin_split(kv, EFS_ROOT_INO));
    OK(efs_meta_dir_finish_hashed(kv, EFS_ROOT_INO));
}

#endif
