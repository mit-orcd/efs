#!/usr/bin/env python3
"""K558 (10a): fsync() fails because the replay's delegation view answers BUSY; what does close() then publish, and
what does another mount's read() get?

Eight chunks of one file. 0..6 were PUT under the file's current content epoch; 7 under no captured view, on a row
that epoch's O_TRUNC masked, so the member refuses the REPORT STALE (raft_host.c, "masked-base").

Real code from src/client/write.c, in two translation units:
  the REPORT run's loop, from `int rc = EFS_ERR_NET;` to the end of report_dirty_ino_run() (the harness of it in
  tests/test_k122_report_loop.py);
  the putid table, report_replay_snapshot(), stale_repull_replay(), dcache_replay_stale_ex_budgeted() and
  report_fill_owned() (the stubs of tests/test_k38_stale_span_replay.py, made eight slots wide here).
Modelled: the run's preamble (marks taken, first records), the member (its masked-base rule, with the product's fence
functions), the eight finished PUTs (state set by hand), dcache_put_now (it takes the record's epoch from the fetched
view, as the product does) and the delegation view. rows[] is both the mount's table and the member's rows. Another
mount's read() is modelled with efs_fence_view_build() and efs_fence_materialize() over the row's object (the client's
own zero fill of a masked part is read.c, fetch_mapping); the file size it sees is not modelled. No thread is started.
Chunk 7 is written in two pieces, so its record is the one n1 refused (conditional base, fresh object, no epoch): a
single whole-chunk write() makes the entry unconditional and its PUT captures an epoch. v1.0.0-alpha: green on that
tag's write.c too (K38_WRITE_SOURCE).

Arms: applied     fsync() returns BUSY; close() replays chunk 7, sends all eight and returns 0; another mount reads the
                  new bytes of all eight; the next run meets the mark the replay's PUT left and sends no chunk
      no-body     chunk 7's body is gone at close(): close() does not return 0
      put-fails   the replay's PUT fails: close() does not return 0
      mutant      the rebuilt report leaves chunk 7 out: `applied` must fail
"""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
from sanitize_env import cflags, wrap  # noqa: E402


def borrow(name, upto, env=None):
    """run another unit's script as far as its generated C, and hand back its names."""
    path = root / 'tests' / name
    text = path.read_text()
    ns = {'__file__': str(path)}
    if env:
        os.environ[env] = os.environ.get('K38_WRITE_SOURCE', str(root / 'src/client/write.c'))
    exec(compile(text[:text.index(upto)], name, 'exec'), ns)
    return ns


def body(path, signature):
    text = (root / path).read_text()
    if signature not in text:
        return ''
    a = text.index(signature)
    return text[a:text.index('\n}', a) + 2] + '\n'


rpc = 'src/client/inode_rpc.c'
helper = body(rpc, 'int efs_client_delegation_view_retry(')
RETRY = r'''
#include "efs/busy_pace.h"
static uint64_t hnow=1000,hdeadline,hrequest;static int busy_left,killed;static unsigned asks;
#define efs_wait_now_ms() hnow
#define efs_wait_scope_end_ms() ((uint64_t)0)
#define efs_request_end_ms() hrequest
#define efs_client_rpc_deadline_ms() hdeadline
#define efs_client_rpc_set_deadline_ms(x) (hdeadline=(x))
#define efs_client_rpc_past_deadline() (killed||(hdeadline&&hnow>=hdeadline))
#define usleep(us) (hnow+=(us)/1000)
int efs_client_delegation_view(efs_ino_t i,uint64_t g,const struct efs_opid *id,struct efs_delegation_view *v)
{(void)i;(void)g;(void)id;asks++;memset(v,0,sizeof(*v));
 if(busy_left){if(busy_left>0)busy_left--;return EFS_ERR_BUSY;}return EFS_OK;}
''' + (body(rpc, 'static int rpc_writer_retry_pause(unsigned attempt)\n{') + helper if helper else
           '#define efs_client_delegation_view_retry efs_client_delegation_view\n')
client_h = (root / 'src/client/client_internal.h').read_text()


def struct(text, name):
    a = text.index('struct ' + name + ' {')
    return text[a:text.index('\n};', a) + 3] + '\n'


