#!/usr/bin/env python3
"""U1: production worker, snapshot, completion and pin lifetime with boundaries.

U1_WORKER_SOURCE substitutes only worker+job layout for baseline regression.
U1_SUPPORT_SOURCE substitutes snapshot/completion helpers for focused mutants.
This is not daemon/FUSE qualification. Generated TU/binary/log identities can
be retained with U1_TEST_OUT (must be fresh and outside Git).
"""
import dcache_own
from pathlib import Path
import hashlib
import json
import os
import re
import shlex
import subprocess
import tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
source = Path(os.environ.get('U1_SUPPORT_SOURCE', root / 'src/client/write.c'))
worker = Path(os.environ.get('U1_WORKER_SOURCE', source))
legacy = Path(os.environ.get('U1_LEGACY_SOURCE', source))
completion = Path(os.environ.get('U1_COMPLETE_SOURCE', source))
w, v = source.read_text(), worker.read_text()


def fn(text, name):
    m = re.search(r'^static [^\n;]*\b' + name + r'\([^;]+?\)\n\{', text, re.M)
    assert m, name
    return text[m.start():text.index('\n}', m.end()) + 2]


def block(text, name):
    a = text.index('struct ' + name + ' {')
    return text[a:text.index('\n};', a) + 3]


# Retain support for U1_WORKER_SOURCE baseline mutants without a parked path.
parked_upload = ''
if 'struct parked_put {' in v:
    if 'int pressure_take;' in v:
        parked_upload = '#define TEST_PRESSURE_TAKE\n'
    parked_upload += block(v, 'parked_put') + r"""
#define TEST_PARKED_WORKER
static int drain, marks, admission_rc;
static void reclaim_kick(int stored){assert(stored&&!drain);}
int put_win_quota(efs_ino_t i,uint32_t c,uint64_t seq,int final){(void)i;(void)c;(void)seq;assert(final&&!drain);return 0;}
void efs_buf_drain_enter(void){assert(!drain);drain=1;}
void efs_buf_drain_leave(void){assert(drain);drain=0;}
void put_win_marked(efs_ino_t i,uint32_t c,uint64_t seq){
 assert(!drain&&windows==1&&i==7&&!c&&seq==last_order);marks++;
}
/* The RPC boundary returns control once, then delivers the saved answer.
 * Use the same transport stub as the synchronous worker after admission. */
static int dcache_put_now_budgeted(efs_ino_t i,uint32_t c,const uint8_t *p,uint32_t n,
 uint64_t bg,uint64_t q,uint32_t end,uint32_t off,uint32_t len,
 const struct efs_chunk_entry *obs,struct parked_put *park){
 assert(drain&&park&&park->job->flush_buf==p);
#ifdef TEST_PRESSURE_TAKE
 assert(efs_put_background==!park->job->pressure_take);
#else
 assert(efs_put_background);
#endif
 if(!park->queued){park->queued=1;return EFS_OK;}
 park->queued=0;
 if(admission_rc)return admission_rc;
 return dcache_put_now(i,c,p,n,bg,q,end,off,len,obs);
}
""" + fn(v, 'pool_upload') + '\n'


