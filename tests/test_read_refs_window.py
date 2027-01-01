#!/usr/bin/env python3
"""Actual zero-copy read cannot expose cached bytes after a failed PUT-window wait."""
from pathlib import Path
import os,subprocess,tempfile
root=Path(__file__).resolve().parents[1];s=(root/'src/client/read.c').read_text();
a=s.index('static int read_round_check(');b=s.index('\n}',s.index('int efs_client_read_refs(',a))+2
ll = (root/'src/client/efs_fuse/ll_run.c').read_text()
ll = ll[ll.index('#define LL_DATA_DEADLINE_MS'):ll.index('\nvoid ll_write_run(')]
code=r'''
#include "client_internal.h"
#include "efs/write_extent.h"
int efs_chunk_size_valid(uint32_t cs){return cs==131072;}
#include <assert.h>
#include <string.h>
struct efs_client g_client;
static int window_rc,pins,unpins,pulls,ready=1,views,view_rc,leased,pull_rc;
static int rdcache_ready(efs_ino_t n,uint32_t ci,uint32_t len){(void)n;(void)ci;(void)len;return ready;}
static uint64_t now_ms, deadline, used_deadline;
static unsigned view_ms;
int efs_client_rpc_past_deadline(void){return deadline && now_ms >= deadline;}
uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
void efs_client_rpc_set_deadline_ms(uint64_t value){deadline=value;}
static uint64_t stats_now_ms(void){return now_ms;}static unsigned char data[131072];
static int seq_note(efs_ino_t i,uint64_t o,size_t n){(void)i;(void)o;return n>=131072u;} /* K401: its own unit */
static uint32_t data_chunk_size(void){return 131072;}
static uint64_t row_epoch,seen;static int opened,refreshed,unpub;
int efs_client_stat_local(efs_ino_t n,struct efs_inode*r)
{(void)n;memset(r,0,sizeof(*r));r->size=262144;r->content_epoch=row_epoch;return EFS_OK;}
int efs_client_data_view(efs_ino_t n,struct efs_inode*r)
{views++;now_ms+=view_ms;used_deadline=deadline;return view_rc ? view_rc : efs_client_stat_local(n,r);}
int efs_client_stage_is_open(efs_ino_t n){(void)n;return leased;}
/* K185: the round check on the refs path. */
int efs_client_epoch_seen(efs_ino_t n,uint64_t *e){(void)n;*e=seen;return EFS_OK;}
int efs_client_ino_has_unpublished_data(efs_ino_t n){(void)n;return unpub;}
void efs_client_map_opened(efs_ino_t n){(void)n;opened++;}
int efs_client_stat_refresh(efs_ino_t n,struct efs_inode *r){(void)n;(void)r;refreshed++;return EFS_OK;}
int efs_client_pull_chunks_range(efs_ino_t n,uint32_t a,uint32_t b){(void)n;(void)a;(void)b;pulls++;return pull_rc;}
static uint64_t map_epoch;
/* K263: conn_pool_size stays 0 here, so every view takes the serial path. */
static int read_size_rc(int rc){return rc;} /* K684: no RPC here ends by time */
__thread uint64_t efs_client_read_began;
__attribute__((weak)) uint64_t efs_wait_now_ms(void){return 0;}
struct efs_conn *efs_client_rpc_getattr_send(efs_ino_t n,efs_node_id_t *id){(void)n;(void)id;assert(0);return NULL;}
int efs_client_rpc_getattr_recv(efs_ino_t n,efs_node_id_t id,struct efs_conn *c,struct efs_inode *r){(void)n;(void)id;(void)c;(void)r;assert(0);return EFS_ERR_NET;}
uint64_t efs_client_map_open_stamp(efs_ino_t n){(void)n;return 0;}
uint64_t efs_client_boot_ms(void){return 1;}
uint64_t efs_client_map_clock(void){return 0;}
void efs_client_map_held(efs_ino_t n,uint32_t a,uint32_t b,uint64_t u){(void)n;(void)a;(void)b;(void)u;}
'''+s[s.index('static uint64_t g_map_asked'):s.index('static void map_asked_done(')]+r'''
static __attribute__((unused)) void read_ahead_group(efs_ino_t n,uint32_t a,uint32_t b){(void)n;(void)a;(void)b;assert(0);}
__thread efs_ino_t efs_client_strict_ino;
int put_win_open_in(efs_ino_t n,uint32_t ci0,uint32_t ci_last){(void)n;assert(ci0<=ci_last);return window_rc;}
int efs_dcache_has(efs_ino_t n,uint32_t ci){(void)n;(void)ci;return 0;}
int efs_export_get_chunk(struct efs_export*e,efs_ino_t n,uint32_t ci,struct efs_chunk_entry*r){(void)e;(void)n;(void)ci;memset(r,0,sizeof(*r));if(map_epoch){r->read_view.count=1;r->read_view.fence_epoch=map_epoch;}return 0;}
static int second_has_spans;
void *efs_rdcache_pin(efs_ino_t n,uint32_t ci,uint32_t len,int single,const uint8_t **p){
 (void)n;(void)len;if(second_has_spans&&ci==1&&!single)return NULL;
 pins++;*p=data;return data;}
void efs_rdcache_unpin(void*p){assert(p==data);unpins++;}
void efs_client_stage_touch(efs_ino_t n){(void)n;}
static void maybe_prefetch(int pf,efs_ino_t n,uint64_t off,uint64_t end){(void)pf;(void)n;(void)off;(void)end;}
/* W77: multi-chunk refs come from one map snapshot, rechecked after pinning. */
static int snapshots,snap_rc,snap_same=1;
int efs_client_map_snapshot(efs_ino_t n,uint32_t a,uint32_t b,uint64_t *k){(void)n;assert(a<b&&b-a<=EFS_PUB_UNIT_MAX);memset(k,0,(b-a)*sizeof(*k));snapshots++;return snap_rc;}
int efs_client_map_snapshot_same(efs_ino_t n,uint32_t a,uint32_t b,const uint64_t *k){(void)n;(void)a;(void)b;(void)k;return snap_same;}
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/uio.h>
#define EFS_METRIC_SCOPE(x) ((void)0)
#define LL_READ_BUF_MAX (16u << 20)
typedef void *fuse_req_t;
typedef uint64_t fuse_ino_t;
struct fuse_file_info { int unused; };
/* K401: the request scope has its own unit (test_k401_prefetch.py). */
struct efs_file_handle { struct efs_read_seq seq; };
static struct efs_file_handle *efs_file_handle(struct fuse_file_info *fi){(void)fi;return NULL;}
void efs_read_seq_request(struct efs_read_seq *q){(void)q;}
struct efs_delegation_use { void *file; int shared, owned, held, reading; };
__thread int efs_client_read_right;
int efs_client_session_usable(uint64_t age) { (void)age; return EFS_OK; }
int efs_dcache_trace_on(void) { return 0; }
static int delegation_error, delegation_shared, delegation_depth;
static unsigned delegation_ms;
static int efs_delegation_enter(struct fuse_file_info *fi, struct efs_delegation_use *use)
{(void)fi;assert(deadline);now_ms+=delegation_ms;if(delegation_error)return delegation_error;
 use->shared=delegation_shared;use->held=1;delegation_depth++;return EFS_OK;}
static void efs_delegation_leave(struct efs_delegation_use *use)
{if(use->held){assert(delegation_depth==1);delegation_depth--;}}
static int efs_rc_to_errno(int rc){return rc ? -EIO : 0;}

static fuse_req_t t_req;static uint64_t ll_t0;
__thread int (*efs_client_read_killed)(void);
static int fuse_req_killed(fuse_req_t r){(void)r;return 0;} /* K559; the wait: test_k559_read_retry.py */
static int err, copies, replies, sliced;
static uint64_t copy_deadline;
static int virt_kind(fuse_ino_t ino){(void)ino;return 0;}
int efs_client_session_fenced(void){return 0;} /* D92: cased in delegation_lifetime.py */
static int fuse_odirect_unaligned(struct fuse_file_info *fi, off_t off, size_t n)
{(void)fi;(void)off;(void)n;return 0;}
static efs_ino_t efs_file_ino(struct fuse_file_info *fi, efs_ino_t ino)
{(void)fi;return ino;}
static void fuse_reply_iov(fuse_req_t req,const struct iovec *iov,int n)
{(void)req;
 if(sliced){
  assert(n==1 && iov[0].iov_base==data+47008 && iov[0].iov_len==47008);
 }else assert(n>0&&iov[0].iov_base==data);
 replies++;}
static void fuse_reply_err(fuse_req_t req,int result){(void)req;err=result;}
static void fuse_reply_buf(fuse_req_t req,const char *buf,size_t n)
{(void)req;(void)buf;assert(n==1);replies++;}
static char *reply_buffer_get(int which,size_t n){(void)which;(void)n;return (char *)data;}
static int efs_fuse_read_ino(fuse_ino_t ino,char *buf,size_t size,off_t off,
                            struct fuse_file_info *fi)
{(void)ino;(void)buf;(void)size;(void)off;(void)fi;copies++;copy_deadline=deadline;return 1;}
'''+s[a:b]+"\n"+ll+r'''
int main(void){struct efs_read_ref refs[2];pthread_mutex_init(&g_client.idx_mu,NULL);memset(refs,0x5a,sizeof(refs));struct efs_read_ref saved[2];memcpy(saved,refs,sizeof(refs));
 assert(efs_client_read_refs(42,0,131072,NULL,2)==EFS_ERR_INVAL&&!pins);
 assert(efs_client_read_refs(42,0,131072,refs,-1)==EFS_ERR_INVAL&&!pins);
 assert(!efs_client_read_refs(42,UINT64_MAX-131071,131072,refs,2)&&!pins);
 assert(!efs_client_read_refs(42,(uint64_t)UINT32_MAX*131072,131072,refs,2)&&!pins);
 ready=0;assert(!efs_client_read_refs(42,0,131072,refs,2)&&!pulls&&!pins);ready=1;
 window_rc=1;assert(efs_client_read_refs(42,0,131072,refs,2)==0&&!pins&&!memcmp(saved,refs,sizeof(refs))); /* K473: beside a PUT the copy path reads */
 window_rc=0;assert(efs_client_read_refs(42,0,262144,refs,2)==2&&pins==2&&!unpins&&refs[0].data==data&&refs[1].len==131072);for(int i=0;i<2;i++)efs_rdcache_unpin(refs[i].pin);assert(unpins==2);
 /* Each aligned cache hit still needs a current size and map. */
 int before=pulls,v0=views,p1=pins;
 assert(efs_client_read_refs(42,0,262144,refs,2)==2&&pulls==before+1&&views==v0+1);
 for(int i=0;i<2;i++)efs_rdcache_unpin(refs[i].pin);
 view_rc=EFS_ERR_NET;assert(efs_client_read_refs(42,0,131072,refs,2)==EFS_ERR_NET&&pins==p1+2&&pulls==before+1);
 view_rc=EFS_ERR_NOT_FOUND;leased=1;assert(!efs_client_read_refs(42,0,131072,refs,2)&&pins==p1+2);
 view_rc=EFS_OK;leased=0;pull_rc=EFS_ERR_BUSY;
 assert(efs_client_read_refs(42,0,131072,refs,2)==EFS_ERR_BUSY&&pins==p1+2);
 pull_rc=EFS_OK;
 /* W77: no snapshot, no refs; a snapshot that moved under the pins releases them. */
 int s0=snapshots,u0=unpins,p0=pins;assert(s0>0);
 snap_rc=EFS_ERR_BUSY;assert(!efs_client_read_refs(42,0,262144,refs,2)&&snapshots==s0+1&&pins==p0);snap_rc=EFS_OK;
 snap_same=0;assert(!efs_client_read_refs(42,0,262144,refs,2)&&pins==p0+2&&unpins==u0+2);snap_same=1;
 /* K185: a size older than the newest epoch seen, or a mapping older than
  * the size, releases the pins; the copy path judges and retries. With
  * unpublished data (K195) an old size still releases them, without a refresh;
  * its own older mapping (i==3) stands. */
 for(int i=0;i<4;i++){row_epoch=i<2?0:3;seen=i<2?2:3;map_epoch=i<2?0:2;unpub=i&1;opened=refreshed=0;p0=pins;u0=unpins;
  int got=efs_client_read_refs(42,0,262144,refs,2);
  if(i==3){assert(got==2&&!opened&&!refreshed);for(int j=0;j<2;j++)efs_rdcache_unpin(refs[j].pin);}
  else assert(!got&&pins==p0+2&&unpins==u0+2&&opened==1&&refreshed==(i==0));}
 unpub=0;row_epoch=seen=map_epoch=3;opened=0;assert(efs_client_read_refs(42,0,262144,refs,2)==2&&!opened);for(int i=0;i<2;i++)efs_rdcache_unpin(refs[i].pin);
 /* A published span is eligible for a single pin. A two-chunk read
  * must drop its first pin before falling back to the K262 path. */
 second_has_spans=1;p0=pins;u0=unpins;
 assert(!efs_client_read_refs(42,0,262144,refs,2)&&pins==p0+1&&unpins==u0+1);
 assert(efs_client_read_refs(42,131072,47008,refs,1)==1&&refs[0].len==47008);
 efs_rdcache_unpin(refs[0].pin);second_has_spans=0;
 /* Only one chunk may be sliced outside the K262 read span. */
 p0=pins;u0=unpins;v0=views;
 assert(efs_client_read_refs(42,131055,47008,refs,2)==0&&views==v0&&pins==p0);
 assert(efs_client_read_refs(42,65535,65537,refs,1)==1&&refs[0].data==data+65535&&refs[0].len==65537);
 efs_rdcache_unpin(refs[0].pin);
 assert(efs_client_read_refs(42,262143,1,refs,1)==1&&refs[0].data==data+131071&&refs[0].len==1);
 efs_rdcache_unpin(refs[0].pin);
 assert(!efs_client_read_refs(42,262143,2,refs,2)&&pins==p0+2);
 window_rc=1;assert(!efs_client_read_refs(42,47008,47008,refs,2)&&pins==p0+2);window_rc=0;
 sliced=1;ll_read(NULL,42,47008,47008,NULL);
 assert(!err&&!copies&&replies==1&&pins==p0+3&&unpins==u0+3);
 sliced=0;ll_read(NULL,42,47008,131055,NULL);
 assert(!err&&copies==1&&replies==2&&pins==p0+3&&unpins==u0+3);
 copies=replies=0;
 /* The actual FUSE entry point owns one deadline and preserves the
  * caller's earlier deadline across both fast and copying paths. */
 view_rc=EFS_ERR_IO;deadline=0;now_ms=100;view_ms=200;
 ll_read(NULL,42,131072,0,NULL);
 assert(err==EIO&&!copies&&!replies&&used_deadline==16100&&!deadline);
 view_rc=EFS_OK;snap_same=0;deadline=1000;now_ms=100;err=0;
 ll_read(NULL,42,262144,0,NULL);
 assert(!err&&copies==1&&replies==1&&copy_deadline==1000&&deadline==1000);
 snap_same=1;deadline=350;now_ms=100;view_ms=300;err=0;u0=unpins;p0=pins;
 ll_read(NULL,42,131072,0,NULL);
 assert(err==EIO&&copies==1&&replies==1&&deadline==350&&pins-p0==unpins-u0);
 assert(!delegation_depth&&!efs_client_strict_ino);
 deadline=0;now_ms=100;view_ms=0;delegation_ms=16001;err=0;
 ll_read(NULL,42,131072,0,NULL);
 assert(err==EIO&&copies==1&&!deadline&&!delegation_depth);
 delegation_ms=0;delegation_error=EFS_ERR_IO;err=0;
 ll_read(NULL,42,131072,0,NULL);
 assert(err==EIO&&copies==1&&!deadline&&!delegation_depth);
 delegation_error=0;delegation_shared=1;err=0;
 ll_read(NULL,42,131072,0,NULL);
 assert(!err&&copies==2&&!deadline&&!delegation_depth&&!efs_client_strict_ino);
 /* K684: a size not reached is left to the copy path, once, also when the 16 s are used up; it is not EIO here. */
 delegation_shared=0;view_rc=EFS_ERR_NET;view_ms=17000;deadline=0;now_ms=100;err=0;
 ll_read(NULL,42,131072,0,NULL);
 assert(copies==3&&!deadline&&!delegation_depth); /* this copy path waits for nothing: the mounted cell has its bytes */

 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-read-refs-') as d:
 p=Path(d)/'t.c';p.write_text(code)
 subprocess.run(['cc','-std=gnu11','-pthread','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True,timeout=5)
print('read refs: failed PUT-window waits reject cache pins and preserve outputs; successful pins released; aligned cache hits revalidate authority; one-snapshot refs PASS')

# K263: a cached sequential read asks GETATTR and GETCHUNKS at the same time, and never mixes two views. The same
# source up to read_open_view(); each RPC costs one tick of a fake clock from the moment it is sent, so the ticks of one
# call are its serial waits: 2 before the change, 1 after.
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sanitize_env import cflags, wrap
a = s.index('static int read_round_check(')
b = s.index('\n}', s.index('static int read_open_view(')) + 2
ops = (root / 'src/client/ops.c').read_text()
def ops_part(head, end='\n}'):
    i = ops.index(head)
    return ops[i:ops.index(end, i) + len(end)] + '\n'
pull = (ops_part('struct pull_absent {', '\n};') + ops_part('static uint32_t pull_group_end(') +
        ops_part('static int pull_chunks_range('))

code = r'''
#include "client_internal.h"
#include <assert.h>
static int read_size_rc(int rc){return rc;} /* K684: no RPC here ends by time */
#include <pthread.h>
#include <stdio.h>
#include <string.h>

