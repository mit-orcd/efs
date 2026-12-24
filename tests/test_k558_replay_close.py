#!/usr/bin/env python3
"""K558 (10a): fsync() fails because the replay's delegation view answers BUSY; what does close() then publish?

Eight chunks of one file. 0..6 were PUT under the file's current content epoch; 7 under no captured view, on a row
that epoch's O_TRUNC masked, so the member refuses the REPORT STALE (raft_host.c, "masked-base").

Real code from src/client/write.c: the putid table, report_replay_snapshot(), stale_repull_replay(),
dcache_replay_stale_ex_budgeted(), report_fill_owned() and the OK tail's loop, on the stubs of
tests/test_k38_stale_span_replay.py (made eight slots wide here). Modelled, in report() below: the run's loop around
them (send, STALE, replay, `break` on its error at write.c "replay_rc != EFS_OK", rebuild, resend) and the member.

Modelled as well: the eight finished PUTs (state set by hand), and dcache_put_now (the k38 stub; like the product it
takes the record's epoch from the fetched view). v1.0.0-alpha is no control: it sends a whole write()'s record
unconditional (before K500), which the masked-base rule does not refuse, so this state does not arise there.

Arms: applied     fsync() returns BUSY, close() replays chunk 7 and publishes all eight; the next build meets the mark
                  the replay's PUT left and drops it (the "rejected unowned" line)
      no-body     chunk 7's body is gone at close(): its record is still built; one round, the result is not 0
      put-fails   the replay's PUT fails: one round, the result is not 0 and the mark is kept
      forced      chunk 7's identity is removed by hand after the replay: close() returns 0 with 7 records and the row
                  stays masked, which a fetch fills with zeros (read.c, fetch_mapping). The product's own removal at
                  this point, replay_unheard() with a stored verdict, is for an object already published.
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
base = (root / 'tests/test_k38_stale_span_replay.py').read_text()
ns = {'__file__': str(root / 'tests/test_k38_stale_span_replay.py')}
exec(compile(base[:base.index("if 'uint8_t stale_retry;' not in src:")], 'k38', 'exec'), ns)
src, fn = ns['src'], ns['fn']
code = ns['code'][:ns['code'].index('static void reset(void)')]


def swap(old, new, count=1):
    global code
    assert code.count(old) == count, (old, code.count(old))
    code = code.replace(old, new)


# eight dcache slots and rows; chunk 7 is the masked one
swap('#define CI 2033', '#define CI 7\n#define EPOCH 14')
swap('static struct dcache_ent slot;', 'static struct dcache_ent slots[8];static unsigned marked[8],missed;static uint64_t epoch_of[8];')
swap('static struct efs_chunk_entry row;', 'static struct efs_chunk_entry rows[8];')
swap('{(void)s;return slot.ino==ino&&slot.ci==ci?&slot:NULL;}', '{(void)s;return ci<8&&slots[ci].ino==ino?&slots[ci]:NULL;}')
swap('{return slot.ino==ino&&slot.ci==ci?slot.base_gen:fb;}', '{return ci<8&&slots[ci].ino==ino?slots[ci].base_gen:fb;}')
swap(' if(slot.ino==ino&&!slot.dirty&&!slot.pin_held)memset(&slot,0,sizeof(slot));}', ' }')
swap('assert(ino==INO&&ci==CI&&skip_dirty==1)', '(void)ci;assert(ino==INO&&skip_dirty==1)')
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

ok = src.index('    if (rc == EFS_OK) {\n        /* Every rec committed')
a = src.index('        for (uint32_t k = 0; k < cn; k++) {', ok)
ok_loop = src[a:src.index('report_units_published', a)]

swap('#include "efs/put_ticket.h"', '#include "efs/put_ticket.h"\n#include "efs/delegation.h"')
code += fn('dcache_keep_on_drop', True) + fn('dcache_pending_of') + r'''
static int view_rc;
#define efs_client_publication_id(n,id) (memset(id,0,sizeof(*(id))),EFS_OK)
#define efs_client_delegation_view(i,g,id,v) ((void)(id),memset(v,0,sizeof(*(v))),view_rc)
#define report_replay_stale(i) ((void)(i))
#define report_owed_keep(i) ((void)(i))
''' + fn('report_snap_live') + fn('report_replay_snapshot') + r'''
static efs_ino_t inos[8];static uint32_t idxs[8];
static int forced,sent_n;
/* The member: all or nothing. A full image on a masked row's generation with no captured view is refused. */
static int member(const struct efs_chunk_rec *r,uint32_t n)
{
 for(uint32_t k=0;k<n;k++)if(r[k].chunk_index==CI&&epoch_of[CI]<EPOCH&&r[k].base_gen==rows[CI].generation&&
   !(r[k].publish_flags&EFS_CHUNK_REC_F_CAPTURED_EPOCH))return EFS_ERR_STALE;
 for(uint32_t k=0;k<n;k++){rows[r[k].chunk_index].generation=r[k].chunk_generation;epoch_of[r[k].chunk_index]=EPOCH;}
 return EFS_OK;
}
static uint32_t build(struct dirty_snap *ds,struct efs_chunk_rec *r,uint64_t *s)
{
 uint32_t n=0;
 for(uint32_t i=0;i<ds->chunk_count;i++){
  if(!ds->chunk_inos[i])continue;
  memset(&r[n],0,sizeof(r[n]));r[n].ino=INO;r[n].chunk_index=idxs[i];s[n]=0;
  r[n].base_gen=dcache_base_gen_of(INO,idxs[i],0);
  if(!report_fill_owned(INO,idxs[i],&r[n],&s[n],nodes)){ds->chunk_inos[i]=0;continue;}
  n++;
 }
 return n;
}
/* One REPORT run over the marked chunks. */
static int report(void)
{
 struct dirty_snap ds={0,inos,idxs};struct efs_chunk_rec crecs[8];uint64_t cseq[8];
 for(uint32_t ci=0;ci<8;ci++)if(marked[ci]){marked[ci]=0;inos[ds.chunk_count]=INO;idxs[ds.chunk_count++]=ci;}
 uint32_t cn=build(&ds,crecs,cseq);sent_n=cn;
 if(!cn)return EFS_OK;
 int rc=member(crecs,cn);
 if(rc==EFS_ERR_STALE){
  rc=report_replay_snapshot(&ds,INO,crecs,cseq,cn,NULL,0);
  if(rc==EFS_OK){
   if(forced){putid_drop_snapshot(INO,CI,slots[CI].object_gen,slots[CI].object_seq);
    slots[CI].committed_object=slots[CI].object_gen;slots[CI].committed_seq=slots[CI].object_seq;}
   cn=build(&ds,crecs,cseq);sent_n=cn;rc=member(crecs,cn);
  }
 }
 if(rc!=EFS_OK){ /* the run puts its whole set back */
  for(uint32_t i=0;i<ds.chunk_count;i++)marked[idxs[i]]=1;
  return rc;
 }
''' + ok_loop + r'''
 return EFS_OK;
}
/* The writer's one pwrite() of the file, its eight PUTs done. */
static void written(void)
{
 for(uint64_t i=0;g_putid&&i<=g_putid_mask;i++)g_putid[i].ino=0;
 g_putid_live=g_putid_used=0;memset(rows,0,sizeof(rows));memset(epoch_of,0,sizeof(epoch_of));memset(marked,0,sizeof(marked));
 missed=nput=forced=0;put_fail=0;real_commit=1;view_rc=EFS_OK;
 for(uint32_t ci=0;ci<8;ci++){
  struct dcache_ent *e=&slots[ci];free(e->data);memset(e,0,sizeof(*e));
  uint64_t old=ci==CI?OLD_BASE:0x500+ci;
  rows[ci].generation=old;epoch_of[ci]=EPOCH-1;memcpy(rows[ci].fragment_nodes,nodes,sizeof(nodes));
  e->ino=INO;e->ci=ci;e->len=e->wend=LEN;e->data=calloc(1,LEN);e->have_base=1;e->base_gen=old;
  uint64_t object=++next_object,seq=dcache_seq_next(e);
  struct efs_put_ticket t={.object=object,.id={.seq=object},.inode_gen=1,.fragment_len=LEN/2,.member_mask=7};
  struct efs_chunk_entry seen;memset(&seen,0,sizeof(seen));seen.read_view.count=1;seen.read_view.fence_epoch=EPOCH;
  putid_note(INO,ci,object,seq,nodes,cks,0,0,0,0,ci==CI?NULL:&seen,old,&t);
  e->object_gen=object;e->object_seq=seq;e->object_put_seq=object;e->object_file_generation=1;
  e->object_publish_flags=EFS_CHUNK_REC_F_FRESH_OBJECT;e->object_span_base_gen=old;
  marked[ci]=1;
 }
 assert(dcache_patch_full(INO,CI,slots[CI].data,LEN)==0); /* the whole write() owns every byte of chunk 7 */
 slots[CI].object_seq=slots[CI].snap_seq;slots[CI].dirty=0; /* its flush took the bytes */
 putid_find(INO,CI)->seq=slots[CI].snap_seq;
}
static int fsync_busy(void){view_rc=EFS_ERR_BUSY;int rc=report();view_rc=EFS_OK;return rc;}
int main(int argc,char **argv)
{
 assert(argc==2);
 const char *arm=argv[1];int rc;
 written();
 rc=fsync_busy();
 assert(rc==EFS_ERR_BUSY&&!nput&&sent_n==8);
 for(uint32_t ci=0;ci<8;ci++)assert(marked[ci]&&putid_find(INO,ci)->gen&&epoch_of[ci]==EPOCH-1);
 printf("%s: fsync rc=%d (BUSY), nothing published, 8 marks kept\n",arm,rc);
 if(!strcmp(arm,"applied")){
  uint64_t was=slots[CI].object_gen;
  rc=report();
  assert(rc==EFS_OK&&nput==1&&sent_n==8&&!missed);
  for(uint32_t ci=0;ci<8;ci++)assert(epoch_of[ci]==EPOCH);
  assert(rows[CI].generation!=was&&rows[CI].generation==slots[CI].object_gen);
  printf("applied: close rc=0, 8 records, chunk 7 row=%llx (the re-PUT)\n",(unsigned long long)rows[CI].generation);
  assert(marked[CI]); /* the replay's PUT marked it after the run had taken its set */
  uint64_t row=rows[CI].generation;
  rc=report();
  assert(rc==EFS_OK&&missed==1&&!sent_n&&!marked[CI]&&rows[CI].generation==row);
  puts("applied: next build: putid miss for chunk 7, nothing to send, row unchanged PASS");
 } else if(!strcmp(arm,"no-body")){
  free(slots[CI].data);slots[CI].data=NULL;
  rc=report();
  assert(rc==EFS_ERR_STALE&&!nput&&!missed&&sent_n==8&&marked[CI]&&epoch_of[CI]==EPOCH-1);
  printf("no-body: close rc=%d (STALE), chunk 7 still recorded and marked PASS\n",rc);
 } else if(!strcmp(arm,"put-fails")){
  put_fail=1;rc=report();
  assert(rc==EFS_ERR_NET&&!missed&&marked[CI]&&putid_find(INO,CI)->gen&&epoch_of[CI]==EPOCH-1);
  printf("put-fails: close rc=%d (NET), chunk 7 still marked PASS\n",rc);
 } else {
  forced=1;rc=report();
  assert(rc==EFS_OK&&missed==1&&sent_n==7&&marked[CI]); /* the PUT's mark, as in `applied` */
  rc=report();
  assert(rc==EFS_OK&&missed==2&&!sent_n&&!marked[CI]); /* and no later run has anything to send */
  assert(rows[CI].generation==OLD_BASE&&epoch_of[CI]==EPOCH-1);
  puts("forced: close rc=0 with 7 records, chunk 7's row masked, mark dropped by the next build: unpublished");
 }
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k558-') as d:
    p = Path(d) / 'test.c'
    p.write_text('#define BODY_LABEL(e,g) %s\n' % ns['LABEL'] + code)
    cmd = shlex.split(os.getenv('CC', 'cc')) + ['-std=gnu11', '-g', '-O1', '-Wall', '-Wextra', '-Werror',
        '-Wno-unused-function', '-pthread', '-I' + str(root / 'include'), '-I' + str(root / 'src/client')]
    cmd += shlex.split(os.environ.get('WB_RUNTIME_CFLAGS', ''))
    subprocess.run(cmd + [str(p), '-o', str(p.with_suffix(''))], check=True)
    sys.exit(any([subprocess.run([str(p.with_suffix('')), a]).returncode
                  for a in ('applied', 'no-body', 'put-fails', 'forced')]))
