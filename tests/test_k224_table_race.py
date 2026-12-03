#!/usr/bin/env python3
"""K224: a call that reads the mount's inode table while another thread adds rows must not touch freed memory.

Production efs_client_truncate, efs_client_lookup("/"), efs_client_stat_local, create_stage_inode (ops.c) and
dcache_account_extra (write.c) on the real local table (metadata.c), sharded as efs-fuse sets it up; the RPCs, the
dirty cache, the lock arrays and what a lookup below "/" calls are stubs. Every iteration builds a fresh table and fills one table of it to one row
below its first slab (reindex: one row past it); the writer then takes it past row 257 (the slab directory moves) and
row 258 (the inode index is freed and rebuilt):

  grow     truncate against a moving slab directory of a shard table (waits inside realloc())
  reindex  truncate against the inode index being freed (waits inside free())
  root     lookup of "/" against the root table growing under another directory's lock
  rootidx  lookup of "/" against the root table's inode index being freed (waits inside free())
  extra    the write path's dirty-chunk count against the same (no forced wait: it queues on the table lock first,
           so only the thread sanitizer sees it every time)
  coalesce the real PUT lookup/grow/reserve decision, including ensure mutation, BUSY and allocation refusal
  held     efs_client_stat_local, which takes both locks: the control
  watch    (Linux) the lock check of sanitizer and fault builds, armed with efs-fuse's own idx_mu_held (main.c):
           a locked read passes, an unlocked read of the root table and of a shard table each end in abort()

The wrapped realloc() / free() park the reader between two calls, free the old block, then wait (at most 2 ms) for two
more calls to finish before the writer stores the new pointer, so a reader that is not kept out uses freed memory in
every iteration. K224_ITERS (default 100) iterations per cell; arguments name cells.
OPS_SOURCE, WRITE_SOURCE, META_SOURCE and MAIN_SOURCE name mutated copies.
On a tree without the fix the harness ends with an error (a cell cannot build or crash), it does not report a red cell:
the mutated copies above are what show a cell failing."""
from pathlib import Path
import os, shlex, shutil, subprocess, sys, tempfile

from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
ops = Path(os.environ.get('OPS_SOURCE', root / 'src/client/ops.c')).read_text()
write = Path(os.environ.get('WRITE_SOURCE', root / 'src/client/write.c')).read_text()
meta = Path(os.environ.get('META_SOURCE', root / 'src/meta/metadata.c'))
main_c = Path(os.environ.get('MAIN_SOURCE', root / 'src/client/efs_fuse/main.c')).read_text()


def function(src, name):
    """The definition of `name`: the first line that starts a function of that name and is not a prototype."""
    at = 0
    while True:
        at = src.index(name + '(', at + 1)
        a = src.rfind('\n', 0, at) + 1
        brace, semi = src.find('{', at), src.find(';', at)
        if src[a].isalpha() and (semi < 0 or brace < semi):
            return src[a:src.index('\n}', a) + 2]