ns = borrow('test_k38_stale_span_replay.py', "if 'uint8_t stale_retry;' not in src:")
src, fn = ns['src'], ns['fn']
code = ns['code'][:ns['code'].index('static void reset(void)')]


def swap(old, new, count=1):
    global code
    assert code.count(old) == count, (old, code.count(old))
    code = code.replace(old, new)


# eight dcache slots and rows; chunk 7 is the masked one
swap('#include "efs/put_ticket.h"', '#include "efs/put_ticket.h"\n#include "efs/delegation.h"')
swap('#define CI 2033', '#define CI 7\n#define EPOCH 14')
swap('#define INO 4642', '#define INO 7')
swap('static struct dcache_ent slot;',
     'static struct dcache_ent slots[8];static unsigned marked[8],missed,sent_mask;\n'
     'static uint64_t epoch_of[8],sent_object[8];\n'
     'static struct {uint64_t object;uint8_t img[1024];} store[64];static unsigned nstore;\n'
     'static void keep(uint64_t object,const uint8_t *img){store[nstore].object=object;'
     'memcpy(store[nstore++].img,img,1024);}')
swap('static struct efs_chunk_entry row;', 'static struct efs_chunk_entry rows[8];')
swap('{(void)s;return slot.ino==ino&&slot.ci==ci?&slot:NULL;}', '{(void)s;return ci<8&&slots[ci].ino==ino?&slots[ci]:NULL;}')
swap('{return slot.ino==ino&&slot.ci==ci?slot.base_gen:fb;}', '{return ci<8&&slots[ci].ino==ino?slots[ci].base_gen:fb;}')
swap(' if(slot.ino==ino&&!slot.dirty&&!slot.pin_held)memset(&slot,0,sizeof(slot));}', ' }')
swap('assert(ino==INO&&ci==CI&&skip_dirty==1)', '(void)ci;assert(ino==INO&&skip_dirty==1)')
swap(' uint64_t object=++next_object;\n', ' uint64_t object=++next_object;keep(object,chunk);\n')
swap(' if(slot.ino==ino&&slot.ci==ci&&seq>=slot.object_seq){slot.object_gen=object;slot.object_seq=seq;\n'
     '  slot.object_span_base_gen=bg;slot.object_delta_off=doff;slot.object_delta_len=dlen;}\n',
     ' struct dcache_ent *s=&slots[ci];marked[ci]=1; /* the PUT ends with efs_client_mark_chunk_dirty() */\n'
     ' if(s->ino==ino&&seq>=s->object_seq){s->object_gen=object;s->object_seq=seq;s->object_span_base_gen=bg;\n'
     '  memcpy(s->object_nodes,nodes,sizeof(nodes));memcpy(s->object_cks,cks,sizeof(cks));s->object_put_seq=object;\n'
     '  s->object_file_generation=1;s->object_publish_flags=EFS_CHUNK_REC_F_FRESH_OBJECT;}\n')
swap('{(void)ino;(void)ci;*out=row;return 0;}', '{(void)ino;*out=rows[ci];return 0;}')
swap('if(obs){*obs=row;}', '''if(obs){*obs=rows[ci];if(ci==CI){obs->read_view.count=1;obs->read_view.fence_epoch=EPOCH;
  obs->read_view.chunk_size=LEN;obs->read_view.parts[0].len=0;memset(buf,0,len);}}''')
swap('{(void)ino;(void)gen;(void)ci;(void)out;return EFS_ERR_BUSY;}',
     '{(void)ino;(void)ci;memset(out,0,sizeof(*out));out->generation=gen;out->authority_epoch=EPOCH;return EFS_OK;}')
swap('{(void)ino;(void)ci;(void)o;(void)seq;return 0;}', '{(void)ino;(void)ci;(void)o;(void)seq;return 1;}')
swap('static void putid_miss_note(efs_ino_t ino,uint32_t ci,const efs_node_id_t *n){(void)ino;(void)ci;(void)n;}\n'
     'static void report_retry_without_identity(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;}',
     'static void putid_miss_note(efs_ino_t ino,uint32_t ci,const efs_node_id_t *n){(void)ino;(void)n;'
     'assert(ci==CI);missed++;}\n'
     'static int dcache_pending_of(efs_ino_t ino,uint32_t ci);\n'
     'static void report_retry_without_identity(efs_ino_t ino,uint32_t ci){if(dcache_pending_of(ino,ci))marked[ci]=1;}')

