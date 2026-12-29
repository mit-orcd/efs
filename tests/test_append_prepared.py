#!/usr/bin/env python3
"""Actual prepared cache/unit/pub-slot code, allocator and two FUSE wrappers.
Storage/RPC are modeled; no mounted or physical failure claim.
"""
from pathlib import Path
import ast, os, shlex, subprocess, tempfile, sys, resource, signal
import unit_block
root = Path(__file__).resolve().parents[1]
fixture = root/'tests/test_client_memory.py'
nodes=[]
for n in ast.parse(fixture.read_text()).body:
    if isinstance(n, ast.With): break
    nodes.append(n)
ns={'__file__':str(fixture)}
exec(compile(ast.Module(body=nodes,type_ignores=[]),str(fixture),'exec'),ns)
fn=ns['function'];block=ns['block'];w=ns['w'];f=ns['f']
c=ns['source'].split('int main(void)')[0]
c=c.replace('static int write_accept_begin(efs_ino_t ino){(void)ino;return 0;}','static int write_accept_begin(efs_ino_t ino);')
c=c.replace('static void write_accept_end(int slot){(void)slot;}','static void write_accept_end(int slot);')
c += r'''
#include <fcntl.h>
int efs_wb_inode_stalled(efs_ino_t i){(void)i;return 0;}
static int allocation_after=-1;
static void efs_buf_fault_alloc_after(int count){allocation_after=count;}
static int refuse_allocation(void){if(allocation_after<0)return 0;if(!allocation_after)return 1;allocation_after--;return 0;}
static void *test_calloc(size_t n,size_t size){return refuse_allocation()?NULL:calloc(n,size);}
#if __has_include(<valgrind/memcheck.h>)
#include <valgrind/memcheck.h>
#else
#define VALGRIND_MAKE_MEM_UNDEFINED(p,n) ((void)0)
#define VALGRIND_CHECK_MEM_IS_DEFINED(p,n) 0
#endif
static uint8_t *bodies[64];static unsigned nbodies;static uint64_t cleared;
static void *test_body(uint32_t n){
 if(refuse_allocation())return NULL;
 uint8_t *b=efs_buf_alloc(n);if(b){memset(b,0xA5,n);(void)VALGRIND_MAKE_MEM_UNDEFINED(b,n);bodies[nbodies++%64]=b;}return b;
}
/* K603: from the moment the cache can see a body, all of it is the append's bytes or zero. */
static uint64_t want_at;static size_t want_len;static const uint8_t *want_src;static unsigned checked_takes;
static void *counted_memset(void *d,int v,size_t n){
 for(unsigned i=0;i<64;i++)if(bodies[i]&&(uint8_t*)d>=bodies[i]&&(uint8_t*)d<bodies[i]+EFS_CHUNK_SIZE){cleared+=n;break;}
 return memset(d,v,n);
}
static void *test_meta(size_t n){return refuse_allocation()?NULL:efs_buf_metadata_alloc(n);}
#define calloc test_calloc
#define efs_buf_alloc test_body
#define efs_buf_metadata_alloc test_meta
static int dirty_set_has(uint64_t *keys,uint64_t mask,efs_ino_t ino){(void)keys;(void)mask;(void)ino;return 0;}
static uint64_t report_clock_ms(void){return stats_now_ms();}
static void meta_flush_enqueue(efs_ino_t ino){(void)ino;}
static uint64_t reflected;
void efs_client_lock_dir(efs_ino_t ino){assert(ino==1);}
void efs_client_unlock_dir(efs_ino_t ino){assert(ino==1);}
int efs_export_get_inode(struct efs_export *ex,efs_ino_t ino,struct efs_inode *out){(void)ex;assert(ino==1);out->size=reflected;return EFS_OK;}
int efs_export_set_size(struct efs_export *ex,efs_ino_t ino,uint64_t end){(void)ex;assert(ino==1);reflected=end;return EFS_OK;}
void efs_rdcache_invalidate(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;}
struct ino_dirty; /* the slots' missed asks: no flush pool here */
static struct ino_dirty *idirty_find(efs_ino_t ino){(void)ino;return NULL;}
static void meta_flush_queue(efs_ino_t ino,unsigned delay){(void)ino;(void)delay;}
'''+w[w.index('#define PUB_SLOTS'):w.index('/* ---- end of the publication slots ---- */')]
# K272: the size growth a write() other than O_APPEND leaves, from the production functions.
note_size=''.join('\n'+fn(w,name) for name in ('dcache_note_unreserved','dcache_note_size') if f'static void {name}(' in w)
for name in ('pub_wait_end_ms','write_accept_begin','write_accept_end'):
    c+='\n'+fn(w,name)