code = r'''
#include "client_internal.h"
#include "efs/kv_key.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#ifdef __linux__
#include <signal.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <unistd.h>
#endif
struct efs_client g_client;
#define EFS_WALK_MAX_COMPS 128
#define EFS_WALK_BATCH_MIN 3
static pthread_mutex_t stripe[EFS_DIR_LOCKS];
void efs_client_ensure_dir_locks(void){}
void efs_client_lock_dir(efs_ino_t i){pthread_mutex_lock(&stripe[efs_ino_lock_slot(i,EFS_DIR_LOCKS)]);}
void efs_client_unlock_dir(efs_ino_t i){pthread_mutex_unlock(&stripe[efs_ino_lock_slot(i,EFS_DIR_LOCKS)]);}
static uint64_t now(void){return 42;}
static void now_ns(uint64_t *s,uint32_t *n){*s=42;*n=0;}
static uint32_t data_chunk_size(void){return 131072;}
uint64_t efs_client_rpc_deadline_ms(void){return 0;}
int efs_client_rpc_past_deadline(void){return 0;}
void efs_client_stage_pin(efs_ino_t i){(void)i;}
void efs_client_stage_unpin(efs_ino_t i){(void)i;}
void efs_client_stage_touch(efs_ino_t i){(void)i;}
void efs_client_map_opened(efs_ino_t i){(void)i;}
void efs_client_mark_ino_dirty(efs_ino_t i){(void)i;}
void efs_rdcache_invalidate(efs_ino_t i,uint32_t c){(void)i;(void)c;}
void efs_dcache_drop_if_clean(efs_ino_t i,uint32_t c){(void)i;(void)c;}
int efs_client_stat_refresh(efs_ino_t i,struct efs_inode *o){(void)i;(void)o;return EFS_ERR_NOT_FOUND;}
/* truncate ends here: the read of the held row is what this test is about */
int efs_client_report_dirty_ino(efs_ino_t i,int w){(void)i;(void)w;return EFS_ERR_IO;}
int efs_client_rpc_getattr(efs_export_id_t e,efs_ino_t i,struct efs_inode *o){(void)e;(void)i;(void)o;return EFS_ERR_IO;}
int efs_client_rpc_setattr(efs_export_id_t e,efs_ino_t i,uint32_t m,uint32_t mo,uid_t u,gid_t g,uint64_t s,uint64_t mt,
 uint32_t mn,uint64_t at,uint32_t an,const uint64_t *x,struct efs_inode *o){(void)e;(void)i;(void)m;(void)mo;(void)u;
 (void)g;(void)s;(void)mt;(void)mn;(void)at;(void)an;(void)x;(void)o;return EFS_ERR_IO;}
static int walk_batch_ancestors(char **c,size_t n,efs_ino_t *p,size_t *i){(void)c;(void)n;(void)p;(void)i;return EFS_ERR_IO;}
int efs_client_rpc_lookup(efs_export_id_t e,efs_ino_t p,const char *n,struct efs_inode *o){(void)e;(void)p;(void)n;(void)o;return EFS_ERR_IO;}
static void adopt_rpc_inode(const struct efs_inode *r){(void)r;}
static void overlay_local_size(struct efs_inode *c,int m){(void)c;(void)m;}
/* one dirty chunk that is not in the chunk table yet */
struct dcache_ent { int dirty, present_extra; };
static struct dcache_ent slot = {1, 0};
static pthread_mutex_t slot_mu = PTHREAD_MUTEX_INITIALIZER;
static uint32_t dcache_slot(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}
static pthread_mutex_t *dcache_mu(uint32_t s){(void)s;return &slot_mu;}
static struct dcache_ent *dcache_find(uint32_t s,efs_ino_t i,uint32_t c){(void)s;(void)i;(void)c;return &slot;}
''' + '\n'.join([function(ops, n) for n in ('create_stage_inode', 'efs_client_stat_local', 'lookup_walk',
                                           'efs_client_lookup', 'resize_file', 'efs_client_truncate')]
                + [function(write, 'dcache_account_extra')]) + r'''
/* ---- the race ---- */
static struct efs_export *tab;      /* the table the writer grows */
static unsigned long reads, done;   /* relaxed on purpose: no happens-before edge between the two threads */
static unsigned long freed_under_race;
static uint64_t ns(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1000000000ull+t.tv_nsec;}
static int park, parked;
/* The reader waits between two calls while the block is freed, so no call straddles the free() itself. */
static void free_between_reads(void *p)
{
    uint64_t end = ns() + 2000000;
    __atomic_store_n(&park, 1, __ATOMIC_RELAXED);
    while (!__atomic_load_n(&parked, __ATOMIC_RELAXED) && ns() < end) { }
    free(p);
    unsigned long at = __atomic_load_n(&reads, __ATOMIC_RELAXED);
    __atomic_store_n(&park, 0, __ATOMIC_RELAXED);
    end = ns() + 2000000;
    while (__atomic_load_n(&reads, __ATOMIC_RELAXED) < at + 2 && ns() < end) { }
    freed_under_race++;
}
static __thread int writer;
static int wait_in_realloc, wait_in_free;
static int coalesce_alloc_refuse;
void *k224_realloc(void *p, size_t n)
{
    if (coalesce_alloc_refuse) return NULL;
    if (writer && wait_in_realloc && p && tab && p == (void *)tab->ino_slabs) {
        size_t old = tab->ino_slab_n * sizeof(struct efs_ino_slab);
        void *q = malloc(n);
        if (!q) abort();
        memcpy(q, p, old < n ? old : n);
        free_between_reads(p);
        return q;
    }
    return realloc(p, n);
}
void k224_free(void *p)
{
    if (writer && wait_in_free && p && tab && p == (void *)tab->ino_keys)
        free_between_reads(p);
    else
        free(p);
}

/* inos congruent to their parent's shard stay on its table; files in the root get a shard of their own */
enum { D = 5, OTHER = 7 };
#define INO(shard, n) ((efs_ino_t)((n) * (1u << EFS_KV_SHARD_BITS) + (shard)))
#define REG (S_IFREG | 0644)
static void make(efs_ino_t ino, efs_ino_t parent, uint32_t mode, unsigned n)
{
    struct efs_inode in = {.ino = ino, .parent = parent, .mode = mode, .nlink = S_ISDIR(mode) ? 2 : 1, .mtime = 100};
    snprintf(in.name, sizeof(in.name), "f%u", n);
    create_stage_inode(parent, in.name, mode, 0, 0, &in, 0);
}

enum cell { GROW, REINDEX, ROOT, ROOTIDX, EXTRA, HELD, CELLS };
static const char *const names[CELLS] = {"grow", "reindex", "root", "rootidx", "extra", "held"};
static enum cell cell;
static efs_ino_t target;
static int stop, failed_reads;

static void *reader(void *arg)
{
    (void)arg;
    while (!__atomic_load_n(&stop, __ATOMIC_RELAXED)) {
        struct efs_inode in;
        int ok = 1;
        while (__atomic_load_n(&park, __ATOMIC_RELAXED)) __atomic_store_n(&parked, 1, __ATOMIC_RELAXED);
        __atomic_store_n(&parked, 0, __ATOMIC_RELAXED);
        switch (cell) {
        case GROW:
        case REINDEX: ok = efs_client_truncate(target, 0) == EFS_ERR_IO; break;
        case ROOT:
        case ROOTIDX: ok = efs_client_lookup("/", &in) == EFS_OK && in.ino == EFS_ROOT_INO; break;
        case EXTRA: slot.present_extra = 0; dcache_account_extra(target, 0); ok = slot.present_extra; break;
        default: ok = efs_client_stat_local(target, &in) == EFS_OK && in.ino == target; break;
        }
        if (!ok) __atomic_add_fetch(&failed_reads, 1, __ATOMIC_RELAXED);
        __atomic_add_fetch(&reads, 1, __ATOMIC_RELAXED);
        __atomic_store_n(&done, 1, __ATOMIC_RELAXED);
    }
    return NULL;
}

static int run(unsigned iters)
{
    unsigned long total = 0, raced = 0;
    for (unsigned it = 0; it < iters; it++) {
        int in_root = cell == ROOT || cell == ROOTIDX || cell == EXTRA;
        int index_only = cell == REINDEX || cell == ROOTIDX;
        efs_export_free(&g_client.export);
        efs_export_init(&g_client.export, 1, "x");
        g_client.export.root.shard_bits = EFS_KV_SHARD_BITS;
        g_client.export.root.shard_count = 1u << EFS_KV_SHARD_BITS;
        /* the writer's directory, on another lock than "/" */
        unsigned n = 1;
        while (efs_ino_lock_slot(INO(D, n), EFS_DIR_LOCKS) == efs_ino_lock_slot(EFS_ROOT_INO, EFS_DIR_LOCKS)) n++;
        efs_ino_t parent = INO(D, n);
        /* root, rootidx, extra: files created in "/" (shard 0) and since moved into that directory */
        unsigned shard = in_root ? 0 : D;
        make(parent, EFS_ROOT_INO, S_IFDIR | 0755, n);
        n++;
        /* the reader's file: its lock differs from the writer's, as for most pairs of files in a directory */
        while (efs_ino_lock_slot(INO(shard, n), EFS_DIR_LOCKS) == efs_ino_lock_slot(parent, EFS_DIR_LOCKS)) n++;
        target = INO(shard, n);
        make(target, parent, REG, n);
        tab = in_root ? &g_client.export : efs_export_shard_tab(&g_client.export, D);
        /* "reindex" and "rootidx" start past the directory's move: only the index is replaced under the reader */
        unsigned full = index_only ? EFS_INO_SLAB_ROWS + 1 : EFS_INO_SLAB_ROWS - 1, last = EFS_INO_SLAB_ROWS + 8;
        while (tab->inode_count < full) { ++n; make(INO(shard, n), parent, REG, n); }
        wait_in_realloc = !index_only;
        wait_in_free = index_only || cell == HELD;
        uint64_t mask = tab->ino_mask, cap = tab->inode_capacity;
        unsigned long freed = freed_under_race;
        pthread_t t;
        __atomic_store_n(&stop, 0, __ATOMIC_RELAXED);
        __atomic_store_n(&done, 0, __ATOMIC_RELAXED);
        if (pthread_create(&t, NULL, reader, NULL)) abort();
        while (!__atomic_load_n(&done, __ATOMIC_RELAXED)) { }
        writer = 1;
        while (tab->inode_count < last) { ++n; make(INO(shard, n), parent, REG, n); }
        writer = 0;
        __atomic_store_n(&stop, 1, __ATOMIC_RELAXED);
        pthread_join(t, NULL);
        /* green for the wrong reason is refused: the structure the cell names must have been replaced */
        if ((!index_only && tab->inode_capacity <= cap) || tab->ino_mask == mask) {
            printf("FAIL %s: iteration %u replaced nothing\n", names[cell], it);
            return 1;
        }
        raced += freed_under_race > freed;
        total = reads;
    }
    printf("%-8s %u iterations, %lu reads, %d failed reads, old block seen freed in %lu\n", names[cell], iters, total,
           failed_reads, raced);
    return failed_reads != 0;
}

#ifdef __linux__
''' + function(main_c, 'idx_mu_held') + r'''
void efs_export_watch(const struct efs_export *ex, int (*held)(void));
/* 0 when an unlocked read of `ino` in a child ends in abort() */
static int unlocked_aborts(efs_ino_t ino)
{
    int st = 0;
    pid_t p = fork();
    if (p < 0) abort();
    if (!p) {
        struct efs_inode in;
        if (!freopen("/dev/null", "w", stderr)) _exit(3);
        efs_export_get_inode(&g_client.export, ino, &in);
        _exit(0);
    }
    if (waitpid(p, &st, 0) != p) abort();
    return !(WIFSIGNALED(st) && WTERMSIG(st) == SIGABRT);
}
static int watch(void)
{
    struct efs_inode in;
    efs_export_free(&g_client.export);
    efs_export_init(&g_client.export, 1, "x");
    g_client.export.root.shard_bits = EFS_KV_SHARD_BITS;
    g_client.export.root.shard_count = 1u << EFS_KV_SHARD_BITS;
    make(INO(D, 1), EFS_ROOT_INO, S_IFDIR | 0755, 1);
    make(INO(D, 2), INO(D, 1), REG, 2);
    efs_export_watch(&g_client.export, idx_mu_held);
    int bad = efs_client_stat_local(INO(D, 2), &in) != EFS_OK || efs_client_stat_local(EFS_ROOT_INO, &in) != EFS_OK;
    bad |= unlocked_aborts(EFS_ROOT_INO) | unlocked_aborts(INO(D, 2));
    efs_export_free(&g_client.export); /* ends the watch */
    efs_export_init(&g_client.export, 1, "x");
    bad |= efs_export_get_inode(&g_client.export, EFS_ROOT_INO, &in) != EFS_OK;
    printf("watch    %s\n", bad ? "FAIL" : "a locked read passes, an unlocked one aborts");
    return bad;
}
#else
static int watch(void) { printf("watch    NOTRUN (Linux only)\n"); return 0; }
#endif
'''
# Extract the actual PUT decision block as well as its actual helpers. The
# boundary stops before the unchanged later chunk installation/RPC work.
a = write.index('    if (!export_chunk_exists(ino, ci')
if write[write.rfind('\n', 0, a - 1) + 1:a].strip() == 'int grow = 0;':
    a = write.rfind('\n', 0, a - 1) + 1