code += RETRY + fn('dcache_keep_on_drop', True) + fn('dcache_pending_of') + r'''
#define efs_client_publication_id(n,id) (memset(id,0,sizeof(*(id))),EFS_OK)
#define report_replay_stale(i) ((void)(i))
#define report_owed_keep(i) ((void)(i))
''' + fn('report_snap_live') + fn('report_replay_snapshot') + r'''
/* ---- what the loop's translation unit calls ---- */
int b_replay(uint64_t n,efs_ino_t *inos,uint32_t *idxs,const struct efs_chunk_rec *r,const uint64_t *s,uint32_t cn)
{struct dirty_snap ds={n,inos,idxs};return report_replay_snapshot(&ds,INO,r,s,cn,NULL,0);}
int b_fill(efs_ino_t i,uint32_t c,struct efs_chunk_rec *r,uint64_t *s,const efs_node_id_t *n)
{return report_fill_owned(i,c,r,s,n);}
uint64_t b_base(efs_ino_t i,uint32_t c){return dcache_base_gen_of(i,c,0);}
void b_note(efs_ino_t i,uint32_t c,uint64_t b,uint64_t g,uint64_t s){(void)dcache_note_committed(i,c,b,g,s);}
void b_drop(efs_ino_t i,uint32_t c,uint64_t g,uint64_t s){putid_drop_snapshot(i,c,g,s);}
int b_abandon(efs_ino_t i,uint32_t c,uint64_t g,uint64_t s){ABANDON}
void b_table(uint32_t ci,struct efs_chunk_entry *ce){*ce=rows[ci];memcpy(ce->fragment_nodes,nodes,sizeof(nodes));}
unsigned b_marked(uint32_t ci){unsigned m=marked[ci];marked[ci]=0;return m;}
void b_mark(uint32_t ci){marked[ci]=1;}
static struct efs_fence_history history(void)
{struct efs_fence_history h;memset(&h,0,sizeof(h));assert(efs_fence_history_append(&h,EPOCH,0)==EFS_OK);return h;}
/* The member (raft_host.c, "masked-base"): all or nothing. */
int b_member(const struct efs_chunk_rec *r,uint32_t n)
{
 struct efs_fence_history h=history();
 sent_mask=0;
 for(uint32_t k=0;k<n;k++){
  uint32_t ci=r[k].chunk_index;sent_mask|=1u<<ci;sent_object[ci]=r[k].chunk_generation;
  if(rows[ci].generation&&r[k].base_gen!=EFS_CHUNK_BASE_UNCOND&&!(r[k].publish_flags&EFS_CHUNK_REC_F_CAPTURED_EPOCH)&&
     efs_fence_valid_end(&h,epoch_of[ci])<((uint64_t)r[k].chunk_index+1)*EFS_MAX_CHUNK_SIZE)return EFS_ERR_STALE;
 }
 for(uint32_t k=0;k<n;k++){rows[r[k].chunk_index].generation=r[k].chunk_generation;epoch_of[r[k].chunk_index]=EPOCH;}
 return EFS_OK;
}
static int load(void *ctx,uint32_t part,uint32_t off,uint32_t len,uint8_t *dst)
{assert(!part);memcpy(dst,(const uint8_t *)ctx+off,len);return EFS_OK;}
/* Another mount's read() of one chunk: the row's object through the row's fence view. 'C', 0 (zeros) or -1. */
int b_read(uint32_t ci)
{
 struct efs_fence_history h=history();struct efs_fence_view v;
 struct efs_fence_part part={.epoch=epoch_of[ci],.off=0,.len=LEN};
 assert(efs_fence_view_build(&v,EPOCH,(uint64_t)ci*LEN,LEN,&h,&part,1)==EFS_OK);
 const uint8_t *img=NULL;for(unsigned k=0;k<nstore;k++)if(store[k].object==rows[ci].generation)img=store[k].img;
 uint8_t out[LEN];assert(img||!v.parts[0].len);
 assert(efs_fence_materialize(&v,out,LEN,load,(void *)img)==EFS_OK);
 for(uint32_t i=1;i<LEN;i++)if(out[i]!=out[0])return -1;
 return out[0];
}
unsigned b_sent(void){return sent_mask;}
uint64_t b_sent_object(uint32_t ci){return sent_object[ci];}
uint64_t b_object(uint32_t ci){return slots[ci].object_gen;}
unsigned b_puts(void){return nput;}
unsigned b_missed(void){return missed;}
void b_view(int busy){busy_left=busy;}
void b_bound(unsigned ms){hrequest=ms?hnow+ms:0;}
uint64_t b_clock(void){return hnow;}
void b_put_fails(void){put_fail=1;}
void b_lose_body(void){free(slots[CI].data);slots[CI].data=NULL;}
/* The writer's one pwrite() of the file, its eight PUTs done, on rows this file's O_TRUNC (EPOCH) masked. */
void b_written(void)
{
 static uint8_t c[LEN];memset(c,'C',LEN);
 real_commit=1;
 for(uint32_t ci=0;ci<8;ci++){
  struct dcache_ent *e=&slots[ci];
  uint64_t old=ci==CI?OLD_BASE:0x500+ci;
  rows[ci].generation=old;epoch_of[ci]=EPOCH-1;
  e->ino=INO;e->ci=ci;e->len=LEN;e->data=calloc(1,LEN);e->have_base=1;e->base_gen=old;
  /* Chunk 7 arrives in two pieces (own ranges, the base stays conditional), the product's order: write, then PUT. */
  if(ci==CI){assert(dcache_patch(INO,ci,0,c,LEN/2)==0&&dcache_patch(INO,ci,LEN/2,c,LEN/2)==0);}
  else{memcpy(e->data,c,LEN);e->wend=LEN;}
  uint64_t seq=dcache_seq_next(e);e->dirty=0; /* its flush takes the bytes */
  struct efs_chunk_entry seen;memset(&seen,0,sizeof(seen));seen.read_view.count=1;seen.read_view.fence_epoch=EPOCH;
  assert(e->base_gen==old&&dcache_put_now(INO,ci,e->data,LEN,old,seq,LEN,0,0,ci==CI?NULL:&seen)==EFS_OK);
 }
 nput=0;
 /* the logged record (n1, 10a): conditional base, flags 4 (fresh object, nothing captured), epoch 0 */
 struct efs_chunk_rec r;uint64_t s;memset(&r,0,sizeof(r));r.ino=INO;r.chunk_index=CI;r.base_gen=slots[CI].base_gen; /* as the run's preamble starts a record */
 assert(report_fill_owned(INO,CI,&r,&s,nodes)&&r.base_gen==OLD_BASE&&r.publish_flags==4&&!r.publish_epoch);
}
'''
code = code.replace('{ABANDON}', '{dcache_identity_abandon(i,c,g,s);return 1;}' if 'static void dcache_identity_abandon(' in src
                    else '{return dcache_identity_abandon(i,c,g,s);}')