struct efs_client g_client;
__thread efs_ino_t efs_client_strict_ino;
__thread int efs_client_read_right; /* K668: not set here; test_k668_view_kept.py and test_k668_stale_read.py */
int efs_client_session_usable(uint64_t age) { (void)age; return EFS_OK; }
int efs_dcache_trace_on(void) { return 0; }
static uint32_t data_chunk_size(void) { return 131072; }
#define MIB 1048576ull

/* The server: one row; each view of it can be made to differ. map_ver is what GETCHUNKS answers: the revision at
 * which its mappings were true. */
struct view { uint64_t size, epoch, gen, rev; };
static const struct view first = {8 * MIB, 3, 7, 5};
#define NROWS 1024
static __thread struct { efs_ino_t ino; uint64_t snap, ver; } rows[NROWS];
static uint64_t snaps;
static __thread uint64_t map_ver, note_in_flight;
static __thread int replace_in_recv, helds, aheads, ahead_lost;
static void read_known_note(efs_ino_t, uint64_t, const struct efs_inode *);
static uint64_t boot = 1; /* efs_client_boot_ms(), planted */
uint64_t efs_client_boot_ms(void) { return boot; }
static __thread struct view attr_view, serial_view; /* paired GETATTR; the serial fallback */
static __thread uint64_t map_epoch;                 /* authority epoch of the GETCHUNKS reply */
static __thread int attr_rc, map_rc, send_fail, serial_rc, unpublished, leased;
static __thread uint64_t stamp, seen, now, arrives;
static __thread int sends, recvs, serials, pulls, late; /* late: sent after the GETATTR reply was in */
static __thread uint32_t pull_end;
static __thread char held;