code = dcache_own.CREDIT + r'''
#include "client_internal.h"
extern uint64_t g_dcache_seq; /* K485 */
uint64_t efs_client_seq_next(void){return __atomic_add_fetch(&g_dcache_seq,1,__ATOMIC_RELAXED);}
static uint64_t g_puts_done;
#include "efs/write_extent.h"
#include "efs/writer_state.h"
#include "efs/put_ticket.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <unistd.h>
#include <pthread.h>
void efs_buf_pressure_progress(void){}
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CS (128*1024)
#define DCACHE_NR 32
#define DTRACE(...) ((void)0)
''' + block(w, 'dcache_ent') + dcache_own.block(w) + '\n' + block(v, 'chunk_put_job') + r'''
_Static_assert(sizeof(struct dcache_ent)<=EFS_DCACHE_ENTRY_BUDGET,"entry budget");
struct {struct dcache_ent e[1];} g_dcache;
struct efs_client g_client;
uint64_t fault_deadline;
uint64_t efs_client_rpc_deadline_ms(void){return fault_deadline;}
pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER, io=PTHREAD_MUTEX_INITIALIZER;
pthread_mutex_t g_dcache_pin_mu=PTHREAD_MUTEX_INITIALIZER;
uint64_t pin_keys[2],pin_counts[2],*g_dcache_pin_keys=pin_keys,*g_dcache_pin_counts=pin_counts;
uint64_t g_dcache_pin_mask=1,g_dcache_pin_count,g_dcache_seq;
int windows,put_error,refuse_patch,alloc_failure,another_owner,legacy_ack_race,puts,lost;
void wb_error_record_lost(efs_ino_t i){assert(i==7);lost++;}
uint64_t last_order;
uint8_t sent[CS];
uint32_t dcache_slot(efs_ino_t i,uint32_t c){assert(i==7&&c==0);return 0;}
pthread_mutex_t *dcache_mu(uint32_t s){(void)s;return &mu;}
pthread_mutex_t *dcache_io_mu(uint32_t s){(void)s;return &io;}
struct dcache_ent *dcache_find(uint32_t s,efs_ino_t i,uint32_t c){(void)s;return g_dcache.e[0].data&&g_dcache.e[0].ino==i&&g_dcache.e[0].ci==c?&g_dcache.e[0]:NULL;}
struct dcache_ent *dcache_find_meta(uint32_t s,efs_ino_t i,uint32_t c){(void)s;return g_dcache.e[0].ino==i&&g_dcache.e[0].ci==c?&g_dcache.e[0]:NULL;}
void dcache_dirty_unlink(struct dcache_ent *e,uint32_t s){(void)s;e->on_dirty=0;}
void dcache_set_dirty(struct dcache_ent *e,uint32_t s){(void)s;e->dirty=1;}
void dcache_note_dirty_bytes(int64_t n){(void)n;}
int put_win_open(efs_ino_t i,uint32_t ci,uint64_t q){(void)ci;(void)q;assert(i==7);windows++;return 0;}
void put_win_close(efs_ino_t i,uint32_t ci){(void)ci;assert(i==7&&windows>0);windows--;}
void put_win_failed(efs_ino_t i,uint32_t ci){(void)i;(void)ci;} /* K249: no flush of fsync()/close() runs here */
static __attribute__((unused)) void report_idle_ask(efs_ino_t i){(void)i;}
int put_win_busy(efs_ino_t i){(void)i;return windows!=0;}
static __attribute__((unused)) void meta_flush_enqueue(efs_ino_t i){(void)i;}
static __attribute__((unused)) void meta_flush_queue(efs_ino_t i,unsigned d){(void)i;(void)d;}
void *efs_buf_alloc(uint32_t n){return alloc_failure?NULL:malloc(n);}
void *efs_buf_alloc_result(uint32_t n,int *rc){void *p=efs_buf_alloc(n);*rc=p?EFS_OK:EFS_ERR_NOMEM;return p;}
void efs_buf_free(void *p,uint32_t n){(void)n;free(p);}
int dcache_fetch_merge_base(efs_ino_t i,uint32_t c,uint8_t *b,uint32_t n,struct efs_chunk_entry *o,int *h){(void)i;(void)c;memset(b,'A',n);memset(o,0,sizeof(*o));o->generation=7;*h=1;return EFS_OK;}
void dcache_ensure(void){}
void dcache_pin_add(struct dcache_ent *e){if(!e->pin_held){e->pin_held=1;pin_keys[1]=7;pin_counts[1]=1;g_dcache_pin_count=1;}}
uint64_t dcache_seq_now(void){return 40;}
static int dcache_cut_at_lost(struct dcache_ent *e,uint32_t s){(void)e;(void)s;return 1;} /* no byte given up: test_put_window_callers.py */
void span_of(efs_ino_t i,uint32_t c,uint64_t g,const uint64_t *own,uint32_t cs,uint32_t *off,uint32_t *len){(void)i;(void)c;(void)g;(void)own;(void)cs;*off=*len=0;}
int dcache_retire_gone(efs_ino_t i,uint32_t c,int rc){(void)i;(void)c;(void)rc;return 0;}
uint32_t data_chunk_size(void){return CS;}
static __attribute__((unused)) __thread int t_slot_put; /* write.c, EFS_FAULTS: the slot flush's upload (K249) */
static __attribute__((unused)) void dcache_given_up_drop(efs_ino_t i,uint32_t c,uint64_t g,uint64_t s){(void)i;(void)c;(void)g;(void)s;assert(0);} /* K217: no entry here is marked */
static __attribute__((unused)) int shared_take_back_chunk(efs_ino_t i,uint32_t c){(void)i;(void)c;assert(0);return 0;} /* K236: no entry here is taken back */
''' + '\n'.join(fn(w, name) for name in (
    'u1_fault_hold', 'u1_fault_patch_refused', 'dcache_since_reset', 'dcache_seq_next', 'dcache_full_overwrite', 'dcache_pin_release',
    'dcache_snapshot_done_locked', 'dcache_snapshot_done', 'dcache_snapshot_superseded', 'dcache_snapshot_committed_after',
    'dcache_install_image', 'dcache_steal_dirty_budgeted')) + r'''
int dcache_steal_dirty(efs_ino_t i,uint32_t c,uint8_t **b,uint32_t *n,uint64_t *g,uint64_t *q,uint32_t *e,uint32_t *o,uint32_t *l,struct efs_chunk_entry *obs,int *h)
{return dcache_steal_dirty_budgeted(i,c,b,n,g,q,e,o,l,obs,h);}
''' + fn(w, 'dcache_flush_keep') + '\n' + fn(completion.read_text(), 'dcache_flush_complete') + r'''
struct chunk_put_job other;
uint8_t *other_copy;
int dcache_try_patch_run(efs_ino_t i,uint64_t off,uint32_t n,const uint8_t *p){
 assert(i==7&&off+n<=CS);if(refuse_patch)return -1;
 struct dcache_ent *e=&g_dcache.e[0];assert(e->data&&e->len==CS);
 pthread_mutex_lock(&mu);memcpy(e->data+off,p,n);e->dirty=1;pthread_mutex_unlock(&mu);
 if(another_owner){int h;other=(struct chunk_put_job){.ino=7};
  assert(dcache_steal_dirty(7,0,&other_copy,&other.flush_len,&other.flush_base_gen,&other.flush_seq,&other.flush_end,&other.flush_delta_off,&other.flush_delta_len,&other.flush_obs,&h)==1);}
 return 0;
}
int dcache_put_now(efs_ino_t i,uint32_t c,const uint8_t *p,uint32_t n,uint64_t bg,uint64_t q,uint32_t end,uint32_t off,uint32_t len,const struct efs_chunk_entry *obs){
 (void)bg;(void)off;(void)len;(void)obs;assert(i==7&&!c&&n==CS&&end==CS);
 last_order=q;puts++;memcpy(sent,p,n);
 if(legacy_ack_race){struct dcache_ent *e=&g_dcache.e[0];pthread_mutex_lock(&mu);
  e->snap_seq=++g_dcache_seq;e->object_seq=e->snap_seq;e->img_seq=e->snap_seq;
  e->object_gen=100+e->snap_seq;e->base_gen=999;
  if(legacy_ack_race!=3){e->committed_seq=e->object_seq;e->committed_object=e->object_gen;}
  dcache_pin_release(e);
  if(legacy_ack_race==1){free(e->data);e->data=NULL;e->len=0;e->have_base=0;}
  else {memset(e->data,'C',e->len);e->dirty=1;}
  pthread_mutex_unlock(&mu);return put_error;}
 if(put_error)return put_error;
 if(!dcache_snapshot_superseded(i,c,q)){struct dcache_ent *e=&g_dcache.e[0];e->object_seq=q;e->object_gen=100+q;}
 return EFS_OK;
}
/* Old worker transport adapters allow baseline to compile and run. Its
 * absent order/body ownership must fail at runtime, never at compilation. */
__thread uint64_t efs_put_snap_order;
__thread int efs_put_background; /* K531: put_ticket_owner.c's */
uint32_t data_frag_size(void){return CS/2;}
int efs_bytes_are_zero(const void *p,size_t n){const uint8_t *b=p;for(size_t i=0;i<n;i++)if(b[i])return 0;return 1;}
void efs_hash_zero_fragment_len(size_t n,uint8_t *p){(void)n;memset(p,0,EFS_SUM_SIZE);}
void efs_place_fragments(const struct efs_node *n,uint32_t count,efs_ino_t i,uint32_t ci,efs_node_id_t *out){(void)n;(void)count;(void)i;(void)ci;for(int k=0;k<3;k++)out[k]=k+1;}
int efs_encode_chunk(const uint8_t *p,size_t n,size_t cs,uint8_t *out[EFS_NUM_FRAGMENTS]){(void)p;(void)n;memset(out[2],0,cs/2);return EFS_OK;}
void hash_write_fragments(const uint8_t **p,uint32_t f,uint32_t cs,int z,uint64_t st,uint64_t lo,uint64_t hi,uint8_t out[3][EFS_SUM_SIZE]){(void)p;(void)f;(void)cs;(void)z;(void)st;(void)lo;(void)hi;memset(out,0,3*EFS_SUM_SIZE);}
/* Only the wave 105 worker (baseline mutant, K122_FLUSH_DIRECT_SOURCE/U1_WORKER_SOURCE) calls this; the branch has no efs_dcache_drop. */
__attribute__((unused)) void efs_dcache_drop(efs_ino_t i,uint32_t c){(void)i;(void)c;free(g_dcache.e[0].data);g_dcache.e[0].data=NULL;}
void efs_rdcache_invalidate(efs_ino_t i,uint32_t c){(void)i;(void)c;}
int efs_client_put_admit(efs_ino_t i,uint32_t c,const efs_node_id_t n[EFS_NUM_FRAGMENTS],const uint8_t ck[3][EFS_SUM_SIZE],uint32_t f,uint32_t o,uint32_t l,struct efs_put_ticket *t){(void)i;(void)c;(void)n;(void)ck;(void)f;(void)o;(void)l;last_order=efs_put_snap_order;puts++;memset(sent,0,CS);t->object=100;return EFS_OK;}
int efs_client_put_fragments_parallel(efs_ino_t i,uint32_t c,efs_node_id_t n[EFS_NUM_FRAGMENTS],const uint8_t *p[EFS_NUM_FRAGMENTS],uint32_t f,const uint8_t ck[3][EFS_SUM_SIZE],uint32_t o,uint32_t l,struct efs_put_ticket *t){(void)i;(void)c;(void)n;(void)ck;(void)o;(void)l;last_order=efs_put_snap_order;puts++;memcpy(sent,p[0],f);memcpy(sent+f,p[1],f);t->object=100;return EFS_OK;}
int dcache_store(efs_ino_t i,uint32_t c,const uint8_t *p,uint32_t n){(void)i;(void)c;(void)p;(void)n;return -1;}
void frag_ptrs(uint8_t *b,uint32_t n,uint8_t **p){for(int i=0;i<3;i++)p[i]=b+i*n;}
int assemble_write_chunk(efs_ino_t i,uint64_t old,uint64_t off,const char *p,uint64_t start,uint64_t lo,uint64_t hi,uint32_t n,uint8_t *out,int *z){(void)i;(void)old;(void)off;(void)p;(void)start;(void)lo;(void)hi;(void)n;(void)out;(void)z;return EFS_ERR_IO;}
''' + parked_upload + fn(v, 'steal_and_put') + '\n' + fn(v, 'chunk_put_worker') + '\n' + fn(legacy.read_text(), 'dcache_flush_slot_inner_budgeted') + r'''
static void reset(void){
 free(g_dcache.e[0].data);own_zap(&g_dcache.e[0]);memset(&g_dcache,0,sizeof(g_dcache));
 g_dcache.e[0]=(struct dcache_ent){.ino=7,.data=malloc(CS),.len=CS,.dirty=1,.have_base=1,.base_gen=EFS_CHUNK_BASE_UNCOND,.pin_held=1,.wend=CS};
 assert(g_dcache.e[0].data);memset(g_dcache.e[0].data,'A',CS);
 memset(pin_keys,0,sizeof(pin_keys));memset(pin_counts,0,sizeof(pin_counts));pin_keys[1]=7;pin_counts[1]=1;g_dcache_pin_count=1;
 windows=put_error=refuse_patch=alloc_failure=another_owner=legacy_ack_race=puts=0;last_order=0;
}
static void exact(const uint8_t *b,uint8_t ch){assert(b);for(unsigned i=0;i<CS;i++)assert(b[i]==ch);}
struct delayed_copy {struct chunk_put_job job;uint8_t *copy;pthread_mutex_t lock;pthread_cond_t cv;int started,release;};
static void *complete_late(void *arg){
 struct delayed_copy *d=arg;pthread_mutex_lock(&d->lock);d->started=1;pthread_cond_broadcast(&d->cv);
 while(!d->release) { pthread_cond_wait(&d->cv,&d->lock); }
 pthread_mutex_unlock(&d->lock);
 assert(dcache_snapshot_superseded(7,0,d->job.flush_seq));
 d->job.rc=dcache_put_now(7,0,d->copy,d->job.flush_len,d->job.flush_base_gen,d->job.flush_seq,d->job.flush_end,0,0,NULL);
 assert(dcache_flush_complete(&d->job,&d->copy,d->job.flush_len)==EFS_OK);return NULL;
}
static void legacy_tests(int acknowledged){
 for(int full=0;full<2;full++)for(int failed=acknowledged==3?1:0;failed<2;failed++){
  reset();if(!full){g_dcache.e[0].base_gen=7;own_set(&g_dcache.e[0],0,16);}
  legacy_ack_race=acknowledged;put_error=failed?EFS_ERR_IO:EFS_OK;
  int rc=dcache_flush_slot_inner_budgeted(0,7,1);struct dcache_ent *e=&g_dcache.e[0];
  assert(!windows&&!e->snapshots);assert(e->ino==7);
  assert(rc==((acknowledged==1||acknowledged==2)?EFS_OK:put_error));
  if(acknowledged==1){assert(!e->pin_held&&!e->data&&e->base_gen==999&&e->committed_seq==e->object_seq);}
  else if(acknowledged){assert(e->pin_held&&e->dirty&&e->base_gen==999);exact(e->data,'C');}
  else {assert(e->pin_held);exact(e->data,'A');assert(e->dirty==failed);}
 }
}
int main(void){
 const char *audit=getenv("U1_AUDIT_CASE");
 if(audit){legacy_tests(!strcmp(audit,"legacy-acked")?1:!strcmp(audit,"legacy-retained")?2:!strcmp(audit,"legacy-dirty-only")?3:0);free(g_dcache.e[0].data);puts("U1 legacy audit PASS");return 0;}
 const char *tmp=getenv("TMPDIR");if(!tmp||!*tmp)tmp="/tmp";
 char dir[192];int dn=snprintf(dir,sizeof(dir),"%s/efs-u1-gate-XXXXXX",tmp);
 assert(dn>0&&(size_t)dn<sizeof(dir));assert(mkdtemp(dir));
 char control[256],fifo[256],ready[288];
 snprintf(control,sizeof(control),"%s/control",dir);snprintf(fifo,sizeof(fifo),"%s/release",dir);snprintf(ready,sizeof(ready),"%s.ready",fifo);
 assert(!mkfifo(fifo,0600));int gate=open(fifo,O_RDWR|O_NONBLOCK);assert(gate>=0);
 assert(!setenv("EFS_FAULT_U1_HOLD",control,1));
 FILE *ctl=fopen(control,"w");assert(ctl);fprintf(ctl,"detached 0 %s\n",fifo);fclose(ctl);
 assert(u1_fault_hold("detached",7,1)==EFS_OK && !access(control,F_OK));
 assert(write(gate,"R",1)==1);assert(u1_fault_hold("detached",7,0)==EFS_OK);
 assert(access(control,F_OK)<0 && !access(ready,F_OK));assert(!unlink(ready));
 ctl=fopen(control,"w");assert(ctl);fprintf(ctl,"detached 0 %s\n",fifo);fclose(ctl);
 fault_deadline=1;assert(u1_fault_hold("detached",7,0)==EFS_ERR_BUSY);fault_deadline=0;
 assert(!unlink(ready));
 /* K249: with an inode named, another inode's chunk is not held; the named one is, and L fails it. */
 ctl=fopen(control,"w");assert(ctl);fprintf(ctl,"slot-put 0 %s 99\n",fifo);fclose(ctl);
 assert(u1_fault_hold("slot-put",7,0)==EFS_OK && !access(control,F_OK));
 ctl=fopen(control,"w");assert(ctl);fprintf(ctl,"slot-put 0 %s 7\n",fifo);fclose(ctl);
 assert(write(gate,"L",1)==1);assert(u1_fault_hold("slot-put",7,0)==EFS_ERR_IO&&access(control,F_OK)<0);
 assert(!unlink(ready));
 /* A timed-out real detachment restores dirty ownership and closes its
  * exact window/reference, rather than publishing without the gate. */
 reset();ctl=fopen(control,"w");assert(ctl);fprintf(ctl,"detached 0 %s\n",fifo);fclose(ctl);
 fault_deadline=1;struct chunk_put_job timed={.ino=7};uint8_t *timed_copy;int timed_obs;
 assert(dcache_steal_dirty(7,0,&timed_copy,&timed.flush_len,&timed.flush_base_gen,&timed.flush_seq,&timed.flush_end,&timed.flush_delta_off,&timed.flush_delta_len,&timed.flush_obs,&timed_obs)==EFS_ERR_BUSY);
 assert(!timed_copy&&!windows&&!g_dcache.e[0].snapshots&&g_dcache.e[0].dirty);
 exact(g_dcache.e[0].data,'A');fault_deadline=0;assert(!unlink(ready));unsetenv("EFS_FAULT_U1_HOLD");
 assert(!setenv("EFS_FAULT_U1_PATCH_REFUSE",control,1));
 ctl=fopen(control,"w");assert(ctl);fputs("1\n",ctl);fclose(ctl);
 assert(!u1_fault_patch_refused(7,0));assert(u1_fault_patch_refused(7,1));assert(!u1_fault_patch_refused(7,1));
 unsetenv("EFS_FAULT_U1_PATCH_REFUSE");close(gate);assert(!unlink(fifo));assert(!rmdir(dir));
 uint8_t *p=malloc(CS);assert(p);
 for(int zero=0;zero<2;zero++){
  reset();memset(p,zero?0:'B',CS);
  struct chunk_put_job old={.ino=7};uint8_t *copy;int h;
  assert(dcache_steal_dirty(7,0,&copy,&old.flush_len,&old.flush_base_gen,&old.flush_seq,&old.flush_end,&old.flush_delta_off,&old.flush_delta_len,&old.flush_obs,&h)==1);
  exact(copy,'A');assert(windows==1&&g_dcache.e[0].snapshots==1);
  struct delayed_copy delayed={.job=old,.copy=copy,.lock=PTHREAD_MUTEX_INITIALIZER,.cv=PTHREAD_COND_INITIALIZER};
  pthread_t late;assert(!pthread_create(&late,NULL,complete_late,&delayed));
  pthread_mutex_lock(&delayed.lock);while(!delayed.started)pthread_cond_wait(&delayed.cv,&delayed.lock);pthread_mutex_unlock(&delayed.lock);
  struct chunk_put_job j={.ino=7,.buf=(char *)p,.end=CS};chunk_put_worker(&j);
  assert(j.rc==EFS_OK&&last_order>old.flush_seq&&j.deferred);
  exact(sent,zero?0:'B');exact(g_dcache.e[0].data,zero?0:'B');
  assert(windows==1&&g_dcache.e[0].snapshots==1);
  /* A newer REPORT ACK cannot evict the watermark while old is held. */
  struct dcache_ent *e=&g_dcache.e[0];pthread_mutex_lock(&mu);e->committed_object=e->object_gen;e->committed_seq=e->object_seq;
  dcache_pin_release(e);assert(e->pin_held);pthread_mutex_unlock(&mu);assert(dcache_snapshot_superseded(7,0,old.flush_seq));
  put_error=zero?EFS_ERR_IO:EFS_OK; /* late failure after newer ACK is obsolete */
  pthread_mutex_lock(&delayed.lock);delayed.release=1;pthread_cond_broadcast(&delayed.cv);pthread_mutex_unlock(&delayed.lock);
  assert(!pthread_join(late,NULL));pthread_mutex_destroy(&delayed.lock);pthread_cond_destroy(&delayed.cv);
  assert(!delayed.copy&&!windows&&!e->snapshots&&!e->pin_held);exact(e->data,zero?0:'B');
 }
 reset();memset(p,'B',CS);put_error=EFS_ERR_IO;
 struct chunk_put_job j={.ino=7,.buf=(char *)p,.end=CS};chunk_put_worker(&j);
 assert(j.rc==EFS_OK&&g_dcache.e[0].dirty&&!windows&&!g_dcache.e[0].snapshots);exact(g_dcache.e[0].data,'B'); /* K252: accepted, the flush reports the failed PUT */
 uint64_t failed=last_order;put_error=0;chunk_put_worker(&j);
 assert(j.rc==EFS_OK&&last_order>failed&&!windows);exact(g_dcache.e[0].data,'B');
 reset();refuse_patch=1;chunk_put_worker(&j);assert(j.rc==EFS_ERR_IO&&!puts&&!windows&&lost==1);exact(g_dcache.e[0].data,'A');assert(g_dcache.e[0].dirty);
 reset();alloc_failure=1;chunk_put_worker(&j);assert(j.rc==EFS_OK&&!windows&&!g_dcache.e[0].snapshots&&lost==1); /* steal refused: bytes stay dirty, no error */exact(g_dcache.e[0].data,'B');assert(g_dcache.e[0].dirty);
 alloc_failure=0;chunk_put_worker(&j);assert(j.rc==EFS_OK&&!windows&&last_order);exact(g_dcache.e[0].data,'B');
 reset();another_owner=1;chunk_put_worker(&j);assert(j.rc==EFS_OK&&j.deferred&&windows==1&&!puts);
 other.rc=EFS_ERR_IO;assert(dcache_flush_complete(&other,&other_copy,other.flush_len)==EFS_ERR_IO);assert(!windows&&g_dcache.e[0].dirty);exact(g_dcache.e[0].data,'B');
#ifdef TEST_PARKED_WORKER
 /* Park and resume the real worker. The caller buffer changes while the
  * snapshot is parked, so a second patch or a fresh steal cannot pass. */
 for(int denied=0;denied<=1;denied++){
  reset();memset(p,'B',CS);marks=0;admission_rc=denied?EFS_ERR_IO:EFS_OK;
  struct chunk_put_job held={.ino=7,.buf=(char *)p,.end=CS};
  struct parked_put park={.job=&held};held.park=&park;
  chunk_put_worker(&held);
  assert(park.queued&&held.deferred&&held.flush_seq&&held.flush_buf);
  assert(!drain&&!efs_put_background&&!marks&&!puts&&windows==1&&g_dcache.e[0].snapshots==1);
  uint64_t order=held.flush_seq;exact(held.flush_buf,'B');memset(p,'C',CS);
  chunk_put_worker(&held);
  assert(!park.queued&&!drain&&!efs_put_background&&!held.flush_buf&&held.flush_seq==order);
  assert(held.rc==EFS_OK&&!windows&&!g_dcache.e[0].snapshots);
  assert(marks==!denied&&puts==!denied);exact(g_dcache.e[0].data,'B');
  if(denied)assert(g_dcache.e[0].dirty); /* K252: accepted, retry on flush */
  else {assert(last_order==order);exact(sent,'B');}
 }
#endif
#ifdef TEST_PRESSURE_TAKE
 /* Pressure jobs keep the flush's admission class, close one window
  * after resumption and return a refused PUT to the pressure owner. */
 for(int denied=0;denied<=1;denied++){
  reset();marks=0;admission_rc=denied?EFS_ERR_IO:EFS_OK;
  g_dcache.e[0].base_gen=7;own_set(&g_dcache.e[0],0,16);
  struct chunk_put_job held={.ino=7,.pressure_take=1};
  struct parked_put park={.job=&held};held.park=&park;
  chunk_put_worker(&held);
  assert(held.take_rc==1&&park.queued&&!held.deferred&&held.flush_buf&&held.flush_seq);
  assert(!drain&&!efs_put_background&&!marks&&!puts&&windows==1&&g_dcache.e[0].snapshots==1);
  uint64_t order=held.flush_seq;
  chunk_put_worker(&held);
  assert(held.take_rc==1&&!park.queued&&!held.flush_buf&&held.flush_seq==order);
  assert(!drain&&!efs_put_background&&held.rc==admission_rc&&!windows&&!g_dcache.e[0].snapshots);
  assert(puts==!denied&&marks==!denied&&g_dcache.e[0].dirty==denied);
  exact(g_dcache.e[0].data,'A');
  if(!denied){assert(last_order==order);exact(sent,'A');}
 }
 reset();alloc_failure=1;
 struct chunk_put_job failed_take={.ino=7,.pressure_take=1};
 chunk_put_worker(&failed_take);
 assert(failed_take.take_rc==EFS_ERR_NOMEM&&!puts&&!windows&&g_dcache.e[0].dirty);
#endif
 legacy_tests(0);legacy_tests(1);legacy_tests(2);legacy_tests(3);
 free(g_dcache.e[0].data);g_dcache.e[0].data=NULL;free(p);
 puts("U1 owned worker: order, zero bytes, ACK lifetime, allocation/PUT failure and retry PASS");return 0;
}
'''
# Avoid a clash with libc puts while retaining an observable counter.
code = re.sub(r'\bputs\b(?!\s*\()', 'puts_sent', code)