replay_tu = '#define BODY_LABEL(e,g) %s\n' % ns['LABEL'] + code

ns2 = borrow('test_k122_report_loop.py', 'with tempfile.TemporaryDirectory(', env='K122_WRITE_SOURCE')
loop = ns2['loop']
code = ns2['code'][:ns2['code'].index('static void reset(int m,int cn){')]


def cut(start, end, new):
    """replace the harness text from `start` up to the next `end` by `new`."""
    global code
    assert code.count(start) == 1, start
    a = code.index(start)
    code = code[:a] + new + code[code.index(end, a):]


decl = r'''
#define INO 7
int b_replay(uint64_t,efs_ino_t *,uint32_t *,const struct efs_chunk_rec *,const uint64_t *,uint32_t);
int b_fill(efs_ino_t,uint32_t,struct efs_chunk_rec *,uint64_t *,const efs_node_id_t *);
int b_member(const struct efs_chunk_rec *,uint32_t),b_read(uint32_t),b_abandon(efs_ino_t,uint32_t,uint64_t,uint64_t);
uint64_t b_clock(void),b_base(efs_ino_t,uint32_t),b_sent_object(uint32_t),b_object(uint32_t);
void b_note(efs_ino_t,uint32_t,uint64_t,uint64_t,uint64_t),b_drop(efs_ino_t,uint32_t,uint64_t,uint64_t);
void b_table(uint32_t,struct efs_chunk_entry *),b_mark(uint32_t),b_view(int),b_bound(unsigned),b_put_fails(void),b_lose_body(void),b_written(void);
unsigned b_marked(uint32_t),b_sent(void),b_puts(void),b_missed(void);
'''
cut('static int report_send_records(', 'static uint64_t efs_client_rpc_last_sent', decl +
    'static int report_send_records(struct efs_chunk_rec *r,uint32_t n,struct efs_ino_size_rec *i,uint32_t in,int sync,'
    'struct efs_report_pubid *p){(void)i;(void)in;(void)sync;(void)p;sends++;now+=1;assert(sends<400);return b_member(r,n);}\n')
