#!/usr/bin/env python3
"""Run the GC pass over real bounded LSM scans. Model only inode decoding and proposals."""
from pathlib import Path
import os, shlex, subprocess, tempfile
from sanitize_env import cflags, timeout, wrap

root = Path(__file__).resolve().parents[1]
host = (root/'src/server/raft_host.c').read_text()
kv = (root/'src/kv/kv_lsm.c').read_text()


def fn(text, name):
    i = text.index(name)
    return text[i:text.index('\n}', i)+2] + '\n'


# Real memtables, source precedence, work cursor and view lock. No segment files.
pre = r'''
#include "kv_lsm_internal.h"
#include "efs/meta_apply.h"
#include "efs/meta_cmd.h"
#include <assert.h>
#include <sched.h>
__thread struct lsm_owner lsm_owned[LSM_OWNER_SLOTS], lsm_reading[LSM_OWNER_SLOTS];
static const struct efs_kv_ops lsm_ops;
static struct { struct kv_mtab mt; } apply_scope;
#define apply_staging(l) 0
#define apply_read_failed(l,rc,k,n) (rc)
#define kv_seg_apply_io_forget() ((void)0)
#define efs_kv_scan_from(...) (abort(),0)
#define kv_seg_first_key(...) (abort(),0)
#define kv_seg_snapshot_excludes(s,...) ((void)(s),abort(),0)
#define kv_seg_excludes(s,...) ((void)(s),abort(),0)
#define kv_seg_iter_open(...) (abort(),0)
#define kv_seg_iter_set_private(...) abort()
#define kv_seg_iter_seek(...) (abort(),0)
#define kv_seg_iter_next(...) (abort(),0)
#define kv_seg_iter_close(it) assert(!(it))
#include "kv_candidates.h"
'''
core = (kv[kv.index('static void ent_free('):kv.index('/* --- live set ')]
        + kv[kv.index('int kv_msrc_advance('):kv.index('/* --- efs_kv_ops ')]
        + fn(kv, 'int efs_kv_lsm_scan_work('))