def run(out):
    c = out / 'test.c'
    c.write_text(code)
    exe = out / 'test'
    cc = shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
        '-std=gnu11', '-DEFS_FAULTS=1', '-Wall', '-Wextra', '-Werror', '-pthread', '-I' + str(root / 'include'),
        '-I' + str(root / 'src/client'), str(c), '-o', str(exe)]
    commands = {'compile': cc, 'run': wrap() + [str(exe)]}
    git_head = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'], capture_output=True, text=True)
    (out / 'identity.json').write_text(json.dumps({
        'head': git_head.stdout.strip() if git_head.returncode == 0 else None,
        'git_metadata_available': git_head.returncode == 0,
        'worker_source': str(worker), 'worker_sha256': hashlib.sha256(worker.read_bytes()).hexdigest(),
        'support_source': str(source), 'support_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
        'legacy_source_sha256': hashlib.sha256(legacy.read_bytes()).hexdigest(),
        'completion_source_sha256': hashlib.sha256(completion.read_bytes()).hexdigest(),
        'audit_case': os.environ.get('U1_AUDIT_CASE'),
        'worker_function_sha256': hashlib.sha256(fn(v, 'chunk_put_worker').encode()).hexdigest(),
        'driver_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'commands': commands}, indent=2) + '\n')
    with (out / 'compile.log').open('w') as log:
        built = subprocess.run(cc, stdout=log, stderr=subprocess.STDOUT)
    rc = None
    if built.returncode == 0:
        with (out / 'run.log').open('w') as log:
            try:
                rc = subprocess.run(commands['run'], stdout=log, stderr=subprocess.STDOUT, timeout=10).returncode
            except subprocess.TimeoutExpired:
                rc = 'TIMEOUT'
    (out / 'exit.json').write_text(json.dumps({'compile': built.returncode, 'run': rc}) + '\n')
    (out / 'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n'
                                          for p in sorted(out.iterdir()) if p.is_file() and p.name != 'SHA256SUMS'))
    if built.returncode:
        print((out / 'compile.log').read_text())
    elif rc:
        print((out / 'run.log').read_text())
    assert built.returncode == 0 and rc == 0, (built.returncode, rc, out)
    print((out / 'run.log').read_text(), end='')


if os.environ.get('U1_TEST_OUT'):
    out = Path(os.environ['U1_TEST_OUT']).resolve()
    assert out != root and root not in out.parents, 'evidence must be outside Git'
    out.mkdir(parents=True, exist_ok=False)
    run(out)
else:
    with tempfile.TemporaryDirectory(prefix='efs-u1-owned-') as directory:
        run(Path(directory))