cut('static int report_replay_snapshot(', 'static void report_snapshot_lock',
    'static int report_replay_snapshot(struct dirty_snap *d,efs_ino_t ino,struct efs_chunk_rec *r,uint64_t *s,uint32_t cn,'
    'struct efs_ino_size_rec *i,uint32_t in){(void)ino;(void)i;(void)in;replays++;return b_replay(d->chunk_count,'
    'd->chunk_inos,d->chunk_idxs,r,s,cn);}\n')
cut('int efs_export_get_chunk(', '/* K224: write.c',
    'int efs_export_get_chunk(struct efs_export *e,efs_ino_t ino,uint32_t ci,struct efs_chunk_entry *ce)'
    '{(void)e;(void)ino;b_table(ci,ce);return 0;}\n')
cut('static uint64_t dcache_base_gen_of(', 'static void cbase_apply(',
    'static uint64_t dcache_base_gen_of(efs_ino_t i,uint32_t c,int x){(void)x;return b_base(i,c);}\n'
    'static int report_fill_owned(efs_ino_t i,uint32_t c,struct efs_chunk_rec *r,uint64_t *s,const efs_node_id_t *n)'
    '{return b_fill(i,c,r,s,n);}\n')
cut('static uint64_t wb_error_record_add(', 'static int report_units_shape(',
    'static uint64_t wb_error_record_add(efs_ino_t i){(void)i;stuck++;return 1;}\n'
    'static int dcache_identity_abandon(efs_ino_t i,uint32_t c,uint64_t g,uint64_t s){return b_abandon(i,c,g,s);}\n'
    'static void wb_error_record_discarded(efs_ino_t i,uint64_t a){(void)i;(void)a;}\n'
    'static void putid_drop_snapshot(efs_ino_t i,uint32_t c,uint64_t g,uint64_t s){b_drop(i,c,g,s);}\n')
cut('static int dcache_note_committed(', 'static void report_units_published(',
    'static int dcache_note_committed(efs_ino_t i,uint32_t c,uint64_t b,uint64_t g,uint64_t s){b_note(i,c,b,g,s);return 0;}\n')
cut('static void dirty_snap_remark_locked(', '/* K171: an applied publication asks',
    'static void dirty_snap_remark_locked(struct dirty_snap *d){assert(lock_depth);'
    'for(uint64_t k=0;k<d->chunk_count;k++)if(d->chunk_inos[k])b_mark(d->chunk_idxs[k]);}\n')