static void fill(struct efs_inode *r, const struct view *v)
{
    memset(r, 0, sizeof(*r));
    r->size = v->size;
    r->content_epoch = v->epoch;
    r->generation = v->gen;
    r->revision = v->rev;
    if (v->epoch > seen)
        seen = v->epoch;
}
int efs_client_data_view(efs_ino_t n, struct efs_inode *r)
{
    (void)n;
    serials++;
    now++;
    if (serial_rc)
        return serial_rc;
    fill(r, &serial_view);
    return EFS_OK;
}
struct efs_conn *efs_client_rpc_getattr_send(efs_ino_t n, efs_node_id_t *nid)
{
    (void)n;
    *nid = 1;
    if (send_fail)
        return NULL;
    sends++;
    arrives = now + 1;
    return (struct efs_conn *)&held;
}
int efs_client_rpc_getattr_recv(efs_ino_t n, efs_node_id_t nid, struct efs_conn *c, struct efs_inode *r)
{
    (void)n;
    assert(nid == 1 && c == (struct efs_conn *)&held);
    recvs++;
    if (now < arrives)
        now = arrives;
    if (replace_in_recv) /* a local write replaced a held row while GETATTR was out */
        rows[replace_in_recv].snap = 0;
    if (attr_rc)
        return attr_rc;
    fill(r, &attr_view);
    return EFS_OK;
}
int efs_client_rpc_getchunks(efs_export_id_t x, efs_ino_t n, uint32_t lo, struct efs_chunk_rec *recs, uint32_t *count)
{
    (void)x;
    assert(*count);
    pulls++;
    late += sends && sends == recvs;
    pull_end = lo + *count;
    now++;
    if (map_rc)
        return map_rc;
    if (map_epoch > seen)
        seen = map_epoch;
    for (uint32_t i = 0; i < *count; i++) {
        memset(&recs[i], 0, sizeof(recs[i]));
        recs[i].ino = n;
        recs[i].chunk_index = lo + i;
    }
    if (note_in_flight) { /* another thread's GETATTR is noted while this request is out */
        struct view v = attr_view;
        struct efs_inode r;
        v.rev = attr_view.rev = note_in_flight;
        note_in_flight = 0;
        fill(&r, &v);
        read_known_note(n, stamp, &r);
    }
    return EFS_OK;
}
static uint64_t apply_chunk_recs(efs_ino_t n, const struct efs_chunk_rec *recs, uint32_t count, uint64_t asked,
                                 void *ab, int *norow)
{
    (void)asked; (void)ab; (void)norow;
    uint64_t snap = __atomic_add_fetch(&snaps, 1, __ATOMIC_RELAXED);
    for (uint32_t i = 0; i < count; i++) {
        uint32_t ci = recs[i].chunk_index;
        assert(ci < NROWS);
        rows[ci].ino = n;
        rows[ci].snap = snap;
        rows[ci].ver = map_ver;
    }
    return snap;
}
static void map_snapshot(efs_ino_t n, uint32_t lo, uint32_t hi, uint64_t *k) { (void)n; memset(k, 0, (hi - lo) * sizeof(*k)); }
static void map_drop_absent(efs_ino_t n, uint32_t lo, uint32_t hi, const struct efs_chunk_rec *r, uint32_t c,
                            uint32_t asked, const uint64_t *before, uint64_t seq)
{ (void)n; (void)lo; (void)hi; (void)r; (void)c; (void)asked; (void)before; (void)seq; }
uint64_t efs_client_seq_next(void) { return 1; }
static int chunk_rec_valid(const struct efs_chunk_rec *r) { (void)r; return EFS_OK; }
static void pull_absent_mark(void *ab, uint32_t lo, uint32_t hi) { (void)ab; (void)lo; (void)hi; }
static uint64_t map_fresh_now_us(void) { return 1; }
static void map_fresh_mark(efs_ino_t n, uint32_t lo, uint32_t hi, uint64_t us) { (void)n; (void)lo; (void)hi; (void)us; }
int efs_client_rpc_past_deadline(void) { return 0; }
uint64_t efs_client_map_clock(void) { return 1; }
void efs_client_map_held(efs_ino_t n, uint32_t lo, uint32_t hi, uint64_t us) { (void)n; (void)us; assert(lo < hi); helds++; }
int efs_client_pull_chunks_range(efs_ino_t n, uint32_t lo, uint32_t hi);
/* (d): the real one queues; here it runs at once unless the case holds it back. */
''' + s[s.index('static uint64_t g_map_asked'):s.index('/* A pool batch owns its jobs', s.index('static uint64_t g_map_asked'))] + r'''
static void read_ahead_group(efs_ino_t n, uint32_t lo, uint32_t hi)
{
    aheads++;
    if (!ahead_lost) {
        uint64_t t = now;
        assert(efs_client_pull_chunks_range(n, lo, hi) == EFS_OK);
        now = t; /* it is not the reader's wait */
    }
    map_asked_done(n, lo); /* as the job or the drop does */
}
int efs_client_epoch_seen(efs_ino_t n, uint64_t *e) { (void)n; *e = seen; return EFS_OK; }
int efs_client_ino_has_unpublished_data(efs_ino_t n) { (void)n; return unpublished; }
uint64_t efs_client_map_open_stamp(efs_ino_t n) { (void)n; return stamp; }
void efs_client_map_opened(efs_ino_t n) { (void)n; stamp++; }
int efs_client_stage_is_open(efs_ino_t n) { (void)n; return leased; }
int efs_client_stat_local(efs_ino_t n, struct efs_inode *r) { (void)n; fill(r, &first); r->nlink = 0; return EFS_OK; }
int efs_client_stat_refresh(efs_ino_t n, struct efs_inode *r) { return efs_client_stat_local(n, r); }
int efs_export_get_chunk(struct efs_export *e, efs_ino_t n, uint32_t ci, struct efs_chunk_entry *r)
{
    (void)e;
    if (ci >= NROWS || rows[ci].ino != n)
        return -1;
    memset(r, 0, sizeof(*r));
    r->map_snap = rows[ci].snap;
    return 0;
}
''' + s[a:b] + pull + r'''
int efs_client_pull_chunks_range(efs_ino_t n, uint32_t lo, uint32_t hi) { return pull_chunks_range(n, lo, hi, NULL); }