# K273: the production per-file append note.
owed=w[w.index('struct size_owed {'):w.index('/* This client\'s last release of ino')]
c+='\n'+owed
a=w.index('#define UNIT_BUCKETS');b=w.index('/* A sync REPORT that held',a)
c+='\n'+unit_block.gate(w)+w[a:b]
c += r"""
static int unit_chunk_state(efs_ino_t ino,uint32_t ci,uint64_t *object){
 struct dcache_ent *e=dcache_find_meta(dcache_slot(ino,ci),ino,ci);
 *object=e?e->object_gen:0;
 return !e || (!e->dirty&&!e->snapshots&&!e->stalled);
}
static int export_chunk_copy(efs_ino_t ino,uint32_t ci,struct efs_chunk_entry *out){(void)ino;(void)ci;(void)out;return -1;}
int efs_client_any_lost(void){return 0;}uint64_t efs_client_lost_byte(efs_ino_t i){(void)i;return UINT64_MAX;}
static uint64_t export_chunk_gen_of(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;return 0;}
"""
c += '\n'+fn(w,'efs_dcache_drop_if_clean')+'\n'+fn(w,'dcache_unpublished')+'\n'+fn(w,'dcache_image_current')+'\n'+fn(w,'efs_dcache_overlay')
a=w.index('/* Append admission has no fallible');b=w.index('/* The host committed OUR object',a)
c+=r"""
static int checked_take(struct dcache_ent *e,efs_ino_t ino,uint32_t ci,uint8_t *chunk,uint32_t cs){
 if(want_src){
  uint64_t base=(uint64_t)ci*cs;
  for(uint32_t j=0;j<cs;j++)assert(chunk[j]==(base+j>=want_at&&base+j<want_at+want_len?want_src[base+j-want_at]:0));
  checked_takes++;
 }
 return dcache_take(e,ino,ci,chunk,cs);
}
"""
c+='\n#undef memset\n#define memset counted_memset\n#define dcache_take checked_take\n'+w[a:b]+'\n#undef memset\n#undef dcache_take\n'
c += r'''
#define efs_export_set_size_norollup efs_export_set_size
void efs_client_mark_ino_dirty(efs_ino_t ino){assert(ino==1);}
int efs_client_mtime_is_pinned(efs_ino_t ino){(void)ino;return 1;}
static void now_ns(uint64_t *s,uint32_t *n){*s=0;*n=0;}
#define efs_export_set_mtime_ns_norollup(...) ((void)0)
'''+note_size
c+=r'''
static unsigned fail_copy, reserve_calls, old_store_calls, old_unit_calls, pins;
static uint64_t owner_end=100;
static struct efs_qlock stripe;
static struct efs_qlock *append_mu(efs_ino_t ino){assert(ino==1);return &stripe;}
/* clientflush piece 3: the per-inode lock's entry points as this harness's stripe calls */
#define append_take(i,op,t,w) efs_qlock_lock(append_mu(i),i,op) /* only the sliced append_lock calls it */
#define append_lock_flush(i) efs_qlock_lock(append_mu(i),i,"flush")
#define append_lock_try(i,op,w) ((void)(w),efs_qlock_trylock(append_mu(i),i,op))
#define append_unlock(i) efs_buf_pressure_unlock(append_mu(i))
static int append_lock(efs_ino_t ino,const char *op){return efs_qlock_lock(append_mu(ino),ino,op);}
static int burst_rc, flush_rc;
static int append_publish_burst(efs_ino_t ino){assert(ino==1);return burst_rc;}
static int fuse_stat_errno(int rc){return rc==EFS_ERR_NOMEM?-ENOMEM:-EIO;}
void efs_client_stage_unpin(efs_ino_t ino){assert(ino==1&&pins);--pins;}
static int append_reserve_offset(efs_ino_t ino,uint64_t len,off_t *off,struct efs_append_stage *p){
 assert(ino==1);int rc=efs_client_append_stage_enter(p);
 if(rc!=EFS_OK){efs_qlock_unlock(&stripe);return -EAGAIN;}
 reserve_calls++;*off=owner_end;owner_end+=len;pins++;
 /* Fault every later allocation: commit must perform none. */
 efs_buf_fault_alloc_after(0);
 return 0;
}
struct fuse_file_info {int flags;};
struct fuse_bufvec {size_t size;struct {void *mem;} buf[1];};
#define FUSE_BUFVEC_INIT(n) {.size=(n)}
#define FUSE_BUF_NO_SPLICE 0
static size_t fuse_buf_size(struct fuse_bufvec *b){return b->size;}
static ssize_t fuse_buf_copy(struct fuse_bufvec *d,struct fuse_bufvec *s,int flags){
 (void)flags;if(fail_copy==1)return -EIO;
 size_t n=fail_copy==2?s->size/2:s->size;memcpy(d->buf[0].mem,s->buf[0].mem,n);return (ssize_t)n;
}
static char *bounce_alloc(size_t n,size_t *cap){*cap=n;return malloc(n);}
static void bounce_release(char *p,size_t cap){(void)cap;free(p);}
static efs_ino_t efs_file_ino(struct fuse_file_info *fi,int ignored){(void)fi;(void)ignored;return 1;}
static int virt_kind(efs_ino_t ino){(void)ino;return 0;}
static int fuse_odirect_unaligned(struct fuse_file_info *fi,off_t off,size_t n){(void)fi;(void)off;(void)n;return 0;}
static int fuse_unit_begin(efs_ino_t ino,uint64_t off,size_t n,struct efs_unit_writer *u){(void)ino;(void)off;(void)n;(void)u;old_unit_calls++;return -ENOMEM;}
static int efs_fuse_write_store(const char *path,const char *buf,size_t n,off_t off,efs_ino_t ino){(void)path;(void)buf;(void)n;(void)off;(void)ino;old_store_calls++;return -EIO;}
static int efs_fuse_write_buf_store(struct fuse_bufvec *buf,size_t n,off_t off,efs_ino_t ino){(void)buf;(void)n;(void)off;(void)ino;old_store_calls++;return -EIO;}
'''
for name in ('fuse_append_prepared','efs_fuse_write_admitted_run_inner','efs_fuse_write_buf_admitted_run_inner'):
    c+='\n'+fn(f,name)