# the run's preamble: the marks taken and the first records built (write.c, "Build chunk")
cut('static int run(void){', '    int rc = EFS_ERR_NET;', r'''static int report(void){
 asked=asked_failed=0;sends=0;
 efs_ino_t only_ino=INO,inos[8];uint32_t idxs[8];
 int sync=1,pub=0,resolved=0,*resolved_stale=&resolved;
 uint64_t completion_deadline=now+16000;struct efs_wait *applied=NULL;
 struct dirty_snap ds={.ino_count=1,.chunk_count=0,.chunk_inos=inos,.chunk_idxs=idxs};
 struct efs_chunk_rec *crecs=calloc(8,sizeof(*crecs));uint64_t *cseq=calloc(8,sizeof(*cseq)+sizeof(struct report_streak));
 struct report_streak *judged=(struct report_streak *)(cseq+8);uint32_t nj=0;
 struct efs_ino_size_rec *irecs=calloc(2,sizeof(*irecs));uint32_t cn=0,in=1;irecs[0].ino=INO;
 uint64_t cap[2]={UINT64_MAX,UINT64_MAX},*icap=cap;(void)icap;
 for(uint32_t ci=0;ci<8;ci++)if(b_marked(ci)){inos[ds.chunk_count]=INO;idxs[ds.chunk_count++]=ci;}
 for(uint32_t i=0;i<ds.chunk_count;i++){
  crecs[cn].ino=INO;crecs[cn].chunk_index=idxs[i];cseq[cn]=0;crecs[cn].base_gen=b_base(INO,idxs[i]);
  if(!b_fill(INO,idxs[i],&crecs[cn],&cseq[cn],crecs[cn].nodes)){inos[i]=0;continue;}
  cn++;
 }
 struct unit_sent *usent=NULL;struct report_held *uheld=NULL;uint32_t nusent=0,nuheld=0;efs_ino_t gone[1]={0};uint32_t n_gone=0;(void)gone;(void)n_gone;
 struct efs_report_pubid pubid={0};uint64_t report_sent=0;int shape_rc;uint64_t slot_waited=0;(void)slot_waited;
''')
code += r'''
/* fsync() as in 10a: the replay's view answers BUSY, in the loop and again after the resolve's partial STALE. */
static int fsync_busy(int busy) /* how many views answer BUSY; -1: every one */
{mode=busy<0?6:0;b_view(busy); /* mode 6: a run that failed resolves to a partial STALE, as 10a did */int rc=report();b_view(0);mode=0;return rc;}
static void reader(const char *who,int want7)
{
 printf("%s: another mount reads",who);
 for(uint32_t ci=0;ci<8;ci++){int got=b_read(ci);printf(" %s",got=='C'?"new":got==0?"zeros":"OTHER");fflush(stdout);
  assert(got==(ci==7?want7:'C'));}
 puts("");
}
int main(int argc,char **argv)
{
 assert(argc==2);const char *arm=argv[1];int rc;
 now=1000;b_written();
 if(!strcmp(arm,"one-busy")){
  b_bound(30000);rc=fsync_busy(1);
  printf("one-busy: fsync rc=%d\n",rc);fflush(stdout);
  assert(rc==EFS_OK&&b_puts()==1&&b_sent()==0xff);
  reader("one-busy",'C');
  return 0;
 }
 if(!strcmp(arm,"always-busy")){
  b_bound(1000);uint64_t start=b_clock();rc=fsync_busy(-1);
  printf("always-busy: fsync rc=%d after %llu ms of 1000\n",rc,(unsigned long long)(b_clock()-start));fflush(stdout);
  assert(rc==EFS_ERR_BUSY&&b_clock()-start==1000&&!b_puts());
  return 0;
 }
 rc=fsync_busy(-1);
 assert(rc==EFS_ERR_BUSY&&!b_puts()&&b_sent()==0xff);
 printf("%s: fsync rc=%d (BUSY), nothing published\n",arm,rc);
 for(uint32_t ci=0;ci<8;ci++)assert(b_read(ci)==0); /* all eight still masked */
 if(!strcmp(arm,"applied")){
  rc=report();
  printf("applied: close rc=%d, chunks in its last report: mask %02x\n",rc,b_sent());fflush(stdout);
  assert(rc==EFS_OK&&b_puts()==1);
  reader("applied",'C'); /* first what the next reader gets, then what was sent */
  assert(b_sent()==0xff&&b_sent_object(7)==b_object(7)&&!b_missed());
  rc=report(); /* the mark the replay's PUT left */
  assert(rc==EFS_OK&&b_missed()==1&&!b_sent());
  reader("applied, next run",'C');
 } else {
  if(!strcmp(arm,"no-body"))b_lose_body();else b_put_fails();
  rc=report();
  printf("%s: close rc=%d after %d sends\n",arm,rc,sends);
  assert(rc!=EFS_OK&&!b_missed());
  for(uint32_t ci=0;ci<8;ci++)assert(b_read(ci)==0);
  assert(b_marked(7)); /* put back for a later run */
 }
 return 0;
}
'''
loop_tu = code