static __thread efs_ino_t ino = 42;
static __thread struct efs_inode row;
static __thread int was_leased;

/* A reader that has read [0, 1 MiB) of an 8 MiB file once; then everything is quiet. */
static void warm(void)
{
    attr_view = serial_view = first;
    map_epoch = first.epoch;
    attr_rc = map_rc = send_fail = serial_rc = unpublished = leased = 0;
    map_ver = first.rev;
    note_in_flight = 0;
    replace_in_recv = ahead_lost = 0;
    memset(rows, 0, sizeof(rows));
    stamp++;
    seen = 0;
    assert(read_open_view(ino, 0, MIB, &row, &was_leased) == EFS_OK);
    now = 0;
    sends = recvs = serials = pulls = late = helds = aheads = 0;
}
static int next(uint64_t off) { return read_open_view(ino, off, MIB, &row, &was_leased); }
/* The pair was asked and refused, and the serial sequence answered. */
static void refused(void)
{
    assert(next(MIB) == EFS_OK && sends == 1 && recvs == 1 && serials == 1);
    assert(row.size == serial_view.size && row.content_epoch == serial_view.epoch);
}

static void cases(void)
{
    warm();
    assert(next(MIB) == EFS_OK);
    printf("cached sequential read: %llu serial waits\n", (unsigned long long)now);
    assert(now == 1 && sends == 1 && recvs == 1 && !serials && pulls == 1 && pull_end == 16 && row.size == first.size);

    /* Kept serial: first read after an open, unpublished data, a range reaching past the known size, shared mode. */
    warm(); stamp++; assert(next(MIB) == EFS_OK && !sends && serials == 1 && now == 2);
    warm(); unpublished = 1; assert(next(MIB) == EFS_OK && !sends && serials == 1);
    warm(); efs_client_strict_ino = ino; assert(next(MIB) == EFS_OK && !sends); efs_client_strict_ino = 0;
    /* A peer appended: only the serial order (size, then mappings) may read past the old end. */
    warm(); attr_view.size = serial_view.size = 9 * MIB;
    assert(next(8 * MIB) == EFS_OK && !sends && serials == 1 && pull_end == 72 && row.size == 9 * MIB);
    assert(next(7 * MIB) == EFS_OK && sends == 1 && serials == 1); /* and the new size is known now */

    /* Growth between the two replies leaves a range inside the known size as it was. */
    warm(); attr_view.size = 9 * MIB; assert(next(MIB) == EFS_OK && !serials && row.size == 9 * MIB);

    /* Truncate before GETATTR: shorter size, new epoch. The serial sequence clamps, and ends at EOF. */
    warm(); attr_view = serial_view = (struct view){MIB + 131072, 4, 7};
    refused(); assert(pull_end == 9);
    warm(); attr_view = serial_view = (struct view){0, 4, 7};
    refused(); assert(pulls == 1);
    /* Truncate (and regrowth) seen by GETCHUNKS only: GETATTR was answered first. */
    warm(); map_epoch = 4; serial_view.epoch = 4; refused();
    /* Truncate and regrowth seen by GETATTR only. */
    warm(); attr_view.epoch = serial_view.epoch = 4; refused();
    /* A size below the range in an unchanged epoch is not trusted either. */
    warm(); attr_view.size = serial_view.size = MIB; refused();
    warm(); attr_view.gen = serial_view.gen = 8; refused();

    /* Either call fails: the serial sequence decides what read() gets. */
    warm(); map_rc = EFS_ERR_BUSY;
    assert(next(MIB) == EFS_ERR_BUSY && sends == 1 && recvs == 1 && serials == 1);
    warm(); attr_rc = EFS_ERR_NET; refused();
    warm(); send_fail = 1; assert(next(MIB) == EFS_OK && !recvs && serials == 1);
    warm(); attr_rc = serial_rc = EFS_ERR_NOT_FOUND;
    assert(next(MIB) == EFS_ERR_NOT_FOUND && recvs == 1);
    warm(); attr_rc = serial_rc = EFS_ERR_NOT_FOUND; leased = 1;
    assert(next(MIB) == EFS_OK && was_leased && recvs == 1);

    /* Files of one directory share the low 12 bits of their numbers: each keeps its own known view. */
    warm(); ino = 42 + 4096; assert(next(MIB) == EFS_OK && !sends && serials == 1);
    ino = 42; assert(next(MIB) == EFS_OK && sends == 1 && serials == 1);

    /* A pool too small to hold a second connection per pair stays serial. */
    int pool = g_client.conn_pool_size;
    g_client.conn_pool_size = 2; warm(); assert(next(MIB) == EFS_OK && !sends && serials == 1);
    g_client.conn_pool_size = pool;
}