fixture = r'''
struct stats { uint64_t gc_scan_errors, gc_orphan_seen[2]; };
struct efs_raft_host {
    struct efs_kv *kv;
    struct stats *s;
    int gc_running, orphan_discovery_done[2], gv;
    uint8_t orphan_cursor[2][11], orphan_discovery_cursor[2][EFS_KV_KEY_MAX];
    uint32_t orphan_cursor_len[2], orphan_discovery_len[2];
};
static struct kv_lsm db;
static struct efs_kv store = { .ops=&lsm_ops, .ctx=&db };
static struct stats stats;
static struct efs_raft_host h;
static unsigned gi, yields, proposals;
static uint64_t seen[80], generation[80];
static enum { STILL, MUTATE, STOP } action;
#define rd64be efs_load_be64
#define wr64be efs_store_be64
#define efs_meta_unpack_inode decode
static int decode(const uint8_t *v, uint32_t n, struct efs_meta_row *row)
{
    if (n != 17) return EFS_ERR_PROTO;
    row->ino = rd64be(v); row->generation = rd64be(v+8); row->nlink = v[16];
    return EFS_OK;
}
static int host_gc_propose(struct efs_raft_host *p, uint8_t group,
                           const uint8_t *cmd, uint32_t n)
{
    assert(p == &h && group == gi*2 && n == 17 && cmd[0] == EFS_MD_CMD_ORPHAN_REAP);
    assert(!pthread_rwlock_trywrlock(&db.view_rw));
    assert(!pthread_rwlock_unlock(&db.view_rw));
    assert(proposals < 80);
    seen[proposals] = rd64be(cmd+1); generation[proposals++] = rd64be(cmd+9);
    return EFS_OK;
}
static uint64_t ino(unsigned i) { return 4ull*i + (1-gi); }
static void row_at(struct kv_mtab *mt, unsigned shard, uint64_t id, int links, uint64_t gen)
{
    uint8_t k[11]={(uint8_t)(shard>>8), (uint8_t)shard, EFS_KV_KIND_INODE}, v[17];
    wr64be(k+3,id); wr64be(v,id); wr64be(v+8,gen); v[16]=(uint8_t)links;
    assert(!kv_mtab_set(mt, links == -1 ? KV_OP_DEL : KV_OP_PUT, k,11,v,links == -2 ? 1 : 17));
}
static void row(struct kv_mtab *mt, uint64_t id, int links, uint64_t gen)
{
    row_at(mt,1-gi,id,links,gen);
}
static void marker(unsigned i)
{
    uint8_t k[11]={0, (uint8_t)(gi+1), EFS_KV_KIND_ORPHAN}, v[8];
    wr64be(k+3,ino(i)); wr64be(v,55);
    assert(!kv_mtab_set(&db.pending_mt,KV_OP_PUT,k,11,v,8));
}
static void reset(unsigned n)
{
    kv_mtab_clear(&db.mt); kv_mtab_clear(&db.pending_mt);
    h=(struct efs_raft_host){.kv=&store,.s=&stats,.gc_running=1};
    stats=(struct stats){0}; yields=proposals=0; action=STILL;
    for (unsigned i=1;i<=n;i++) row(&db.mt,ino(i),1,7);
    efs_kv_lsm_scan_stats(NULL,1);
}
void gap(void)
{
    assert(!pthread_rwlock_trywrlock(&db.view_rw));
    yields++;
    if (action==MUTATE && yields==1) {
        /* Compaction removed the exact cursor. A new key sorts immediately
         * after it, a new generation replaces a captured hint, and an
         * earlier inode becomes orphaned with its own ledger marker. */
        kv_mtab_clear(&db.mt);
        row(&db.mt,ino(40),0,55); marker(40);
        row(&db.mt,ino(100),1,9);
        row(&db.mt,ino(256)+2,0,8); row(&db.mt,ino(257),0,12);
    }
    if (action==STOP) __atomic_store_n(&h.gc_running,0,__ATOMIC_RELEASE);
    assert(!pthread_rwlock_unlock(&db.view_rw));
}
int group_view_waiting(int *waiters)
{
    assert(waiters == &h.gv);
    return *waiters;
}
#define sched_yield() do { assert(!h->gv); gap(); } while (0)
#define usleep(usec) do { assert(h->gv && (usec)==500); gap(); } while (0)
'''
gc = (fn(host,'static int gc_gi(')
      + host[host.index('static int host_gc_scan_work('):host.index('static int host_append_close_batched(', host.index('struct orphan_scan {'))]
      + fn(host, 'static void host_gc_orphan_pass('))
