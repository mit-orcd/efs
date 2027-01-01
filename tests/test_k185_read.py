#!/usr/bin/env python3
"""K185: no read exit returns data or end of file from a size or a chunk mapping that predates a truncate it has
seen. Compiles the production seen-epoch table (ops.c) and read rounds (read.c) against a model server."""
from k559_stubs import STUB, NOW
K559 = STUB + NOW
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
ops = (root / 'src/client/ops.c').read_text()
read = (root / 'src/client/read.c').read_text()


def fn(s, head):
    a = s.index(head)
    return s[a:s.index('\n}\n', a) + 3]


epochs = ops[ops.index('#define EPOCH_SLOTS'):ops.index('/* Read keys of the local entries')]
asked_ci = re.search(r'^#define SIZE_ASKED_CI .*$', ops, re.M).group(0) + '\n'
job = read[read.index('struct chunk_get_job {'):]
job = job[:job.index('\n};') + 4]
run = fn(read, 'static int client_read_run(')
wrap = read[read.index('#define READ_SNAPSHOT_ROUNDS'):]
wrap = wrap[:wrap.index('\n}\n') + 3]
catch_up = fn(ops, 'int efs_client_size_catch_up(')
body = fn(read, 'static uint32_t refresh_end(') + fn(read, 'static int read_round_check(') + run + read[read.index("static int shared_maps("):read.index("#define READ_SNAPSHOT_ROUNDS")] + wrap
put = fn(read, 'int efs_rdcache_put_owned(')

# Every success exit behind the size test is judged; the one exception hands out this client's unpublished bytes.
after = run[run.index('uint64_t file_size = inode.size;'):]
exits = [m.start() for m in re.finditer(r'\*out_len = (?:size|total);', after)]
assert len(exits) == 4, len(exits)
judged = ['read_round_check(' in after[max(0, at - 300):at] for at in exits]
assert judged == [False, True, True, True], judged
assert 'efs_dcache_copy_unpub(' in after[exits[0] - 300:exits[0]]
assert 'return read_round_check(ino, inode.content_epoch, 0, 0, moved);' in after
# The server reads the append frontier, a size too, before the row read that its epoch comparison uses.
attr = (root / 'src/meta/meta_apply/attr.c').read_text()
collect = attr[attr.index('int efs_meta_apply_getattr_rev('):]
assert collect.index('load_append_cur(') < collect.index('&pend, &again);'), 'frontier read after the recheck'
# A cache hit paints published spans first and this client's unpublished bytes over them, as a fetch does.
hit = fn(read, 'static void chunk_get_local(')
hit = hit[hit.index('if (acq == 0) {'):hit.index('efs_rdcache_invalidate(')]
assert hit.index('overlay_chunk_deltas_ce(') < hit.index('chunk_overlay('), 'own bytes painted under the spans'
# The staging evictor's thread bounds the seen-epoch table.
assert 'efs_client_epoch_sweep();' in fn((root / 'src/client/stage_evict.c').read_text(), 'static void *stage_evict_main(')

