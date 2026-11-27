#!/usr/bin/env python3
"""Execute the production REPORT send/rebuild/resolve/retire loop.

Only its external boundaries are adapters: transport, replay, export view,
clock and ownership stores. K122_WRITE_SOURCE selects baseline/mutant source.
No copied loop, source-text assertion, wall-clock wait or daemon is needed.
"""
from pathlib import Path
import os
import re
import shlex
import subprocess
import tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K122_WRITE_SOURCE', root/'src/client/write.c')).read_text()
def fn(name):
    m = re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{', src, re.M)
    assert m, name
    return src[m.start():src.index('\n}', m.end())+2]
a = src.index('struct report_streak {')
helpers = src[a:src.index('\n};', a)+3] + '\n'
helpers += '\n'.join(fn(n) for n in ('report_streak_cmp', 'report_streak_find',
    'report_streak_same', 'report_streak_note', 'report_rec_stuck',
    'report_round_sig', 'report_view_mix', 'report_no_progress'))
a = src.index('    int rc = EFS_ERR_NET;', src.index('static int report_dirty_ino_run('))
b = src.index('\n}\n', a)
loop = src[a:b]
code = r'''
#include "efs/protocol.h"
#include "efs/metadata.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
''' + helpers + r'''
struct dirty_snap {uint64_t chunk_count; efs_ino_t *chunk_inos; uint32_t *chunk_idxs;};
struct unit_sent {int unused;}; struct report_held {int unused;};
static struct {struct efs_export export; int export_id;} g_client;
static uint64_t now, deadline;
static int mode, sends, replays, pauses, resolves, remarks, releases, drops, commits, freed;
static int expected_cn, reply_at, transient, lock_depth, replay_result;
static int fake_clock_gettime(clockid_t c,struct timespec *t){(void)c;t->tv_sec=now/1000;t->tv_nsec=(now%1000)*1000000;return 0;}
#define clock_gettime fake_clock_gettime
static uint64_t report_clock_ms(void){return now;}
static uint64_t report_mono_ms(void){return now;}
static uint64_t efs_client_rpc_deadline_ms(void){return deadline;}
static void efs_client_rpc_set_deadline_ms(uint64_t d){deadline=d;}
static int efs_client_rpc_past_deadline(void){return deadline && now>=deadline;}
static void dcache_cycle_sent(const struct efs_chunk_rec *r,uint64_t s){(void)r;(void)s;}
static int report_send_records(struct efs_chunk_rec *r,uint32_t n,struct efs_ino_size_rec *i,uint32_t in,int sync,struct efs_report_pubid *p){
 (void)p;assert(sync && in==1 && i[0].ino==7);
 assert((int)n==(mode==5 && sends ? 0 : expected_cn));
 if(n)assert(r[0].ino==7);sends++;now++;
 /* A dead exit is diagnosed by a bounded number of sends, not a hang. */
 assert(sends<12);
 if(mode==3 || mode==6)return EFS_ERR_NET;
 if(mode==4)return EFS_ERR_IO;
 if(mode==2 && sends==2)return transient;
 if(reply_at && sends==reply_at)return EFS_OK;
 return EFS_ERR_STALE;
}
static uint64_t efs_client_rpc_last_sent(void){return 1;}
static int report_retry_pause(unsigned us){(void)us;pauses++;now++;return EFS_OK;}
static int report_replay_snapshot(struct dirty_snap *d,efs_ino_t ino,struct efs_chunk_rec *r,uint64_t *s,uint32_t cn,struct efs_ino_size_rec *i,uint32_t in){
 (void)d;(void)ino;(void)r;(void)s;(void)cn;(void)i;(void)in;replays++;return replay_result;
}
static void report_snapshot_lock(efs_ino_t i){(void)i;assert(!lock_depth++);}
static void report_snapshot_unlock(efs_ino_t i){(void)i;assert(!--lock_depth);}
int efs_export_get_chunk(struct efs_export *e,efs_ino_t ino,uint32_t ci,struct efs_chunk_entry *ce){
 (void)e;(void)ino;(void)ci;memset(ce,0,sizeof(*ce));ce->generation=10;
 if(mode==1)ce->delta_seq=replays;return 0;
}
static void putid_drop(efs_ino_t i,uint32_t c,uint64_t s){(void)i;(void)c;(void)s;assert(0);}
static uint64_t dcache_base_gen_of(efs_ino_t i,uint32_t c,int x){(void)i;(void)c;(void)x;return EFS_CHUNK_BASE_UNCOND;}
static int report_fill_owned(efs_ino_t i,uint32_t c,struct efs_chunk_rec *r,uint64_t *s,const efs_node_id_t *n){
 (void)i;(void)c;(void)n;if(mode==5 && replays)return 0;r->chunk_generation=20;r->put_seq=30;*s=30;return 1;
}
static void cbase_apply(struct efs_chunk_rec *r){(void)r;}
static int wb_error_record_add(efs_ino_t i){(void)i;assert(0);return 0;}
static void dcache_identity_abandon(efs_ino_t i,uint32_t c,uint64_t g,uint64_t s){(void)i;(void)c;(void)g;(void)s;assert(0);}
static void putid_drop_snapshot(efs_ino_t i,uint32_t c,uint64_t g,uint64_t s){(void)i;(void)c;(void)g;(void)s;drops++;}
static int report_units_shape(struct efs_chunk_rec *r,uint64_t *s,uint32_t *cn,struct unit_sent **u,uint32_t *un,struct report_held **h,uint32_t *hn){
 (void)r;(void)s;(void)cn;(void)u;(void)un;(void)h;(void)hn;return EFS_OK;
}
static void report_pubid_mint(struct efs_report_pubid *p){p->seq++;}
static int efs_client_rpc_report_resolve(int e,struct efs_chunk_rec *r,uint32_t cn,struct efs_ino_size_rec *i,uint32_t in,int sync,struct efs_report_pubid *p,uint64_t sent,int rc,efs_ino_t ino){
 (void)e;(void)r;(void)cn;(void)i;(void)in;(void)sync;(void)p;(void)ino;assert(sent==1);resolves++;return mode==3 ? EFS_OK : mode==6 ? EFS_ERR_STALE : rc;
}
static int dcache_trace_on(void){return 0;}
static void cbase_note(struct efs_chunk_rec *r){(void)r;commits++;}
static int dcache_note_committed(efs_ino_t i,uint32_t c,uint64_t b,uint64_t g,uint64_t s){(void)i;(void)c;(void)b;(void)g;(void)s;return 0;}
static void report_units_published(struct unit_sent *u,uint32_t n){(void)u;(void)n;}
static void report_units_remark(struct report_held *h,uint32_t n){(void)h;(void)n;}
static void pub_release(int p){(void)p;releases++;}
static void dirty_snap_free(struct dirty_snap *d){(void)d;freed++;}
static void dirty_snap_remark_locked(struct dirty_snap *d){(void)d;assert(lock_depth);remarks++;}
/* K171: an applied publication asks for a drain at once, one that kept its
 * records after a pause. */
static unsigned asked;
static void report_drain_again(unsigned ms){assert(!asked && !lock_depth && releases);asked=ms;}
static int run_loop(void);
static int run(void){asked=0;int rc=run_loop();assert(asked==(rc==EFS_OK?10u:100u));return rc;}
static int run_loop(void){
 efs_ino_t only_ino=7,inos[1]={7};uint32_t idxs[1]={0};int sync=1,pub=0,resolved=0,*resolved_stale=&resolved;
 uint64_t completion_deadline=17000;
 struct dirty_snap ds={.chunk_count=expected_cn,.chunk_inos=inos,.chunk_idxs=idxs};
 struct efs_chunk_rec *crecs=calloc(1,sizeof(*crecs));uint64_t *cseq=calloc(1,sizeof(*cseq));
 struct efs_ino_size_rec *irecs=calloc(1,sizeof(*irecs));uint32_t cn=expected_cn,in=1;
 crecs[0].ino=7;crecs[0].chunk_generation=20;crecs[0].put_seq=30;crecs[0].base_gen=EFS_CHUNK_BASE_UNCOND;cseq[0]=30;irecs[0].ino=7;
 struct unit_sent *usent=NULL;struct report_held *uheld=NULL;uint32_t nusent=0,nuheld=0;
 struct efs_report_pubid pubid={0};uint64_t report_sent=0;int shape_rc;
''' + loop + r'''
}
static void reset(int m,int cn){replay_result=EFS_OK;mode=m;expected_cn=cn;now=1000;deadline=0;reply_at=0;
 sends=replays=pauses=resolves=remarks=releases=drops=commits=freed=lock_depth=0;}
int main(void){
 reset(0,1);assert(run()==EFS_ERR_STALE);assert(sends==2 && replays==2 && resolves==0);
 assert(remarks==1 && releases==1 && freed==1 && !drops && !commits && !lock_depth && !deadline);
 reset(1,1);reply_at=5;assert(run()==EFS_OK);assert(sends==5 && replays==4 && commits==1 && drops==1 && !remarks);
 /* NET, NO_QUORUM and NOT_FOUND must reset comparison just as BUSY does. */
 int errors[]={EFS_ERR_BUSY,EFS_ERR_NET,EFS_ERR_NO_QUORUM,EFS_ERR_NOT_FOUND,EFS_ERR_NOT_PRIMARY};
 for(unsigned j=0;j<sizeof(errors)/sizeof(errors[0]);j++){
  reset(2,1);transient=errors[j];reply_at=4;assert(run()==EFS_OK);
  assert(sends==4 && replays==2 && !remarks && commits==1 && resolves==1);
 }
 /* An emptied rebuild still sends its inode records once before refusing. */
 reset(5,1);assert(run()==EFS_ERR_STALE);assert(sends==2 && replays==1 && remarks==1 && !resolves && !drops && !commits);
 reset(3,1);assert(run()==EFS_OK);assert(sends==8 && resolves==1 && commits==1 && !remarks);
 reset(4,1);assert(run()==EFS_ERR_IO);assert(sends==1 && resolves==1 && remarks==1 && !commits && !drops);
 reset(0,0);assert(run()==EFS_ERR_STALE);assert(sends==1 && !replays && !pauses && !resolves);
 assert(remarks==1 && releases==1 && freed==1 && !drops && !commits && !deadline);
 /* K170: a replay's budget cut (EFS_ERR_DRAIN_BUDGET) leaves the run unchanged, snapshot
  * retained: from the send loop's STALE round, and from the replay after a resolved PARTIAL. */
 reset(0,1);replay_result=-1000;assert(run()==-1000);
 assert(sends==1 && replays==1 && resolves==1 && remarks==1 && !commits && !drops && !lock_depth && !deadline);
 reset(6,1);replay_result=-1000;assert(run()==-1000);
 assert(sends==8 && replays==1 && resolves==1 && remarks==1 && !commits && !drops && !lock_depth && !deadline);
 puts("K122 production REPORT loop: constant/moving/reset/inode refusal and ownership PASS");return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k122-loop-') as d:
    p = Path(d)/'test.c'
    p.write_text(code)
    if os.environ.get('K122_HARNESS_DIR'):
        saved = Path(os.environ['K122_HARNESS_DIR'])
        saved.mkdir(parents=True, exist_ok=True)
        (saved/'harness.c').write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC','cc')) + cflags() + ['-std=gnu11','-Wall','-Wextra',
        '-Wno-misleading-indentation','-I'+str(root/'include'),str(p),'-o',str(Path(d)/'test')],check=True)
    subprocess.run(wrap() + [str(Path(d)/'test')],check=True)