/* The rows of [ci, ci + 8) are those of the file at the revision the view returned. */
static void current(uint32_t ci)
{
    for (uint32_t i = ci; i < ci + 8; i++)
        assert(rows[i].ino == ino && rows[i].ver == row.revision);
}
static void publish(void) { attr_view.rev++; serial_view.rev++; map_ver++; }

/* K263 (c): mappings already held are not asked for again while GETATTR returns the view they were pulled under. */
static void cases_held(void)
{
    warm();
    assert(next(0) == EFS_OK);
    printf("cached read of a window already held: %d GETCHUNKS\n", pulls);
    assert(!pulls && now == 1 && sends == 1 && recvs == 1 && !serials && helds == 1);

    /* A rewrite, span fold or pack switch moves revision only: GETATTR, then GETCHUNKS; then quiet again. */
    warm(); publish();
    assert(next(0) == EFS_OK && pulls == 1 && now == 2 && !serials && !helds); current(0);
    assert(next(0) == EFS_OK && pulls == 2 && now == 3); current(0); /* both once more, then GETATTR alone */
    assert(next(0) == EFS_OK && pulls == 2 && now == 4 && helds == 1); current(0);
    /* A file that changes before every read of rows already held: only the first of them waits for GETATTR and then
     * for GETCHUNKS; the next ones send both at once. */
    warm();
    for (int i = 0; i < 6; i++) {
        publish();
        assert(next(0) == EFS_OK);
        current(0);
    }
    printf("file changed before each of 6 reads: %d GETCHUNKS sent after the GETATTR reply\n", late);
    assert(late == 1 && pulls == 6 && !serials);
    /* Truncate and regrowth, and a reused inode number: the serial sequence. */
    warm(); attr_view.epoch = serial_view.epoch = 4;
    assert(next(0) == EFS_OK && pulls == 1 && serials == 1);
    warm(); attr_view.gen = serial_view.gen = 8;
    assert(next(0) == EFS_OK && pulls == 1 && serials == 1);
    /* A row gone (hole, evicted) or changed by this client is asked for. */
    warm(); rows[3].ino = 0; assert(next(0) == EFS_OK && pulls == 1);
    warm(); rows[3].snap = 0; assert(next(0) == EFS_OK && pulls == 1);
    warm(); replace_in_recv = 3; assert(next(0) == EFS_OK && pulls == 1 && !helds);
    /* The open fence. */
    warm(); stamp++; assert(next(0) == EFS_OK && pulls == 1 && serials == 1);
    /* A publication between the two replies of a pair: GETATTR shows it, the mappings do not. The tag is the view held
     * before the request, so the next read asks. */
    warm(); attr_view.rev = 6; assert(next(MIB) == EFS_OK && pulls == 1);
    map_ver = 6; serial_view.rev = 6;
    assert(next(2 * MIB) == EFS_OK && pulls == 2);       /* finds the file quiet */
    assert(next(MIB) == EFS_OK && pulls == 3); current(8); /* the older rows are asked for again */
    /* The same when another thread's newer GETATTR lands while the request is out. */
    warm(); note_in_flight = 6; assert(next(MIB) == EFS_OK && pulls == 1);
    serial_view.rev = map_ver = 6;
    assert(next(2 * MIB) == EFS_OK && pulls == 2);       /* finds the file quiet */
    assert(next(MIB) == EFS_OK && pulls == 3); current(8); /* the older rows are asked for again */
    /* An append completion moves the size and not revision: mappings pulled when the file was shorter are asked again. */
    warm(); stamp++; serial_view.size = attr_view.size = MIB / 2;
    assert(next(0) == EFS_OK && serials == 1 && pulls == 1);
    assert(efs_client_pull_chunks_range(ino, 0, 8) == EFS_OK); /* a prefetch got rows past that size */
    serial_view.size = attr_view.size = 8 * MIB; assert(next(2 * MIB) == EFS_OK);
    pulls = 0; assert(next(0) == EFS_OK && pulls == 1);
    /* A file another mount keeps appending to is paired every time, as before. */
    warm();
    for (int i = 1; i <= 5; i++) {
        publish();
        attr_view.size += MIB; serial_view.size += MIB;
        assert(next((uint64_t)i * MIB) == EFS_OK);
    }
    assert(now == 5 && pulls == 5 && !serials && !aheads);
}