b = write.index('    uint32_t obs_n = 0;', a)
coalesce = r"""
#include <assert.h>
static int ci_held, ci_locks, table_held, table_locks;
static int lookups, grow_reads, reserves, kicks, releases, mutate_at_kick;
static int ci_lock(pthread_mutex_t *mu)
{
    assert(mu == &g_client.idx_mu && !ci_held);
    int rc = pthread_mutex_lock(mu); assert(!rc); ci_held = 1; ci_locks++; return rc;
}
static int ci_unlock(pthread_mutex_t *mu)
{
    assert(mu == &g_client.idx_mu && ci_held); ci_held = 0;
    return pthread_mutex_unlock(mu);
}
void efs_client_table_lock(void) { assert(!ci_held && !table_held); table_held=1; table_locks++; }
void efs_client_table_unlock(void) { assert(!ci_held && table_held); table_held=0; }
static int ci_get(struct efs_export *ex,efs_ino_t ino,uint32_t c,struct efs_chunk_entry *out)
{ assert(ci_held); lookups++; return efs_export_get_chunk(ex,ino,c,out); }
static int ci_grow(const struct efs_export *ex)
{ assert(ci_held); grow_reads++; return efs_export_needs_chunk_grow(ex); }
static int ci_reserve(struct efs_export *ex,uint64_t n)
{ assert(ci_held && table_held && n==4096); reserves++; return efs_export_reserve_chunks(ex,n); }
void efs_client_put_release(uint64_t seq,int landed)
{ assert(!ci_held && !table_held && seq==77 && !landed); releases++; }
void efs_client_stage_evict_kick(void)
{
    assert(!ci_held && !table_held); kicks++;
    if (mutate_at_kick) {
        efs_node_id_t nodes[EFS_NUM_FRAGMENTS]={0};
        uint8_t sums[EFS_NUM_FRAGMENTS][EFS_HASH_SIZE]={{0}};
        assert(efs_export_set_chunk(&g_client.export,999,999,nodes,sums)==EFS_OK);
    }
}
#define pthread_mutex_lock ci_lock
#define pthread_mutex_unlock ci_unlock
#define efs_export_get_chunk ci_get
#define efs_export_needs_chunk_grow ci_grow
#define efs_export_reserve_chunks ci_reserve
""" + function(write,'export_chunk_exists') + '\n' + function(write,'export_reserve_chunks_locked') + '\n' + function(ops,'efs_client_ensure_meta_room') + r"""
static int coalesce_put(efs_ino_t ino,uint32_t ci)
{
    struct { struct { uint64_t seq; } id; } ticket = {{77}};
""" + write[a:b] + r"""
    return EFS_OK;
}
#undef pthread_mutex_lock
#undef pthread_mutex_unlock
#undef efs_export_get_chunk
#undef efs_export_needs_chunk_grow
#undef efs_export_reserve_chunks
static void coalesce_reset(unsigned count)
{
    efs_export_free(&g_client.export); efs_export_init(&g_client.export,1,"coalesce");
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS]={0};
    uint8_t sums[EFS_NUM_FRAGMENTS][EFS_HASH_SIZE]={{0}};
    for(unsigned n=0;n<count;n++)
        assert(efs_export_set_chunk(&g_client.export,10+n,n,nodes,sums)==EFS_OK);
    ci_held=ci_locks=table_held=table_locks=lookups=grow_reads=reserves=kicks=releases=mutate_at_kick=coalesce_alloc_refuse=0;
    g_client.write_readonly=0; g_client.last_err=0;
}
static int coalesce_test(void)
{
    /* Present row: both real reads share one lock. Capacity/index growth
     * remains a hint; no table pointer survives the critical section. */
    coalesce_reset(1); assert(!efs_export_needs_chunk_grow(&g_client.export));
    assert(coalesce_put(10,0)==EFS_OK && ci_locks==1 && lookups==1 && grow_reads==1 && !kicks && !reserves);
    coalesce_reset(16); assert(efs_export_needs_chunk_grow(&g_client.export));
    assert(coalesce_put(10,0)==EFS_OK && ci_locks==2 && table_locks==1 && reserves==1 && !kicks);
    assert(g_client.export.chunk_count==16 && g_client.export.chunk_capacity>=4112);
    /* Missing row with room, and a real table change during ensure. */
    coalesce_reset(1);
    assert(coalesce_put(555,0)==EFS_OK && ci_locks==2 && grow_reads==1 && kicks==1 && !reserves);
    coalesce_reset(15); mutate_at_kick=1;
    assert(coalesce_put(555,0)==EFS_OK && ci_locks==3 && kicks==1 && reserves==1 && table_locks==1);
    assert(g_client.export.chunk_count==16 && g_client.export.chunk_capacity>=4112);
    /* Actual ensure BUSY path releases exactly the existing ticket. */
    coalesce_reset(1); g_client.write_readonly=1;
    assert(coalesce_put(555,0)==EFS_ERR_BUSY && g_client.last_err==EFS_ERR_BUSY);
    assert(ci_locks==1 && releases==1 && !kicks && !grow_reads && !reserves);
    /* Reserve's existing void/ignored-NOMEM policy is preserved. */
    coalesce_reset(16); uint64_t cap=g_client.export.chunk_capacity; coalesce_alloc_refuse=1;
    assert(coalesce_put(10,0)==EFS_OK && reserves==1 && table_locks==1);
    assert(g_client.export.chunk_capacity==cap && g_client.export.chunk_count==16 && !releases);
    coalesce_alloc_refuse=0; assert(!ci_held && !table_held);
    coalesce_reset(0); printf("coalesce real table/order/error/allocation: PASS\n"); return 0;
}
"""
code += coalesce + r'''

int main(int argc, char **argv)
{
    unsigned iters = (unsigned)strtoul(argv[1], NULL, 10);
    pthread_mutex_init(&g_client.idx_mu, NULL);
    for (int i = 0; i < EFS_DIR_LOCKS; i++) pthread_mutex_init(&stripe[i], NULL);
    efs_export_init(&g_client.export, 1, "x");
    int want_coalesce = argc < 3;
    for (int a = 2; a < argc; a++) want_coalesce |= !strcmp(argv[a], "coalesce");
    int bad = want_coalesce ? coalesce_test() : 0, want_watch = argc < 3;
    for (int a = 2; a < argc; a++) want_watch |= !strcmp(argv[a], "watch");
    if (want_watch) { bad |= watch(); fflush(stdout); }
    for (cell = 0; cell < CELLS; cell++) {
        int want = argc < 3;
        for (int a = 2; a < argc; a++) want |= !strcmp(argv[a], names[cell]);
        if (!want) continue;
        reads = 0;
        failed_reads = 0;
        bad |= run(iters);
        fflush(stdout);
    }
    printf("K224 table race: %s\n", bad ? "FAIL" : "PASS");
    return bad;
}
'''
stubs = r'''
void efs_setting_u64(const char *n, unsigned long long v){(void)n;(void)v;}
void efs_telemetry_log(int c, const char *f, ...){(void)c;(void)f;}
int efs_pack_ref_encode(const void *r, unsigned char *o){(void)r;(void)o;return -1;}
'''
d = Path(tempfile.mkdtemp(prefix='efs-k224-'))
try:
    (d / 'test.c').write_text(code)
    (d / 'stubs.c').write_text(stubs)
    cc = shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-D_GNU_SOURCE', '-g', '-O1', '-pthread'] + cflags()
    inc = ['-I' + str(root / x) for x in ('include', 'src/client', 'src/common', 'src/meta', 'deps/blake3')]
    subprocess.run(cc + inc + ['-DEFS_FAULTS=1', '-Drealloc=k224_realloc', '-Dfree=k224_free', '-c', str(meta), '-o', str(d / 'meta.o')],
                   check=True)
    subprocess.run(cc + inc + [str(d / 'test.c'), str(d / 'meta.o'), str(d / 'stubs.c'), '-o', str(d / 'test')],
                   check=True)
    iters = os.environ.get('K224_ITERS', '100')
    subprocess.run(wrap() + [str(d / 'test'), iters] + sys.argv[1:], check=True, timeout=timeout(int(iters) // 2 + 60))
except BaseException:
    print('FAILED k224 source/binary retained:', d, flush=True)
    raise
else:
    shutil.rmtree(d)