end_tu = r'''
#include "delegation_wait.h"
#include "efs/protocol.h"
#include "efs_fuse/delegation.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
''' + struct(client_h, 'efs_delegation_view') + struct((root / 'src/client/efs_fuse/delegation.c').read_text(),
    'barrier_cleanup') + RETRY + r'''
#define efs_delegation_leave(l) ((void)(l))
#define efs_buf_metadata_free(c,n) ((void)(c))
#define observable_view(v) 1
#define cancel_barrier(c,u) ((void)(u),EFS_OK)
#define cleanup_add(c) ((void)(c))
''' + body('src/client/efs_fuse/delegation.c', 'int efs_metadata_end(') + r'''
static int stat_end(int busy,unsigned bound)
{
 static struct barrier_cleanup c;struct efs_metadata_barrier b;memset(&b,0,sizeof(b));
 b.cleanup=&c;b.observing_shared=1;b.shared_revision=0;busy_left=busy;asks=0;hrequest=bound?hnow+bound:0;
 return efs_metadata_end(&b);
}
int main(void)
{
 int rc=stat_end(1,30000);printf("stat, one BUSY: rc=%d asks=%u\n",rc,asks);fflush(stdout);
 assert(rc==EFS_OK&&asks==2&&!hdeadline);
 uint64_t start=hnow;rc=stat_end(-1,1000);
 printf("stat, always BUSY: rc=%d after %llu ms of 1000\n",rc,(unsigned long long)(hnow-start));fflush(stdout);
 assert(rc==EFS_ERR_BUSY&&hnow-start==1000&&!hdeadline);
 killed=1;start=hnow;rc=stat_end(-1,30000);assert(rc==EFS_ERR_BUSY&&hnow==start&&asks==1);killed=0;
 rc=stat_end(-1,0);assert(rc==EFS_ERR_BUSY&&asks==1); /* no bound: no retry */
 return 0;
}
'''

# the mutant: the rebuilt report (the loop's STALE branch) leaves chunk 7 out
rebuild = 'if (!report_fill_owned('
assert loop_tu.count(loop) == 1 and loop.count(rebuild) == 1
mutant = loop_tu.replace(rebuild, 'if (ds.chunk_idxs[i] == 7 || !report_fill_owned(')

with tempfile.TemporaryDirectory(prefix='efs-k558-') as tmp:
    d = Path(tmp)
    cc = shlex.split(os.getenv('CC', 'cc')) + cflags() + ['-std=gnu11', '-D_GNU_SOURCE', '-g', '-O1', '-w', '-pthread',
        '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), '-DEFS_WAIT_B_MS=1000u', '-DEFS_WAIT_HOOKS']
    (d / 'replay.c').write_text(replay_tu)
    subprocess.run(cc + ['-c', str(d / 'replay.c'), '-o', str(d / 'replay.o')], check=True)

    def build(name, text):
        (d / (name + '.c')).write_text(text)
        subprocess.run(cc + [str(d / (name + '.c')), str(d / 'replay.o'), str(root / 'src/client/progress.c'),
                             '-o', str(d / name)], check=True)
        return str(d / name)

    real, bad = build('real', loop_tu), build('mutant', mutant)
    (d / 'end.c').write_text(end_tu)
    subprocess.run(cc + [str(d / 'end.c'), '-o', str(d / 'end')], check=True)
    failed = any([subprocess.run(wrap() + [real, a]).returncode for a in ('applied', 'no-body', 'put-fails', 'one-busy',
                                                             'always-busy')] + [subprocess.run(wrap() + [str(d / 'end')]).returncode])
    red = subprocess.run(wrap() + [bad, 'applied'], capture_output=True, text=True)
    print('mutant (chunk 7 left out of the rebuilt report): rc=%d' % red.returncode)
    print(red.stdout + red.stderr[-300:], end='')
    sys.exit(1 if failed or red.returncode == 0 or 'close rc=0' not in red.stdout or 'mask 7f' not in red.stdout or 'zeros' not in red.stdout else 0)