/* K263 (d): one request per chunk group, ahead of a reader of a file that does not change. */
static void cases_ahead(void);
/* K675: a kept view answers however old it is; nothing asks the member again for the file's attributes by time. */
static void cases_age(void)
{
    warm();
    stamp++;
    serial_view = (struct view){4 * MIB, 3, 7, 4};
    map_ver = 4;
    boot = 1000;
    assert(next(0) == EFS_OK && row.revision == 4);
    current(0);
    sends = serials = 0;
    for (boot = 1400; boot < 100000; boot += 9000) {
        efs_client_read_right = 1;
        assert(next(0) == EFS_OK && efs_client_read_right == 2 && !sends && !serials && row.revision == 4);
    }
    efs_client_read_right = 0;
    puts("K675: a kept view answers however old it is PASS");
}
static void cases_ahead(void)
{
    const struct view big = {64 * MIB, 3, 7, 5};
    warm();
    attr_view = serial_view = big;
    stamp++;
    for (int i = 0; i < 8; i++)
        assert(next((uint64_t)i * MIB) == EFS_OK);
    pulls = 0;
    for (int i = 8; i < 24; i++) {
        assert(next((uint64_t)i * MIB) == EFS_OK);
        current((uint32_t)i * 8);
    }
    printf("cached sequential read of 16 MiB: %d GETCHUNKS\n", pulls);
    assert(pulls == 2 && now);
    /* Still in flight when the reader gets there: asked once, and the reader asks for itself. */
    warm();
    attr_view = serial_view = big;
    stamp++;
    ahead_lost = 1;
    for (int i = 0; i < 8; i++)
        assert(next((uint64_t)i * MIB) == EFS_OK);
    assert(aheads == 1);
}