cases = r'''
static void pass(void) { host_gc_orphan_pass(&h,(uint8_t)(gi*2),gi+1); }
/* Empty shard prefixes still cost one scan. Crossing them must be
 * bounded and eventually visit the last owned shard. */
static void finish(void)
{
    for (unsigned i=0;i<130 && !h.orphan_discovery_done[gi];i++) pass();
    assert(h.orphan_discovery_done[gi] && !h.orphan_discovery_len[gi]);
}
static void boundaries(void)
{
    reset(0);
    unsigned first=1-gi, last=EFS_KV_SHARD_MASK-gi;
    row_at(&db.mt,first,ino(1),0,1);
    row_at(&db.mt,first+32,ino(2),0,2);
    row_at(&db.mt,last,ino(3),0,3);
    row_at(&db.mt,gi,ino(4),-2,4); /* corrupt row in the other group */
    uint8_t unrelated[11]={0,(uint8_t)first,EFS_KV_KIND_DENTRY};
    for (unsigned i=0;i<5000;i++) {
        wr64be(unrelated+3,i);
        assert(!kv_mtab_set(&db.mt,KV_OP_DEL,unrelated,11,NULL,0));
    }
    pass();
    assert(proposals==1 && h.orphan_discovery_len[gi]==3);
    const uint8_t *p=h.orphan_discovery_cursor[gi];
    assert(!p[0] && p[1]==first+32 && p[2]==EFS_KV_KIND_INODE);
    assert(t_scan_stats.keys==1 && yields==15 && !stats.gc_scan_errors);
    finish();
    assert(proposals==3 && t_scan_stats.keys==3 && !stats.gc_scan_errors);
    for(unsigned i=0;i<3;i++)assert(seen[i]==ino(i+1) && generation[i]==i+1);

    /* Exhaust the hint budget exactly at a shard boundary. The next
     * shard's first key must neither disappear nor be visited twice. */
    reset(0);
    for (unsigned i=1;i<=32;i++) row_at(&db.mt,first,ino(i),0,i);
    row_at(&db.mt,first+2,ino(33),0,33);
    pass();
    assert(proposals==32 && h.orphan_discovery_len[gi]==3);
    assert(h.orphan_discovery_cursor[gi][1]==first+2);
    finish();assert(proposals==33);
    for(unsigned i=0;i<33;i++) assert(seen[i]==ino(i+1) && generation[i]==i+1);
}
static uint64_t cursor(void)
{
    assert(h.orphan_discovery_len[gi]==11 && !h.orphan_discovery_done[gi]);
    return rd64be(h.orphan_discovery_cursor[gi]+3);
}
static void check(void)
{
    reset(5000);
    h.gv = 1; /* foreground waiters must get a gap after every page */
    unsigned ids[]={256,257,4081,4082,5000};
    for (unsigned i=0;i<5;i++) row(&db.mt,ino(ids[i]),0,21);
    pass();
    assert(yields==15 && t_scan_stats.keys==4096 && cursor()==ino(4081));
    assert(proposals==3 && !h.orphan_discovery_len[1-gi]);
    finish();
    assert(proposals==5);
    for (unsigned i=0;i<5;i++) assert(seen[i]==ino(ids[i]) && generation[i]==21);
    pass(); assert(proposals==5 && !stats.gc_scan_errors);

    reset(5000);
    for (unsigned i=1;i<5000;i++) row(&db.pending_mt,ino(i),-1,0);
    row(&db.mt,ino(5000),0,8);
    pass();
    assert(cursor()==ino(4081) && t_scan_stats.tombstones==4096 && !proposals);
    finish(); assert(proposals==1 && seen[0]==ino(5000));

    /* A callback refusal must resume before the first unconsumed live row. */
    reset(600);
    for (unsigned i=240;i<=272;i++) row(&db.mt,ino(i),0,4);
    pass(); assert(proposals==32 && cursor()==ino(271));
    finish(); assert(proposals==33);
    for (unsigned i=0;i<33;i++) assert(seen[i]==ino(240+i));

    reset(600);
    row(&db.mt,ino(100),0,7); action=MUTATE;
    pass();
    assert(!h.orphan_discovery_done[gi] && proposals==3);
    assert(seen[0]==ino(100) && generation[0]==7);
    assert(seen[1]==ino(256)+2 && generation[1]==8 && seen[2]==ino(257));
    pass(); assert(proposals==4 && seen[3]==ino(40) && generation[3]==55);
    assert(stats.gc_orphan_seen[gi]==1);
    kv_mtab_clear(&db.pending_mt);finish();assert(proposals==4);

    /* A later page fails. Discard the whole partial pass, including its cursor. */
    reset(5000); pass(); assert(cursor()==ino(4081));
    row(&db.mt,ino(4100),0,7); row(&db.mt,ino(4500),-2,0);
    pass(); assert(!proposals && stats.gc_scan_errors==1 && cursor()==ino(4081));
    row(&db.mt,ino(4500),1,1);
    finish(); assert(proposals==1 && seen[0]==ino(4100));

    reset(600); action=STOP;
    row(&db.mt,ino(200),0,9);
    pass(); assert(yields==1 && !proposals && !h.orphan_discovery_done[gi]);
    assert(!h.orphan_discovery_len[gi] && !stats.gc_scan_errors);
    reset(0);
}
int main(void)
{
    assert(!pthread_rwlock_init(&db.view_rw,NULL));
    for(gi=0;gi<2;gi++) { boundaries(); check(); }
    assert(!pthread_rwlock_destroy(&db.view_rw));
    puts("orphan discovery: both groups, bounded slices, cursor mutation, tombstones, ledger, cap, failure and stop PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-orphan-discovery-') as tmp:
    c, exe = Path(tmp)/'test.c', Path(tmp)/'test'
    c.write_text(pre + core + fixture + gc + cases)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
        '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror', '-pthread',
        '-I'+str(root/'include'), '-I'+str(root/'src/kv'), str(c), '-o', str(exe)], check=True)
    subprocess.run(wrap() + [str(exe)], check=True, timeout=timeout(10))