# The production unit begin, under another name than the stub the entries use.
c+=r'''
#define FUSE_UNIT_GATED INT_MIN
static int efs_append_flush_report(const char *c,efs_ino_t ino){(void)c;assert(ino==1);return flush_rc;}
'''+fn(f,'fuse_unit_begin').replace('fuse_unit_begin(','real_unit_begin(')
c+=r'''
static void clean(void){
 efs_buf_fault_alloc_after(-1);
 for(unsigned s=0;s<DCACHE_SLOTS;s++){
  struct dcache_ent *e=g_dcache.e[s].next;
  while(e){struct dcache_ent *next=e->next;if(e->data)efs_buf_free(e->data,e->len);efs_buf_record_free(e->own,DCACHE_OWN_BYTES);efs_buf_metadata_free(e,sizeof(*e));e=next;}
  if(g_dcache.e[s].data)efs_buf_free(g_dcache.e[s].data,g_dcache.e[s].len);
  efs_buf_record_free(g_dcache.e[s].own,DCACHE_OWN_BYTES);
  memset(&g_dcache.e[s],0,sizeof(g_dcache.e[s]));
 }
 for(unsigned i=0;i<UNIT_BUCKETS;i++){
  struct unit_ino *u=g_units[i];while(u){struct unit_ino *next=u->next;free(u->span);free(u);u=next;}g_units[i]=NULL;
 }
 dirty_bytes=0;reflected=100;owner_end=100;reserve_calls=0;fail_copy=0;
 assert(!g_live&&!g_metadata&&!pins);
 for(int i=0;i<PUB_SLOTS;i++)assert(!pub_slots[i].used);
}
/* K171: the stage takes the file's slot in turn: behind a REPORT queued before
 * it, and a write that comes later does not pass it. */
static int order[3],norder,s_done;
static int queued(void){
 int n=0;pthread_mutex_lock(&g_client.dirty_mu);
 for(struct pub_queued *q=pub_queue;q;q=q->next)n++;
 pthread_mutex_unlock(&g_client.dirty_mu);return n;
}
static void took(int who){order[__atomic_fetch_add(&norder,1,__ATOMIC_ACQ_REL)]=who;}
static void *a_report(void *arg){
 (void)arg;pthread_mutex_lock(&g_client.dirty_mu);int s=pub_get_locked(1,1,0);pthread_mutex_unlock(&g_client.dirty_mu);
 assert(s>=0);took(1);pub_release(s);return NULL;
}
static void *a_stage(void *arg){
 struct efs_append_stage *p=arg;int rc=efs_client_append_stage_enter(p);
 if(rc==EFS_OK){took(2);efs_client_append_stage_leave(p);}
 __atomic_store_n(&s_done,1,__ATOMIC_RELEASE);assert(rc==EFS_OK);return NULL;
}
static void *a_write(void *arg){
 (void)arg;int s=write_accept_begin(1);assert(s>=0);took(3);write_accept_end(s);return NULL;
}
static void stage_queues_in_order(void){
 struct efs_append_stage *p=NULL;pthread_t th[3];
 norder=s_done=0;assert(!efs_client_append_stage_alloc(1,8,&p));
 int holder=write_accept_begin(1);assert(holder>=0);
 assert(!pthread_create(&th[0],NULL,a_report,NULL));while(queued()<1)sched_yield();
 assert(!pthread_create(&th[1],NULL,a_stage,p));
 while(queued()<2&&!__atomic_load_n(&s_done,__ATOMIC_ACQUIRE))sched_yield();
 assert(!__atomic_load_n(&s_done,__ATOMIC_ACQUIRE));
 assert(!pthread_create(&th[2],NULL,a_write,NULL));while(queued()<3)sched_yield();
 assert(!__atomic_load_n(&norder,__ATOMIC_ACQUIRE));
 write_accept_end(holder);
 for(int i=0;i<3;i++)assert(!pthread_join(th[i],NULL));
 assert(norder==3&&order[0]==1&&order[1]==2&&order[2]==3&&!pub_queue);
 /* Nor does it join a slot a writer holds, and a write behind it does not. */
 norder=s_done=0;holder=write_accept_begin(1);assert(holder>=0);
 assert(!pthread_create(&th[1],NULL,a_stage,p));while(!queued()&&!__atomic_load_n(&s_done,__ATOMIC_ACQUIRE))sched_yield();
 assert(!__atomic_load_n(&s_done,__ATOMIC_ACQUIRE));
 assert(!pthread_create(&th[2],NULL,a_write,NULL));while(queued()<2&&!__atomic_load_n(&norder,__ATOMIC_ACQUIRE))sched_yield();
 assert(!__atomic_load_n(&norder,__ATOMIC_ACQUIRE));
 write_accept_end(holder);
 for(int i=1;i<3;i++)assert(!pthread_join(th[i],NULL));
 assert(norder==2&&order[0]==2&&order[1]==3&&!pub_queue);
 efs_client_append_stage_free(p);
}
/* K603: one append at `at` of `len` bytes into stale pool bodies: every byte of every body it wrote is the
 * append's own or zero. Returns the body bytes cleared. */
static uint8_t big[1<<20];
static void check_bodies(uint64_t at,size_t len,const uint8_t *src){
 for(uint32_t ci=at/EFS_CHUNK_SIZE;ci<=(at+len-1)/EFS_CHUNK_SIZE;ci++){
  struct dcache_ent *e=entry(ci);assert(e&&e->data&&!e->have_base);
  assert(!VALGRIND_CHECK_MEM_IS_DEFINED(e->data,EFS_CHUNK_SIZE));
  uint64_t base=(uint64_t)ci*EFS_CHUNK_SIZE;
  static uint8_t seen[EFS_CHUNK_SIZE];memset(seen,'P',sizeof(seen));efs_dcache_overlay(1,ci,seen,sizeof(seen));
  for(uint32_t j=0;j<EFS_CHUNK_SIZE;j++){
   int mine=base+j>=at&&base+j<at+len;
   assert(e->data[j]==(mine?src[base+j-at]:0));
   assert(seen[j]==(mine?src[base+j-at]:'P'));
  }
 }
}
static uint64_t append_at(uint64_t at,size_t len,int failed_first){
 struct efs_append_stage *p=NULL;
 clean();owner_end=at;memset(bodies,0,sizeof(bodies));
 if(failed_first){
  assert(!efs_client_append_stage_alloc(1,len,&p));assert(!efs_client_append_stage_enter(p));
  efs_client_append_stage_free(p);
  for(uint32_t ci=0;ci<=(at+len-1)/EFS_CHUNK_SIZE;ci++){struct dcache_ent *e=entry(ci);assert(!e||!e->data);}
 }
 cleared=0;want_at=at;want_len=len;want_src=big;
 assert(!efs_client_append_stage_alloc(1,len,&p));assert(!efs_client_append_stage_enter(p));
 if(failed_first==2){efs_client_append_stage_leave(p);assert(!cleared);assert(!efs_client_append_stage_enter(p));}
 efs_client_append_stage_commit(p,at,big);efs_client_append_stage_free(p);
 uint64_t did=cleared;want_src=NULL;
 check_bodies(at,len,big);
 return did;
}
static void appends_clear_only_the_rest(void){
 const uint64_t cs=EFS_CHUNK_SIZE;
 for(size_t i=0;i<sizeof(big);i++)big[i]=(uint8_t)(i%251+1);
 uint64_t start=append_at(0,4096,0),middle=append_at(100,4096,0),end=append_at(cs-4096,4096,0),
  across=append_at(cs-4,4096,0),grown=append_at(5*cs+7,4096,0),again=append_at(100,4096,1),retried=append_at(cs-4,4096,2),
  mib=append_at(0,sizeof(big),0),mib_off=append_at(100,sizeof(big),0);
 /* The chunk has a body already (append_at left it): the staged one is not used. */
 append_at(100,4096,0);
 struct efs_append_stage *p=NULL;cleared=0;
 assert(!efs_client_append_stage_alloc(1,8,&p));
 struct unit_ino *u=p->unit;u->n=0;
 static uint8_t before[EFS_CHUNK_SIZE];memcpy(before,entry(0)->data,cs);
 assert(!efs_client_append_stage_enter(p));efs_client_append_stage_commit(p,4196,big);efs_client_append_stage_free(p);
 uint64_t held=cleared;
 /* The held body: the append's bytes and nothing else changed. */
 assert(!memcmp(entry(0)->data+4196,big,8));
 memcpy(before+4196,big,8);assert(!memcmp(entry(0)->data,before,cs));
 printf("cleared per append: 4KiB start=%llu middle=%llu end=%llu across=%llu grown=%llu after-failed=%llu "
  "held-body=%llu; 1MiB aligned=%llu unaligned=%llu\n",(unsigned long long)start,(unsigned long long)middle,
  (unsigned long long)end,(unsigned long long)across,(unsigned long long)grown,(unsigned long long)again,
  (unsigned long long)held,(unsigned long long)mib,(unsigned long long)mib_off);
 fflush(stdout);
 assert(start==cs-4096&&middle==cs-4096&&end==cs-4096&&across==2*cs-4096&&grown==cs-4096&&again==cs-4096);
 assert(!held&&!mib&&mib_off==cs&&retried==2*cs-4096&&checked_takes>=9);
 clean();
}
int main(void){
 pthread_mutex_init(&g_client.dirty_mu,NULL);
 pthread_mutex_init(&g_client.idx_mu,NULL);
 assert(!efs_qlock_init(&stripe));
 for(unsigned i=0;i<DCACHE_SHARDS;i++)pthread_mutex_init(&g_dcache.shard[i],NULL);
 setenv("EFS_CLIENT_BUFFER_MB","128",1);setenv("EFS_CLIENT_METADATA_MB","8",1);
 struct fuse_file_info fi={O_APPEND};char data[8]="abcdefgh";
 struct fuse_bufvec input=FUSE_BUFVEC_INIT(8);input.buf[0].mem=data;
 /* Every allocation refusal occurs before the reserve, for both wrappers. */
 for(unsigned api=0;api<2;api++)for(int failure=0;failure<9;failure++){
  clean();efs_buf_fault_alloc_after(failure);
  int rc=api?efs_fuse_write_buf_admitted_run_inner(NULL,&input,0,&fi):efs_fuse_write_admitted_run_inner(NULL,data,8,0,&fi);
  assert(rc==-ENOMEM&&!reserve_calls&&owner_end==100&&!g_live&&!g_metadata);
  assert(!unit_find(1,0));
 }
 clean();fail_copy=1;
 assert(efs_fuse_write_buf_admitted_run_inner(NULL,&input,0,&fi)==-EIO&&!reserve_calls&&owner_end==100);
 clean();fail_copy=2;
 assert(efs_fuse_write_buf_admitted_run_inner(NULL,&input,0,&fi)==4&&owner_end==104&&reflected==104);
 struct dcache_ent *e=entry(0);assert(e&&!e->have_base&&dcache_range_covered(e,100,4)&&!dcache_range_covered(e,0,100));
 check_bodies(100,4,(const uint8_t*)data);
 assert(!memcmp(e->data+100,data,4));
 uint8_t decoded[128];memset(decoded,'P',sizeof(decoded));
 efs_dcache_overlay(1,0,decoded,sizeof(decoded));
 for(unsigned i=0;i<100;i++)assert(decoded[i]=='P');
 assert(!memcmp(decoded+100,data,4));for(unsigned i=104;i<128;i++)assert(decoded[i]=='P');efs_buf_fault_alloc_after(-1);fail_copy=0;input.size=2;
 assert(efs_fuse_write_buf_admitted_run_inner(NULL,&input,0,&fi)==2&&owner_end==106&&reflected==106);
 assert(dcache_range_covered(e,100,6)&&!memcmp(e->data+104,data,2));
 clean();reflected=999; /* Peer truncate: replace the stale high-water. */
 assert(efs_fuse_write_admitted_run_inner(NULL,data,8,0,&fi)==8&&owner_end==108&&reflected==108);
 assert(!old_store_calls&&!old_unit_calls&&!unit_find(1,0));clean();
 /* Alignment is unknown until grant; a crossing write gets a whole unit. */
 owner_end=EFS_CHUNK_SIZE-4;reflected=owner_end;
 assert(efs_fuse_write_admitted_run_inner(NULL,data,8,0,&fi)==8);
 struct unit_ino *u=unit_find(1,0);assert(u&&u->n==1&&!u->span[0].writers&&u->span[0].lo==0&&u->span[0].hi==1);
 assert(!memcmp(entry(0)->data+EFS_CHUNK_SIZE-4,data,4)&&!memcmp(entry(1)->data,data+4,4));
 efs_buf_fault_alloc_after(-1);struct efs_append_stage *p=NULL;
 assert(!efs_client_append_stage_alloc(1,8,&p));
 assert(efs_client_append_stage_enter(p)==EFS_ERR_AGAIN&&p->slot<0);
 efs_client_append_stage_free(p);clean();
 /* An idle unit without data must not force endless empty REPORTs. */
 struct efs_unit_writer unit={0};
 assert(!efs_client_unit_begin(1,0,2*EFS_CHUNK_SIZE,&unit));
 efs_client_unit_end(1,0,2*EFS_CHUNK_SIZE,&unit);
 assert(!efs_client_append_stage_alloc(1,8,&p));
 assert(!efs_client_append_stage_enter(p)&&!p->unit->n);
 efs_client_append_stage_free(p);clean();
 /* Two prepared requests retain the shared empty unit until both leave. */
 struct efs_append_stage *other=NULL;
 assert(!efs_client_append_stage_alloc(1,8,&p));
 assert(!efs_client_append_stage_alloc(1,8,&other));
 assert(p->unit==other->unit);
 efs_client_append_stage_free(p);assert(unit_find(1,0)==other->unit);
 assert(!efs_client_append_stage_enter(other));
 efs_client_append_stage_free(other);assert(!unit_find(1,0));clean();
 /* A partial body takes any further bytes (K474: its record has no number of pieces): the append is not sent back. */
 efs_buf_fault_alloc_after(-1);owner_end=100;assert(efs_fuse_write_admitted_run_inner(NULL,data,8,0,&fi)==8);
 efs_buf_fault_alloc_after(-1);e=entry(0);assert(e&&!e->have_base&&e->own);
 assert(!efs_client_append_stage_alloc(1,8,&p));
 p->unit->n=0; /* its unit is published; the body is still partial */
 assert(!efs_client_append_stage_enter(p));
 efs_client_append_stage_free(p);clean();
 stage_queues_in_order();clean();
 appends_clear_only_the_rest();
 /* K272: bytes a pwrite() added past the end are unknown to the member until a REPORT applies them, so no
  * reservation is sent before: it would be granted at the old end. Appends alone never ask for that. */
 efs_buf_fault_alloc_after(-1);assert(efs_fuse_write_admitted_run_inner(NULL,data,8,0,&fi)==8&&reflected==108);
 efs_buf_fault_alloc_after(-1);e=entry(0);assert(e&&!efs_client_append_stage_alloc(1,8,&p));
 assert(!efs_client_append_stage_enter(p));efs_client_append_stage_leave(p);
 p->unit->n=0; /* the append's own unit, if any, is not what is tested */
 dcache_add_range(e,104,4);dcache_note_size(1,108); /* a pwrite() inside the file */
 assert(!efs_client_append_stage_enter(p));efs_client_append_stage_leave(p);
 dcache_add_range(e,108,8);dcache_note_size(1,116); /* one that extends it */
 assert(efs_client_append_stage_enter(p)==EFS_ERR_AGAIN&&p->slot<0&&!pub_queue);
 e->dirty=0;e->object_gen=9;e->object_seq=1; /* uploaded, no REPORT applied: the real index sweep keeps its slot */
 assert(efs_dcache_pressure_ino(0)==1&&efs_client_append_stage_enter(p)==EFS_ERR_AGAIN&&p->slot<0);
 e->wend=0; /* what an applied REPORT leaves */
 assert(!efs_client_append_stage_enter(p));
 efs_client_append_stage_free(p);clean();
 /* K273: a write() past an append this mount has not published publishes it first: the member refuses any size past
  * its open reservation, the append's own record too. flush_rc=IO shows that the publication was asked for. */
 efs_client_append_reserved(1,1);efs_buf_fault_alloc_after(-1);
 assert(efs_fuse_write_admitted_run_inner(NULL,data,8,0,&fi)==8&&reflected==108);
 flush_rc=EFS_ERR_IO;
 assert(real_unit_begin(1,100,8,&unit)==0); /* up to the append's end: no publication */
 assert(real_unit_begin(1,104,8,&unit)==-EIO);
 e=entry(0);assert(e);e->dirty=0;e->object_gen=9; /* uploaded, no REPORT applied */
 assert(real_unit_begin(1,104,8,&unit)==-EIO);
 e->object_gen=0; /* this stub's applied REPORT */
 assert(real_unit_begin(1,104,8,&unit)==0);
 e->dirty=1;assert(real_unit_begin(1,112,8,&unit)==0); /* seen published once: dirtied again does not count */
 e->dirty=0;clean();
 /* An append over two chunks: the second one, its end, decides. */
 efs_buf_fault_alloc_after(-1);owner_end=reflected=EFS_CHUNK_SIZE-4;
 assert(efs_fuse_write_admitted_run_inner(NULL,data,8,0,&fi)==8&&reflected==EFS_CHUNK_SIZE+4);
 e=entry(0);struct dcache_ent *last=entry(1);assert(e&&last);
 e->dirty=0;assert(real_unit_begin(1,EFS_CHUNK_SIZE+4,8,&unit)==-EIO);
 e->dirty=1;last->dirty=0;assert(real_unit_begin(1,EFS_CHUNK_SIZE+4,8,&unit)==0);
 e->dirty=0;flush_rc=EFS_OK;clean();
 /* An active publisher keeps the stage queued to the deadline, before any RPC. */
 int slot=pub_take_locked(1,NULL,0);assert(slot>=0);
 assert(!efs_client_append_stage_alloc(1,8,&p));
 deadline=stats_now_ms()+20;
 assert(efs_client_append_stage_enter(p)==EFS_ERR_BUSY&&p->slot<0&&!pub_queue&&stats_now_ms()>=deadline);
 deadline=0;
 pub_release(slot);assert(!efs_client_append_stage_enter(p));
 assert(efs_client_unit_begin(1,EFS_CHUNK_SIZE-1,2,&unit)==EFS_ERR_AGAIN);
 /* K171: BUSY from the publication a write waits for consumed nothing. */
 flush_rc=EFS_ERR_BUSY;assert(real_unit_begin(1,EFS_CHUNK_SIZE-1,2,&unit)==-EAGAIN);
 flush_rc=EFS_ERR_IO;assert(real_unit_begin(1,EFS_CHUNK_SIZE-1,2,&unit)==-EIO);
 burst_rc=EFS_ERR_BUSY;assert(efs_fuse_write_admitted_run_inner(NULL,data,8,0,&fi)==-EAGAIN&&!reserve_calls);
 burst_rc=EFS_OK;
 deadline=stats_now_ms()+1;
 assert(write_accept_begin(1)==-EAGAIN);
 assert(efs_dcache_bind_writer(1,1,0,NULL)==EFS_ERR_BUSY);
 assert(efs_dcache_write_lane(1,1,0,NULL,0,NULL,1)==EFS_ERR_BUSY);
 assert(efs_dcache_admit_lane_write(1,1,0,NULL,0,NULL,1)==EFS_ERR_BUSY);
 deadline=0;
 efs_client_append_stage_free(p);clean();
 /* K171: in the entry's wait scope the exclusive slot is followed, and every
  * way out of a stage lets go (a scope left while watched aborts). */
 struct efs_wait_scope scope;
 efs_wait_scope_enter(&scope,0);
 assert(efs_fuse_write_admitted_run_inner(NULL,data,8,0,&fi)==8);clean();
 assert(!efs_client_append_stage_alloc(1,8,&p));
 assert(!efs_client_append_stage_enter(p)&&pub_held[p->slot].rec==scope.rec);
 assert(write_accept_begin(2)>=0);write_accept_end(1); /* another inode */
 efs_client_append_stage_leave(p);
 assert(!efs_client_append_stage_enter(p));
 efs_client_append_stage_free(p);clean();
 efs_wait_scope_leave(&scope);
 puts("prepared append: allocation/copy refusal before reserve; exact short-copy prefix; no post-grant store/admission; alignment, sparse ranges, units, publication exclusion and no watch left in a wait scope PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-prepared-') as tmp:
    p=Path(tmp)/'test.c';p.write_text(c)
    cmd=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-D_GNU_SOURCE','-O1','-g','-pthread',f'-I{root}/include',f'-I{root}/src/common',f'-I{root}/src/client',str(p),str(root/'src/common/common.c'),str(root/'src/kv/kv_key.c'),str(root/'src/sim/opid.c'),'-o',str(p.with_suffix(''))]
    if '--sanitize' in sys.argv:cmd[1:1]=['-fsanitize=address,undefined']
    subprocess.run(cmd,check=True,timeout=60)
    subprocess.run([str(p.with_suffix(''))],check=True,timeout=15)
    if '--mutations' in sys.argv:
        def no_core():
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        for label, old, new in (
            ('exclusive admission', 'pub_slots[i].acceptors && !pub_slots[i].exclusive', 'pub_slots[i].acceptors'),
            ('slot watch released', 'efs_watch_drop(&pub_held[slot]);', ';'),
            ('unit freeze', 'if (unit && u->append_prepared) {', 'if (0) {'),
            ('sparse range ownership', 'struct dcache_init in = {0, 0, 0, off, n, 0, &p->own[i]};', 'struct dcache_init in = {1, 0, 1, off, n, 0, &p->own[i]};'),
            ('authoritative EOF', 'efs_export_set_size(&g_client.export, p->ino, offset + p->size);', 'efs_export_set_size(&g_client.export, p->ino, cur.size);'),
        ):
            assert c.count(old) == 1, (label, c.count(old))
            p.write_text(c.replace(old, new))
            subprocess.run(cmd, check=True, timeout=60)
            result = subprocess.run([str(p.with_suffix(''))], capture_output=True, timeout=15, preexec_fn=no_core)
            assert result.returncode == -signal.SIGABRT, (label, result.returncode, result.stderr)
            print('negative control detected:', label)