static void *reader(void *arg)
{
    ino = 100 + (efs_ino_t)(uintptr_t)arg % 2; /* two files, each read by two threads */
    for (int i = 0; i < 2000; i++) {
        warm();
        assert(next(MIB) == EFS_OK && sends == recvs);
        assert(next(0) == EFS_OK && sends == recvs);
    }
    return NULL;
}

int main(void)
{
    pthread_mutex_init(&g_client.idx_mu, NULL);
    g_client.conn_pool_size = 64;
    cases();
    cases_held();
    cases_age();
    cases_ahead();
    pthread_t t[4];
    for (int i = 0; i < 4; i++)
        assert(!pthread_create(&t[i], NULL, reader, (void *)(uintptr_t)i));
    for (int i = 0; i < 4; i++)
        pthread_join(t[i], NULL);
    assert(!read_pairs);
    return 0;
}
'''
if 'read_pairs' not in s:      # unchanged source: report the count that makes this fail
    code = code.replace('    assert(!read_pairs);\n', '')
with tempfile.TemporaryDirectory(prefix='efs-read-pair-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    exe = p.with_suffix('')
    subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-Wall', '-Wno-unused-function', *cflags(),
                    '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p), '-o', str(exe)], check=True)
    subprocess.run([*wrap(), str(exe)], check=True, timeout=60)
print('k263 read pair: one wait per cached read; truncate, epoch, error and first-read cases fall back PASS')

# K263 steps 1b and 2: the real GETATTR send/receive and GETCHUNKS over a fake connection layer, one connection per member.
# Four members; node 1 leads the inode's group and does not host the other group, so it forwards to node 2, which does.
r = (root / 'src/client/inode_rpc.c').read_text()
def fn(head):
    a = r.index(head)
    return r[a:r.index('\n}', a) + 2]
a = r.find('static uint64_t getattr_route_key(')
if a < 0:                      # unchanged source
    a = r.index('struct efs_conn *efs_client_rpc_getattr_send(')
code = r'''
#include "client_internal.h"
#include "efs/busy_pace.h"
#include "efs/kv_key.h"
#include "metadata_read_route.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct efs_client g_client;
__thread int efs_client_row_uncached;
static struct efs_meta_read_routes g_read_routes = {.mu = PTHREAD_MUTEX_INITIALIZER};
enum { OK_, DEAD_SEND, NO_CONN, SILENT, REFUSE, BUSY_ };
static struct member { int down, how; } m[5];
static char conns[5][4]; /* a pair may hold two connections of one member */
static int waits, drops, pauses, sent[5], forwards;
static efs_node_id_t hint;
#define SLOT(c) ((int)((char *)(c) - conns[0]))
#define NID(c) (SLOT(c) / 4)
int efs_client_node_is_down(efs_node_id_t n) { return m[n].down; }
struct efs_conn *efs_client_conn_get(efs_node_id_t n)
{ static unsigned next; return m[n].down || m[n].how == NO_CONN ? NULL : (struct efs_conn *)&conns[n][next++ % 4]; }
static struct efs_conn *raft_voter_conn_skip(uint32_t shard, efs_node_id_t *n, efs_node_id_t skip)
{ (void)shard; *n = skip != 1 && !m[1].down ? 1 : 2; return efs_client_conn_get(*n); }
static uint8_t asked[20];
int efs_conn_send_msg(struct efs_conn *c, uint8_t t, const void *p, uint32_t l)
{ (void)p; (void)l; int n = NID(c); if (m[n].how == DEAD_SEND) return -1; asked[SLOT(c)] = t; if (t == EFS_MSG_INODE_GETCHUNKS) sent[n]++; return 0; }
void efs_client_conn_await_reply(efs_node_id_t n, struct efs_conn *c) { assert((int)n == NID(c)); waits++; }
int efs_conn_recv_msg(struct efs_conn *c, uint8_t *t, void **p, uint32_t *l)
{
    int n = NID(c);
    if (m[n].how == SILENT) { m[n].down = 1; return -1; } /* the cut marks the member */
    if (asked[SLOT(c)] == EFS_MSG_INODE_GETATTR) {
        struct efs_msg_inode_reply *a = calloc(1, sizeof(*a));
        a->status = EFS_INODE_RPC_OK; a->inode.ino = 42; a->primary_id = 1;
        a->read_node_id = n == 1 ? 2 : (efs_node_id_t)n; /* node 1 forwards */
        *t = EFS_MSG_INODE_GETATTR_REPLY; *p = a; *l = sizeof(*a);
        return 0;
    }
    struct efs_msg_inode_getchunks_reply *g = calloc(1, sizeof(*g));
    g->ino = 42; g->generation = 456;
    g->status = m[n].how == REFUSE ? EFS_INODE_RPC_NOT_PRIMARY : m[n].how == BUSY_ ? EFS_INODE_RPC_BUSY : EFS_INODE_RPC_OK;
    g->primary_id = hint;
    if (n == 1 && g->status == EFS_INODE_RPC_OK) forwards++;
    *t = EFS_MSG_INODE_GETCHUNKS_REPLY; *p = g; *l = efs_getchunks_reply_len(0);
    return 0;
}
void efs_client_conn_drop_one(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; drops++; }
void efs_client_conn_drop(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; drops++; }
void efs_client_conn_release(efs_node_id_t n, struct efs_conn *c) { (void)n; (void)c; }
void efs_client_node_note_ok(efs_node_id_t n) { (void)n; }
int efs_client_rpc_past_deadline(void) { return 0; }
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
void efs_client_rpc_set_deadline_ms(uint64_t d) { (void)d; }
void efs_client_epoch_note(efs_ino_t i, uint64_t e) { (void)i; (void)e; }
uint32_t efs_export_shard_of(efs_ino_t i, uint32_t b) { (void)i; (void)b; return 0; }
int efs_chunk_size_valid(uint32_t c) { (void)c; return 1; }
static int rpc_status_to_efs(int s) { (void)s; return EFS_ERR_PROTO; }
static int rpc_prof_enabled(void) { return 0; }
static unsigned long long rpc_prof_now_us(void) { return 0; }
static void rpc_prof_add(int t, unsigned long long a, unsigned long long b, unsigned long long c, unsigned long long d)
{ (void)t; (void)a; (void)b; (void)c; (void)d; }
static int rpc_writer_retry_pause(unsigned a) { (void)a; pauses++; return EFS_OK; }
uint64_t efs_wait_now_ms(void) { return 0; } /* K465: the loop's own end; test_k465_read_cap.py drives the real one */
void efs_wait_scope_enter(struct efs_wait_scope *s, uint64_t end) { (void)s; (void)end; }
void efs_wait_scope_leave(struct efs_wait_scope *s) { (void)s; }
/* As the real one: a changed leader note drops every route. */
static efs_node_id_t noted_leader;
static void rpc_learn_leader(const struct efs_msg_inode_reply *a)
{ if (a->primary_id != noted_leader) { noted_leader = a->primary_id; efs_meta_read_route_reset(&g_read_routes); } }
static void vic_note(const struct efs_inode *i) { (void)i; }
''' + r[a:r.index('\n}', r.index('int efs_client_rpc_getattr_recv(')) + 2] + fn('static void rpc_unbind_request_end(') + fn('int efs_client_rpc_getchunks_fileid(') + r'''
static void quiet(void)
{
    memset(m, 0, sizeof(m)); memset(sent, 0, sizeof(sent));
    waits = drops = pauses = forwards = 0; hint = 0;
}
static int getchunks(void)
{
    uint32_t n = 1; uint64_t gen;
    return efs_client_rpc_getchunks_fileid(1, 42, 456, 0, NULL, &n, &gen);
}
/* One cached read as read_view_paired() orders it. */
static void paired(void)
{
    struct efs_inode row; efs_node_id_t nid;
    struct efs_conn *c = efs_client_rpc_getattr_send(42, &nid);
    assert(c && getchunks() == EFS_OK);
    assert(efs_client_rpc_getattr_recv(42, nid, c, &row) == EFS_OK);
}
static int total(void) { return sent[1] + sent[2] + sent[3] + sent[4]; }
/* Node 2 answered the last GETATTR; now it is `how`. GETCHUNKS must still succeed. */
static void stale(int how, int down)
{
    efs_meta_read_route_reset(&g_read_routes); noted_leader = 0;
    quiet(); paired(); quiet();
    m[2].how = how; m[2].down = down;
    assert(getchunks() == EFS_OK && !pauses && forwards == 1 && sent[1] == 1);
}