code = r'''
#include "efs/metrics.h"
#include "client_internal.h"
#include "efs/write_extent.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CS 131072u
int efs_chunk_size_valid(uint32_t cs){return cs==CS;}
struct efs_client g_client;
''' + asked_ci + epochs + r'''
/* The model: a server file, and the client's one row and four chunk rows. A chunk's bytes are its generation. */
static struct { uint64_t size, epoch; uint8_t gen[4]; } srv, cli;
static struct { int have, view; uint8_t gen; uint64_t fence; } map[4];
static int size_fresh; /* the size stamp (K187) */
static int fresh, fenced, refreshed, pulls, pull_rc, refresh_rc, refresh_epoch_lag, unpub, hit_d, hit_r, rows_local;
static int seq_note(efs_ino_t i,uint64_t o,size_t n){(void)i;(void)o;return n>=131072u;} /* K401: its own unit */
static __thread uint64_t t_seq_step, t_seq_next;
static __thread uint32_t t_seq_len;
static uint32_t data_chunk_size(void){return CS;}
int efs_client_rpc_past_deadline(void){return 0;}
void efs_client_lock_dir(efs_ino_t i){(void)i;}
void efs_client_unlock_dir(efs_ino_t i){(void)i;}
void efs_client_stage_touch(efs_ino_t i){(void)i;}
void efs_wb_loss_cleared(efs_ino_t i){(void)i;}
static efs_ino_t only_row, only_open; /* only_row != 0: no other inode has a row */
int efs_client_stage_is_open(efs_ino_t i){return i==only_open;}
int efs_export_get_inode(struct efs_export*e,efs_ino_t i,struct efs_inode*r){(void)e;if(only_row&&i!=only_row)return EFS_ERR_NOT_FOUND;memset(r,0,sizeof(*r));r->size=cli.size;r->content_epoch=cli.epoch;return 0;}
int efs_client_stat_ino(efs_ino_t i,struct efs_inode*r){(void)i;(void)r;return EFS_ERR_IO;}
int efs_export_get_chunk(struct efs_export*e,efs_ino_t i,uint32_t ci,struct efs_chunk_entry*r){(void)e;
 if(ci>3||!map[ci].have)return EFS_ERR_NOT_FOUND;
 if(r){memset(r,0,sizeof(*r));r->ino=i;r->chunk_index=ci;r->generation=map[ci].gen;r->read_view.count=map[ci].view;r->read_view.fence_epoch=map[ci].fence;}return EFS_OK;}
int efs_dcache_copy_unpub(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)c;(void)o;(void)p;(void)n;return -1;}
int efs_dcache_copy_kept(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)c;(void)o;(void)p;(void)n;return -1;}
static int read_wait_misses(efs_ino_t i,uint64_t o,size_t n){(void)i;(void)o;(void)n;return 0;} /* test_k473_read_path.py */
#define put_win_open_in(i,a,b) 0
int efs_dcache_has(efs_ino_t i,uint32_t c){(void)i;(void)c;return hit_d;}
static __attribute__((unused)) int read_lost_fetch(efs_ino_t i,uint32_t c,int rc,uint64_t k,uint64_t m){(void)i;(void)c;(void)rc;(void)k;(void)m;return 0;}
static __attribute__((unused)) uint64_t put_win_mark(void){return 0;}
static uint64_t rdcache_map_gen(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}
#define READ_CHANGED 2
#ifndef EFS_MAP_CHANGING
#define EFS_MAP_CHANGING 1
#endif
static __thread uint64_t t_lost_since;
#define READ_TIMED(i) struct {unsigned rounds;} timing={0};(void)timing
#define efs_wait_cancelled() 0
int efs_client_ino_has_unpublished_data(efs_ino_t i){(void)i;return unpub;}
void efs_client_map_opened(efs_ino_t i){(void)i;fenced++;fresh=size_fresh=0;}
int efs_client_map_fresh(efs_ino_t i,uint32_t a,uint32_t b){(void)i;assert(a<b);return a==SIZE_ASKED_CI?size_fresh:fresh;}
/* A copy hit needs a fresh mapping to be asked for in production; here it serves the local row's bytes. */
int efs_dcache_copy(efs_ino_t i,uint32_t ci,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)o;if(!hit_d)return -1;memset(p,map[ci].gen,n);return 0;}
int efs_rdcache_copy(efs_ino_t i,uint32_t ci,uint32_t o,uint8_t*p,uint32_t n){(void)i;(void)o;if(!hit_r)return -1;memset(p,map[ci].gen,n);return 0;}
/* GETCHUNKS: notes the reply's epoch, installs server rows, drops rows past the size. */
int efs_client_pull_chunks_range(efs_ino_t i,uint32_t a,uint32_t b){pulls++;if(pull_rc)return pull_rc;
 efs_client_epoch_note(i,srv.epoch);
 for(uint32_t ci=a;ci<b&&ci<4;ci++){map[ci].have=(uint64_t)ci*CS<srv.size;map[ci].view=1;map[ci].fence=srv.epoch;map[ci].gen=srv.gen[ci];}
 fresh=1;return EFS_OK;}
int efs_client_pull_chunks_range_mine(efs_ino_t i,uint32_t a,uint32_t b,uint32_t base,uint32_t n,struct efs_chunk_entry*m,uint64_t*hits){(void)base;(void)n;(void)m;*hits=0;return efs_client_pull_chunks_range(i,a,b);} /* K485 */
int efs_dcache_own_aside(efs_ino_t i,uint32_t c,uint32_t n,uint8_t**a){(void)i;(void)c;(void)n;*a=NULL;return EFS_OK;}
int efs_client_stat_refresh(efs_ino_t i,struct efs_inode*r){refreshed++;if(refresh_rc)return refresh_rc;
 efs_client_epoch_note(i,srv.epoch);cli.size=srv.size;cli.epoch=srv.epoch-refresh_epoch_lag;(void)r;return EFS_OK;}
/* K187: the production size check. caught counts its requests; catch_rc fails the next one only; catch_keep: the row
 * does not take the growth. */
static int caught,catch_rc,catch_keep;
static uint64_t map_fresh_now_us(void){return 1;}
static void size_asked(efs_ino_t i,uint64_t us){(void)i;(void)us;size_fresh=1;}
static int catch_after; /* the first catch_after requests are answered */
static int read_size_rc(int rc){return rc;} /* K684: no RPC here ends by time */
__thread uint64_t efs_client_read_began;
int efs_client_rpc_getattr(efs_export_id_t e,efs_ino_t i,struct efs_inode*r){(void)e;caught++;
 if(catch_rc&&caught>catch_after){int rc=catch_rc;catch_rc=0;return rc;}memset(r,0,sizeof(*r));r->ino=i;r->size=srv.size;return EFS_OK;}
int efs_client_stat_local(efs_ino_t i,struct efs_inode*r){(void)i;memset(r,0,sizeof(*r));r->size=cli.size;return EFS_OK;}
static void adopt_rpc_inode(const struct efs_inode*r){if(!catch_keep){cli.size=r->size;fresh=0;}}
''' + catch_up + K559 + r'''
/* K195: stat()'s size into the caller's row copy, with the reply's epoch. */
static int bounded,bound_rc;static uint64_t own_end;
int efs_client_size_unpublished(efs_ino_t i,struct efs_inode*r){bounded++;if(bound_rc)return bound_rc;
 efs_client_epoch_note(i,srv.epoch);uint64_t n=own_end>srv.size?own_end:srv.size;if(n<r->size)r->size=n;
 r->content_epoch=srv.epoch-refresh_epoch_lag;return EFS_OK;}
int efs_client_map_snapshot(efs_ino_t i,uint32_t a,uint32_t b,uint64_t*k){(void)i;memset(k,0,(b-a)*sizeof(*k));return EFS_OK;}
int efs_client_map_snapshot_same(efs_ino_t i,uint32_t a,uint32_t b,const uint64_t*k){(void)i;(void)a;(void)b;(void)k;return 1;}
static void*demand_read_alloc(uint32_t n){return malloc(n);}
void efs_buf_free(void*p,uint32_t n){(void)n;free(p);}
static void maybe_prefetch(int pf,efs_ino_t n,uint64_t off,uint64_t end){(void)pf;(void)n;(void)off;(void)end;}
''' + job + r'''
static int fetch_mapping(efs_ino_t,uint32_t,uint8_t*,uint32_t,const struct efs_chunk_entry*,int);
#define EFS_READ_PREFETCH_DEPTH 16u
static int rdcache_hit(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}
void*efs_buf_alloc_prefetch(uint32_t n){return malloc(n);}
static unsigned ahead_mask,demand_runs,ahead_after; /* K236: chunks a shared read started fetching ahead, with the mapping it read; after its own fetches */
static int get_pool_try_submit(struct chunk_get_job*j){assert(j->owned&&j->map&&j->map->generation==srv.gen[j->ci]);ahead_mask|=1u<<j->ci;ahead_after+=demand_runs>0;free(j->chunk);free(j);return 0;}
static void get_pool_run(struct chunk_get_job*j,uint32_t n){demand_runs++;for(uint32_t i=0;i<n;i++){if(j[i].attr){j[i].rc=efs_client_rpc_getattr(0,j[i].ino,j[i].attr);continue;}if(j[i].map){j[i].rc=fetch_mapping(j[i].ino,j[i].ci,j[i].chunk,CS,j[i].map,1);continue;}uint32_t ci=j[i].ci;memset(j[i].chunk,map[ci].have?map[ci].gen:0,CS);j[i].rc=EFS_OK;}}
static uint64_t put_key;static int puts_taken;
static int rdcache_put_inner(efs_ino_t i,uint32_t c,const uint8_t*s,uint32_t n,int owned,uint64_t observed,int published){(void)i;(void)c;(void)s;(void)n;assert(owned&&!published);put_key=observed;puts_taken++;return 1;}
__thread efs_ino_t efs_client_strict_ino;
static int missing_fetch, replace_on_fetch;
int efs_pack_ref_decode(const uint8_t *p,size_t n,struct efs_pack_ref *r){(void)p;(void)n;(void)r;abort();}
int efs_client_rpc_getchunks_fileid(efs_export_id_t e,efs_ino_t i,uint64_t gen,uint32_t first,
                                    struct efs_chunk_rec *rows,uint32_t *count,uint64_t *resolved){
 (void)e;(void)i;(void)gen;(void)resolved;
 if(pull_rc)return pull_rc;
 uint32_t n=0;
 for(uint32_t j=0;j<*count && first+j<4;j++){
  if(!srv.gen[first+j])continue;
  rows[n].chunk_index=first+j;rows[n++].chunk_generation=srv.gen[first+j];
 }
 *count=n;return EFS_OK;
}
static int fetch_mapping(efs_ino_t i,uint32_t ci,uint8_t *p,uint32_t n,
                         const struct efs_chunk_entry *ce,int published){
 (void)i;assert(published);
 if(replace_on_fetch){int r=replace_on_fetch;replace_on_fetch=0;srv.gen[ci]++;return r;}
 if(missing_fetch)return missing_fetch;
 memset(p,(unsigned char)ce->generation,n);return EFS_OK;
}
''' + put + body + r'''
static unsigned char buf[4*CS];static size_t got;
/* Four chunks of old bytes 10..13 at epoch e, cached and fresh. */
static efs_ino_t ino=100;
static void old_file(uint64_t e){ino++;srv.size=cli.size=4*CS;srv.epoch=cli.epoch=e;
 for(int c=0;c<4;c++){srv.gen[c]=10+c;map[c].have=1;map[c].view=1;map[c].fence=e;map[c].gen=10+c;}
 fresh=1;fenced=refreshed=pulls=pull_rc=refresh_rc=refresh_epoch_lag=unpub=hit_d=hit_r=caught=catch_rc=catch_keep=size_fresh=bounded=bound_rc=0;own_end=0;(void)rows_local;efs_client_epoch_note(ino,e);}
static void peer_shrinks(uint64_t size){srv.size=size;srv.epoch++;for(int c=0;c<4;c++)srv.gen[c]=20+c;}
static int rd(uint64_t off,size_t n){memset(buf,0xee,sizeof(buf));got=999;return efs_client_read(ino,off,n,(char*)buf,&got);}
static int all(size_t a,size_t b,int v){for(size_t i=a;i<b;i++)if(buf[i]!=v)return 0;return 1;}
int main(void){
 pthread_mutex_init(&g_client.idx_mu,NULL);uint64_t seen;
 old_file(0);efs_client_strict_ino=ino;hit_d=hit_r=unpub=1;
 srv.gen[0]=70;assert(!rd(0,16)&&got==16&&all(0,16,70));
 pull_rc=EFS_ERR_NET;assert(rd(0,16)==EFS_ERR_NET&&!got);pull_rc=0;
 /* A mapping replaced under the fetch is read again, whatever the missing fragments turned into; an unchanged one fails. */
 const int lost[]={EFS_ERR_NOT_FOUND,EFS_ERR_DECODE,EFS_ERR_CHECKSUM,EFS_ERR_IO};
 for(int k=0;k<4;k++){replace_on_fetch=lost[k];assert(!rd(0,16)&&got==16&&all(0,16,71+k));
  missing_fetch=lost[k];assert(rd(0,16)==lost[k]&&!got);missing_fetch=0;}
 missing_fetch=EFS_ERR_BUSY;assert(rd(0,16)==EFS_ERR_NO_QUORUM&&!got);missing_fetch=0;
 /* two partial chunks: each buffer is used and released before the next */
 ahead_mask=demand_runs=ahead_after=0;assert(!rd(8,CS)&&got==CS&&all(0,CS-8,74)&&all(CS-8,CS,11)&&ahead_mask==0xc&&ahead_after==2);
 /* a whole chunk at the end, or a small read: nothing ahead; the closing GETATTR failing fails the read */
 ahead_mask=0;assert(!rd(3*CS,CS)&&got==CS&&!rd(0,16)&&ahead_mask==0);
 catch_rc=EFS_ERR_NET;caught=0;catch_after=1;assert(rd(CS,CS)==EFS_ERR_NET&&!got&&caught==2);catch_after=0;
 /* the GETATTR failing beside a replaced mapping: the replacement wins and the read runs again */
 catch_rc=EFS_ERR_BUSY;caught=0;catch_after=1;replace_on_fetch=EFS_ERR_NOT_FOUND;assert(!rd(CS,CS)&&got==CS&&caught==4);catch_after=0;
 srv.gen[0]=0;assert(!rd(0,16)&&got==16&&all(0,16,0));
 srv.size=0;assert(!rd(0,16)&&!got);efs_client_strict_ino=0;
 /* seen table: maximum per inode, never forgotten by the colliding lossy tag slot or by a lower reply. */
 efs_client_epoch_note(7,5);for(efs_ino_t i=1000;i<200000;i++)efs_client_epoch_note(i,1);
 efs_client_epoch_note(7,3);assert(efs_client_epoch_get(7)==3&&!efs_client_epoch_seen(7,&seen)&&seen==5);
 efs_client_epoch_note(8,0);assert(!efs_client_epoch_seen(8,&seen)&&seen==0);
 ino=300000;
 /* never truncated: one round, nothing fenced */
 old_file(0);assert(!rd(0,4*CS)&&got==4*CS&&all(0,CS,10)&&all(3*CS,4*CS,13)&&!fenced&&!refreshed);
 /* end of run: the pull shows the cut, so the old length is not returned */
 old_file(0);peer_shrinks(CS);fresh=0;assert(!rd(0,4*CS)&&got==CS&&all(0,CS,20)&&refreshed==1&&fenced==1);
 /* end-of-file exit: the old size is smaller than the new one */
 old_file(0);cli.size=CS;srv.epoch=1;efs_client_epoch_note(ino,1);assert(!rd(2*CS,CS)&&got==CS&&all(0,CS,12)&&refreshed==1);
 /* write-cache and read-cache copy exits */
 for(int w=0;w<2;w++){old_file(0);peer_shrinks(CS);efs_client_epoch_note(ino,1);if(w)hit_r=1;else hit_d=1;
  map[0].view=0; assert(!rd(100,10)&&refreshed==1&&fenced==1&&got==10&&all(0,10,w?20:20));}
 /* old mapping under a new size: the mapping alone is pulled again */
 old_file(1);srv.epoch=cli.epoch=2;for(int c=0;c<4;c++)srv.gen[c]=20+c;efs_client_epoch_note(ino,2);
 assert(!rd(0,4*CS)&&got==4*CS&&all(0,CS,20)&&all(3*CS,4*CS,23)&&fenced==1&&!refreshed&&pulls==1);
 /* a local row (the writer's own, no view) is never "old" */
 old_file(2);for(int c=0;c<4;c++){map[c].view=0;map[c].fence=0;}assert(!rd(0,4*CS)&&!fenced);
 /* unpublished local data: its own mappings stand while no truncate is newer than the row */
 old_file(2);unpub=1;map[0].fence=1;assert(!rd(0,4*CS)&&got==4*CS&&!fenced&&!bounded);
 /* K195: a truncate seen before the read bounds it by stat()'s size; the row is neither refreshed nor lowered */
 old_file(0);peer_shrinks(CS);efs_client_epoch_note(ino,1);unpub=1;
 assert(!rd(0,4*CS)&&got==CS&&all(0,CS,20)&&bounded==1&&fenced==1&&!refreshed&&cli.size==4*CS);
 old_file(0);peer_shrinks(CS);efs_client_epoch_note(ino,1);unpub=1;assert(!rd(2*CS,CS)&&!got&&bounded==1&&!refreshed);
 /* first shown by this read's own pull: the round is repeated with the bound */
 old_file(0);peer_shrinks(CS);unpub=1;fresh=0;assert(!rd(0,4*CS)&&got==CS&&all(0,CS,20)&&bounded==1&&!refreshed);
 /* this client's own bytes past the server's end stay readable */
 old_file(0);peer_shrinks(CS);efs_client_epoch_note(ino,1);unpub=1;own_end=3*CS;assert(!rd(0,4*CS)&&got==3*CS);
 /* no inode: its own view; any other failure is EIO, BUSY and AGAIN included; a reply that stays behind ends in EBUSY */
 old_file(0);efs_client_epoch_note(ino,1);unpub=1;bound_rc=EFS_ERR_NOT_FOUND;assert(!rd(0,4*CS)&&got==4*CS);
 for(int i=0;i<3;i++){old_file(0);efs_client_epoch_note(ino,1);unpub=1;bound_rc=(int[]){EFS_ERR_NET,EFS_ERR_BUSY,EFS_ERR_AGAIN}[i];
  assert(rd(0,4*CS)==EFS_ERR_IO&&!got);}
 old_file(0);srv.epoch=1;efs_client_epoch_note(ino,1);unpub=1;refresh_epoch_lag=1;assert(rd(0,4*CS)==EFS_ERR_BUSY&&!got&&bounded==4);
 /* the refresh finds nothing: EBUSY, not the old length; any other failure is the read's */
 old_file(0);efs_client_epoch_note(ino,1);refresh_rc=EFS_ERR_NOT_FOUND;assert(rd(0,4*CS)==EFS_ERR_BUSY&&!got&&refreshed==4);
 old_file(0);efs_client_epoch_note(ino,1);refresh_rc=EFS_ERR_NET;assert(rd(0,4*CS)==EFS_ERR_NET&&!got&&refreshed==1);
 /* a reply that stays behind the newest epoch seen: four rounds, then EBUSY */
 old_file(0);srv.epoch=1;efs_client_epoch_note(ino,1);refresh_epoch_lag=1;assert(rd(0,4*CS)==EFS_ERR_BUSY&&!got&&refreshed==4);
 /* pull failure: cached maps only for a file never truncated, or an unlinked one */
 old_file(0);fresh=0;pull_rc=EFS_ERR_NET;assert(!rd(0,4*CS)&&got==4*CS);
 old_file(1);fresh=0;pull_rc=EFS_ERR_NET;assert(rd(0,4*CS)==EFS_ERR_NET&&!got);
 old_file(1);fresh=0;pull_rc=EFS_ERR_NOT_FOUND;assert(!rd(0,4*CS)&&got==4*CS);
 /* K187: a full answer asks nothing; one that stops at the cached size asks once and reads on when the file grew */
 old_file(0);assert(!rd(0,4*CS)&&!caught);
 old_file(0);cli.size=2*CS;assert(!rd(2*CS,CS)&&got==CS&&all(0,CS,12)&&caught==1);
 old_file(0);cli.size=CS;assert(!rd(0,3*CS)&&got==3*CS&&all(2*CS,3*CS,12)&&caught==1);
 old_file(0);assert(!rd(4*CS,CS)&&!got&&caught==1);
 old_file(0);cli.size=CS;catch_keep=1;assert(!rd(2*CS,CS)&&!got&&caught==1);
 /* a failed request keeps the cached answer, end of file included, and stamps nothing */
 old_file(0);cli.size=CS;catch_rc=EFS_ERR_NET;assert(!rd(CS,CS)&&!got&&caught==1&&!size_fresh);
 old_file(0);cli.size=CS;catch_rc=EFS_ERR_NET;assert(!rd(0,2*CS)&&got==CS&&caught==1);
 /* the request answers BUSY once, then OK: the next read sees the growth */
 old_file(0);cli.size=CS;catch_rc=EFS_ERR_BUSY;assert(!rd(CS,CS)&&!got);
 assert(!rd(CS,CS)&&got==CS&&all(0,CS,11)&&caught==2);
 /* an answered one is not repeated while its stamp is fresh */
 old_file(0);assert(!rd(4*CS,CS)&&!got&&!rd(4*CS,CS)&&!got&&caught==1);
 /* the writer's image takes only a row no server installed */
 old_file(1);puts_taken=0;assert(!efs_rdcache_put_owned(ino,0,buf,CS)&&!puts_taken);
 map[0].view=0;struct efs_chunk_entry own;assert(!efs_export_get_chunk(NULL,ino,0,&own));
 assert(efs_rdcache_put_owned(ino,0,buf,CS)==1&&puts_taken==1&&put_key&&put_key==efs_chunk_read_key(&own));
 map[0].have=0;assert(!efs_rdcache_put_owned(ino,0,buf,CS)&&puts_taken==1);
 /* sweep: an entry stays while its inode has a row or an open descriptor, and only then */
 for(efs_ino_t i=1;i<=6000;i++)efs_client_epoch_note(i,1);
 size_t full=g_epoch_seen_n;assert(full>190000);
 only_open=5000;only_row=6000;efs_client_epoch_sweep();assert(g_epoch_seen_n==2);
 assert(!efs_client_epoch_seen(5000,&seen)&&seen==1);assert(!efs_client_epoch_seen(6000,&seen)&&seen==1);
 assert(!efs_client_epoch_seen(7,&seen)&&seen==0);
 /* below the floor the table is not walked; past it, it is */
 for(efs_ino_t i=10000;i<14000;i++)efs_client_epoch_note(i,2);
 efs_client_epoch_sweep();assert(g_epoch_seen_n==4002);
 for(efs_ino_t i=14000;i<14200;i++)efs_client_epoch_note(i,2);
 efs_client_epoch_sweep();assert(g_epoch_seen_n==2);
 efs_client_epoch_note(7,9);assert(!efs_client_epoch_seen(7,&seen)&&seen==9);
 only_row=only_open=0;
 /* one epoch that could not be stored: no read can be judged */
 old_file(1);g_epoch_seen_lost=1;assert(rd(0,4*CS)==EFS_ERR_NOMEM&&!got);
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k185-read-') as d:
    p = Path(d) / 't.c'
    p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Wextra', '-Wno-unused-variable',
                    '-Wno-unused-function', '-Werror', '-I' + str(root / 'include'), '-I' + str(root / 'src/client'),
                    str(p), str(root / 'src/common/metrics.c'), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=30)
# K212, the production worker's two decisions: a hit skips the repaint of a published image of this key only; a fetch
# stores its image as published only when none of this client's bytes went into it.
worker_code = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
typedef uint64_t efs_ino_t;
enum { EFS_OK = 0, EFS_ERR_STALE = -1, EFS_ERR_BUSY = -2, EFS_ERR_NOT_FOUND = -3 };
struct efs_chunk_entry { uint64_t key; };
struct get_batch;
static struct { pthread_mutex_t idx_mu; int export; int export_id; } g_client = { PTHREAD_MUTEX_INITIALIZER, 0, 0 };
struct efs_inode { int size; };
static int efs_client_rpc_getattr(int e, efs_ino_t i, struct efs_inode *r) { (void)e; (void)i; r->size = 5; return EFS_OK; }
typedef unsigned efs_node_id_t;
#define EFS_NUM_FRAGMENTS 3
''' + STUB + job + r'''
static int acq, own, repaints, puts_seen, put_published;
static uint64_t hit_published;
static uint32_t data_chunk_size(void){return 8;}
static int no_row,putting_now; /* K473: no map row; a window of the chunk is open */
static int put_win_open_in(efs_ino_t i,uint32_t a,uint32_t b){(void)i;(void)a;(void)b;return putting_now;}
static int efs_dcache_copy(efs_ino_t i,uint32_t c,uint32_t o,uint8_t*b,uint32_t n){(void)i;(void)c;(void)o;(void)b;(void)n;return 1;}
static int efs_export_get_chunk(int*x,efs_ino_t i,uint32_t c,struct efs_chunk_entry*o){(void)x;(void)i;(void)c;if(no_row)return EFS_ERR_NOT_FOUND;if(o)o->key=7;return EFS_OK;}
static uint64_t efs_chunk_read_key(const struct efs_chunk_entry*e){return e->key;}
static int rdcache_acquire(efs_ino_t i,uint32_t c,uint8_t*d,uint32_t n,uint64_t*p){(void)i;(void)c;(void)d;(void)n;if(!acq)*p=hit_published;return acq;}
static uint64_t rdcache_map_gen(efs_ino_t i,uint32_t c){(void)i;(void)c;return 7;}
static int overlay_chunk_deltas_ce(efs_ino_t i,uint32_t c,uint8_t*b,uint32_t n,const struct efs_chunk_entry*e){(void)i;(void)c;(void)b;(void)n;(void)e;repaints++;return EFS_OK;}
static int t_reader_fetch,flag_seen;
static uint64_t discards;static int discard_at,invalidations; /* K217: 1 cached bytes discarded during the overlay, 2 during the store */
static uint64_t efs_dcache_discards(void){return discards;}
static int efs_dcache_overlay(efs_ino_t i,uint32_t c,uint8_t*b,uint32_t n){(void)i;(void)c;(void)b;(void)n;if(discard_at==1)discards++;return own;}
static void efs_rdcache_invalidate(efs_ino_t i,uint32_t c){(void)i;(void)c;assert(puts_seen||discard_at==0);invalidations++;}
static int cancels;
static void rdcache_cancel(efs_ino_t i,uint32_t c){(void)i;(void)c;cancels++;}
static int exact_rc,fetch_rc,fetches,claim_rc,took; /* K236: a shared read's exact mapping */
static int rdcache_claim(efs_ino_t i,uint32_t c,uint64_t k){(void)i;(void)c;assert(k==7);return claim_rc;}
static int rdcache_exact(efs_ino_t i,uint32_t c,uint64_t k,uint8_t*d,uint32_t n){(void)i;(void)c;(void)d;(void)n;assert(k==7);return exact_rc;}
static int fetch_mapping(efs_ino_t i,uint32_t c,uint8_t*d,uint32_t n,const struct efs_chunk_entry*m,int p){(void)i;(void)c;(void)d;(void)n;assert(m->key==7&&p);fetches++;return fetch_rc;}
static int efs_client_fetch_published_chunk_obs(efs_ino_t i,uint32_t c,uint8_t*b,uint32_t n,struct efs_chunk_entry*o,int*have){flag_seen=t_reader_fetch;(void)i;(void)c;(void)b;(void)n;o->key=7;*have=1;return EFS_OK;}
static int rdcache_put_inner(efs_ino_t i,uint32_t c,const uint8_t*s,uint32_t n,int owned,uint64_t observed,int published){(void)i;(void)c;(void)s;(void)n;(void)owned;assert(observed==7);puts_seen++;if(discard_at==2)discards++;put_published=published;return owned&&took;}
''' + fn(read, 'static int get_exact(') + '''
#include <stdlib.h>
/* K485: no forced pull, nothing set aside */
static int efs_client_row_refresh(efs_ino_t i,uint32_t c,struct efs_chunk_entry*m){(void)i;(void)c;(void)m;return 0;}
static int efs_dcache_own_aside(efs_ino_t i,uint32_t c,uint32_t n,uint8_t**a){(void)i;(void)c;(void)n;*a=NULL;return EFS_OK;}
static void efs_dcache_aside_paint(const uint8_t*a,uint8_t*d,uint32_t n){assert(!a);(void)d;(void)n;}
''' + fn(read, 'static int export_row_absent(') + fn(read, 'static int chunk_overlay(') + fn(read, 'static void chunk_get_local(') + fn(read, 'static void *chunk_get_worker(void *arg)\n{') + r'''
int main(void){
 uint8_t chunk[8];
 const uint64_t flags[]={7,0,6}; /* published image of this key; none; of an older key */
 for(int k=0;k<3;k++){struct chunk_get_job j={.ino=1,.have_ce=1,.cacheable=1,.chunk=chunk};
  acq=0;hit_published=flags[k];repaints=0;chunk_get_worker(&j);assert(j.rc==EFS_OK&&repaints==(flags[k]!=7));}
 for(own=0;own<2;own++)for(int owned=0;owned<2;owned++){struct chunk_get_job j={.ino=1,.have_ce=1,.cacheable=1,.owned=owned,.chunk=chunk};
  acq=1;puts_seen=0;flag_seen=-1;chunk_get_worker(&j);assert(j.rc==EFS_OK&&puts_seen==1&&put_published==!own);
  assert(flag_seen==!owned&&!t_reader_fetch);} /* K473: only a read()'s own fetch is a reader's */
 /* K217: an image stored after cached bytes were discarded is dropped again; one with no discard since is kept. */
 for(discard_at=0;discard_at<3;discard_at++)for(int owned=0;owned<2;owned++){struct chunk_get_job j={.ino=1,.have_ce=1,.cacheable=1,.owned=owned,.chunk=chunk};
  acq=1;own=1;puts_seen=invalidations=0;chunk_get_worker(&j);assert(j.rc==EFS_OK&&puts_seen==1&&invalidations==(discard_at!=0));}

 /* K236: hit: no fetch. Miss: the named mapping is fetched and stored as published. A wait or fetch error stores nothing. */
 for(int k=0;k<4;k++){struct efs_chunk_entry m={.key=7};struct chunk_get_job j={.ino=1,.map=&m,.chunk=chunk};
  exact_rc=k==0?1:k==2?EFS_ERR_BUSY:0;fetch_rc=k==3?EFS_ERR_NOT_FOUND:0;fetches=puts_seen=put_published=0;chunk_get_worker(&j);
  assert(j.rc==(k==2?EFS_ERR_BUSY:k==3?EFS_ERR_NOT_FOUND:EFS_OK)&&fetches==(k==1||k==3)&&puts_seen==(k==1)&&put_published==(k==1));}
 /* K236 read-ahead: only a claimed fetch runs; its image is stored as published and the mark always dropped. */
 for(int k=0;k<3;k++){struct efs_chunk_entry m={.key=7};uint8_t*b=chunk;struct chunk_get_job j={.ino=1,.map=&m,.chunk=b,.owned=1};
  claim_rc=k>0;fetch_rc=k==2?EFS_ERR_STALE:0;took=1;fetches=puts_seen=cancels=put_published=0;chunk_get_worker(&j);
  assert(fetches==(k>0)&&puts_seen==(k==1)&&put_published==(k==1)&&cancels==(k>0)&&(j.chunk==NULL)==(k==1));}
 /* K473: no row. Beside a PUT that is not a hole (unless nobody waits for the answer); without one it is. */
 no_row=1;for(putting_now=0;putting_now<2;putting_now++)for(int owned=0;owned<2;owned++){uint8_t b[8];memset(b,9,8);struct chunk_get_job j={.ino=1,.owned=owned,.chunk=b};
  acq=owned?0:1;own=0;cancels=0;if(owned)continue; chunk_get_worker(&j);assert(cancels==1);
  if(putting_now)assert(j.rc==EFS_ERR_NOT_FOUND&&b[0]==9);else assert(j.rc==EFS_OK&&!b[0]);}
 no_row=putting_now=0;
 /* the closing GETATTR job */
 {struct efs_inode a={0};struct chunk_get_job j={.ino=1,.attr=&a};chunk_get_worker(&j);assert(j.rc==EFS_OK&&a.size==5);}
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k212-worker-') as d:
    p = Path(d) / 't.c'
    p.write_text(worker_code)
    subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', '-pthread', '-Wall', '-Wextra', '-Werror', str(p), '-o',
                    str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=30)
print('K185 read rounds: seen epoch, its sweep, every exit judged, retry outcomes, pull failure, owned put; '
      'K212 hit and store decisions PASS')