int main(void)
{
    g_client.export_id = 1; g_client.node_count = 4;
    struct efs_inode row;

    /* The first reply is the only one that names a member; node 1 is the first choice with none. */
    quiet(); paired(); assert(sent[1] == 1);
    quiet(); for (int i = 0; i < 10; i++) paired();
    printf("cached reads, mount's first choice not the member that answers: %d of 10 GETCHUNKS forwarded\n", forwards);
    assert(!forwards && sent[2] == 10 && total() == 10 && !pauses);
    /* A leader change drops the routes; the next paired reply names the member again. */
    efs_meta_read_route_reset(&g_read_routes); noted_leader = 0;
    quiet(); paired(); assert(sent[1] == 1);
    quiet(); paired(); assert(sent[2] == 1 && total() == 1);

    /* Stale route: marked down (not asked); no connection; send fails; refuses without a hint; busy. */
    stale(OK_, 1); assert(!sent[2] && !drops);
    stale(NO_CONN, 0); assert(!sent[2] && !drops);
    stale(DEAD_SEND, 0); assert(drops == 1);
    stale(REFUSE, 0); assert(sent[2] == 1);
    stale(BUSY_, 0); assert(sent[2] == 1);
    /* Stopped and not yet marked: one wait on it, then another member, no pause. */
    stale(SILENT, 0); assert(sent[2] == 1 && waits == 2);
    /* A refusal with a hint costs one more exchange. */
    efs_meta_read_route_reset(&g_read_routes); noted_leader = 0;
    quiet(); paired(); quiet(); m[2].how = REFUSE; hint = 3;
    assert(getchunks() == EFS_OK && sent[2] == 1 && sent[3] == 1 && total() == 2 && !pauses);
    /* A noted member outside the node table is ignored. */
    g_client.node_count = 1; quiet(); assert(getchunks() == EFS_OK && sent[1] == 1 && total() == 1); g_client.node_count = 4;

    /* Step 1b: the paired receive does not wait on a member already marked down. */
    quiet(); m[1].down = 1;
    assert(efs_client_rpc_getattr_recv(42, 1, (struct efs_conn *)&conns[1][0], &row) == EFS_ERR_NET && waits == 0 && drops == 1);
    quiet(); m[1].how = SILENT;
    assert(efs_client_rpc_getattr_recv(42, 1, (struct efs_conn *)&conns[1][0], &row) == EFS_ERR_NET && waits == 1 && drops == 1);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-read-route-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    exe = p.with_suffix('')
    subprocess.run(['cc', '-std=gnu11', '-g', '-pthread', '-Wall', '-Wno-unused-function', *cflags(),
                    '-include', str(root / 'src/client/progress.h'), '-include', str(root / 'tests/k171_wait_stubs.h'),
                    '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p),
                    str(root / 'src/kv/kv_key.c'), '-o', str(exe)], check=True)
    subprocess.run([*wrap(), str(exe)], check=True, timeout=60)
print('k263 read pair: GETCHUNKS goes to the member that answered GETATTR; a stale route costs one try; a member marked down is not waited for again PASS')
