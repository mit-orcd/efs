#!/usr/bin/env python3
"""K38/W161: a STALE span whose dcache body is gone must not be re-sent on its old base.

Executes the production putid table, STALE classifier (stale_repull_replay),
STALE replay (dcache_replay_stale_ex_budgeted) and REPORT record builder
(report_fill_owned) from src/client/write.c. Fetch, PUT, pull and the dcache
slot lookup are adapters. K38_WRITE_SOURCE selects another write.c (the
pre-fix source) for the negative control: there the first case fails with
the livelock signature, an unchanged record on the stale base.

Cases, each one REPORT round after a STALE reply (committed base 244b, the
span's PUT based on c289, the span's dcache body gone):
  superseded  a newer snapshot of the chunk committed (it carried the span's
              bytes); the span's putid was re-inserted by its late PUT
  rebuild     the span is the newest publication of its bytes: rebuild it on
              the committed image from its own landed object
  lost        the span's own object cannot be read: fail closed (writeback
              error on the inode), release the identity, REPORT goes on
  transient   the committed image fetch is BUSY: retained, retried later
  given up    (D71) the body is there and a byte of the chunk was given up: the replayed PUT carries nothing at or
              past it, the published bytes there come from the fetched image; nothing below it, nothing is stored
  whole       (K225) a whole write() no accepted REPORT covers owns every byte of the chunk, also after a patch and
              beside an older span object, on a fetched base and on an empty row; the REPORT of an older snapshot does
              not end that; once a snapshot holding it is committed, only the later patch is replayed
"""
import dcache_own
from pathlib import Path
import os, re, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K38_WRITE_SOURCE', root/'src/client/write.c')).read_text()
SENT = 'struct stale_sent {' in src  # the classifier takes the round's sent records
LABEL = '(e).body_gen=(g)' if 'uint64_t body_gen;' in src else '(void)0'  # K500's label, absent before it


def fn(name, optional=False):
    m = re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{', src, re.M)
    if not m:
        assert optional, name
        return ''
    return src[m.start():src.index('\n}', m.end())+2]


def block(start, end):
    a = src.index(start)
    return src[a:src.index(end, a)+len(end)]


# K501: `since` begins again in dcache_seq_next(); a stub without that keeps a mount's own bytes for ever.
RESET = fn('dcache_since_reset') if 'static void dcache_since_reset(' in src else ''
SEQ_NEXT = (RESET + 'static uint64_t dcache_seq_next(struct dcache_ent *e){' +
            ('dcache_since_reset(e);' if RESET else '') + 'e->snap_seq=++seqctr;return seqctr;}\n')
code = r'''
#include "client_internal.h"
void efs_client_row_committed(efs_ino_t i,uint32_t c){(void)i;(void)c;} /* K485 */
__thread const struct efs_chunk_rec *efs_replay_source;
#include "efs/put_ticket.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define BASE_STEP(rc, call) ((rc) = (call)) /* K171: its deadline is not looked at here */
#define DCACHE_NR 32
#define DTRACE(e, ...) do { (void)(e); } while (0)
''' + block('struct put_id {', 'static pthread_mutex_t g_putid_mu = PTHREAD_MUTEX_INITIALIZER;') + '\n' + \
    block('struct dcache_ent {', '\n};') + dcache_own.block(src) + '\n' + block('struct stale_pair {', '\n};') + \
    (block('struct stale_sent {', '\n};') if SENT else '') + r'''
struct dirty_snap {uint64_t chunk_count;efs_ino_t *chunk_inos;uint32_t *chunk_idxs;};
#define INO 4642
#define CI 2033
#define LEN 1024u
#define SPAN_OFF 400u
#define SPAN_LEN 300u
#define OLD_BASE 0xc28987f070b5f01aull
#define NEW_BASE 0x244b546dfa67ace7ull
#define SPAN_A 0xa5ull
''' + ('#define OWN_WHOLE() (slot.whole_seq=1)' if 'whole_seq' in src else '#define OWN_WHOLE() ((void)0)') + r'''
int efs_client_rpc_writer_view(efs_ino_t ino,uint64_t gen,uint32_t ci,struct efs_msg_inode_writer_view_reply *out)
{(void)ino;(void)gen;(void)ci;(void)out;return EFS_ERR_BUSY;}
static struct dcache_ent slot;
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER, io=PTHREAD_MUTEX_INITIALIZER;
static struct efs_chunk_entry row;
static efs_node_id_t nodes[3]={1,2,3};
static uint8_t cks[3][EFS_SUM_SIZE];
static unsigned settled, fetches, overlays, nput, wb_errors, commits;
static int put_fail; /* the next PUT stores nothing */
static int fetch_rc, overlay_rc;
static uint64_t put_bg, put_seq, next_object=0x1000, seqctr=10;
static uint32_t put_off, put_len, put_end;
static uint8_t put_img[LEN];
static struct efs_chunk_delta overlay_d;
int efs_client_put_retry_admitted(efs_ino_t ino,uint32_t ci,uint64_t o,uint64_t seq){(void)ino;(void)ci;(void)o;(void)seq;return 0;}
void efs_client_put_done(efs_ino_t ino,uint32_t ci,uint64_t o){(void)ino;(void)ci;if(o)settled++;}
static void putid_miss_note(efs_ino_t ino,uint32_t ci,const efs_node_id_t *n){(void)ino;(void)ci;(void)n;}
static void report_retry_without_identity(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;}
static void dcache_ensure(void){}
static uint32_t dcache_slot(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;return 0;}
static pthread_mutex_t *dcache_mu(uint32_t s){(void)s;return &mu;}
static pthread_mutex_t *dcache_io_mu(uint32_t s){(void)s;return &io;}
static struct dcache_ent *dcache_find_meta(uint32_t s,efs_ino_t ino,uint32_t ci)
{(void)s;return slot.ino==ino&&slot.ci==ci?&slot:NULL;}
static struct dcache_ent *dcache_find(uint32_t s,efs_ino_t ino,uint32_t ci)
{struct dcache_ent *e=dcache_find_meta(s,ino,ci);return e&&e->data?e:NULL;}
static void dcache_pin_release(struct dcache_ent *e){e->pin_held=0;}
static void dcache_dirty_unlink(struct dcache_ent *e,uint32_t s){(void)s;e->on_dirty=0;}
static void dcache_note_dirty_bytes(int64_t n){(void)n;}
static void dcache_set_dirty(struct dcache_ent *e,uint32_t s){(void)s;e->dirty=1;}
static void dcache_pin_add(struct dcache_ent *e){e->pin_held=1;}
void efs_rdcache_invalidate(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;}
static int dcache_body_to_rdcache(struct dcache_ent *e,uint8_t **img,uint32_t *len){(void)e;*img=NULL;*len=0;return 0;}
static void dcache_img_to_rdcache(efs_ino_t ino,uint32_t ci,uint8_t *img,uint32_t len){(void)ino;(void)ci;(void)img;(void)len;}
static uint64_t loss_at,loss_end;
static void wb_error_given_up(efs_ino_t ino){(void)ino;}
static pthread_mutex_t g_unit_mu=PTHREAD_MUTEX_INITIALIZER;
static int unit_kill(efs_ino_t ino,uint32_t ci,uint64_t *at,uint64_t *end){(void)ino;(void)ci;(void)at;(void)end;return 0;} /* no unit */
static int loss_noted=1; /* 0: the given-up bytes lie below the published size (K217) */
int efs_client_lost_note(efs_ino_t ino,uint64_t at,uint64_t end){assert(ino==INO);loss_at=at;loss_end=end;return loss_noted;}
static unsigned drops,forgets,opens;
static int efs_writer_state_owned(const void *w){return w!=NULL;}
static void wb_error_record_resolve(efs_ino_t ino){(void)ino;}
static void dcache_drop_locked(efs_ino_t ino,uint32_t ci,int skip_dirty){assert(ino==INO&&ci==CI&&skip_dirty==1);drops++;
 if(slot.ino==ino&&!slot.dirty&&!slot.pin_held)memset(&slot,0,sizeof(slot));}
static void dcache_forget_images(efs_ino_t ino,uint32_t ci){assert(ino==INO&&ci==CI);forgets++;}
void efs_client_map_opened(efs_ino_t ino){assert(ino==INO);opens++;}
void *efs_buf_alloc(uint32_t len){return malloc(len);}
void efs_buf_free(void *p,uint32_t len){(void)len;free(p);}
static int alloc_left=-1; /* K485: the allocation that fails, counted from 0; -1: none */
void *efs_buf_alloc_result(uint32_t len,int *rc){void *p=alloc_left--?malloc(len):NULL;*rc=p?EFS_OK:EFS_ERR_NOMEM;return p;}
''' + SEQ_NEXT + r'''
static uint64_t dcache_seq_now(void){return seqctr;}
static void export_forget_unreported(efs_ino_t ino,uint32_t ci){(void)ino;(void)ci;}
static int export_chunk_copy(efs_ino_t ino,uint32_t ci,struct efs_chunk_entry *out)
{(void)ino;(void)ci;*out=row;return 0;}
int efs_client_fetch_published_chunk_obs(efs_ino_t ino,uint32_t ci,uint8_t *buf,uint32_t len,
                                         struct efs_chunk_entry *obs,int *have_obs)
{(void)ino;(void)ci;fetches++;if(fetch_rc){return fetch_rc;}
 memset(buf,'P',len);if(obs){*obs=row;}if(have_obs){*have_obs=1;}return EFS_OK;}
int efs_client_overlay_span(efs_ino_t ino,uint32_t ci,uint8_t *buf,uint32_t len,
                            const struct efs_chunk_delta *d)
{(void)ino;(void)ci;overlays++;overlay_d=*d;if(overlay_rc){return overlay_rc;}
 assert((uint64_t)d->off+d->len<=len);memset(buf+d->off,'A',d->len);return EFS_OK;}
static int dcache_trace_on(void){return 0;}
static void cbase_note(const struct efs_chunk_rec *r){(void)r;}
static void cbase_reconcile(const struct efs_chunk_rec *r,uint64_t g){(void)r;(void)g;}
static uint32_t data_chunk_size(void){return LEN;}
static uint64_t lost_byte=UINT64_MAX;
uint64_t efs_client_lost_byte(efs_ino_t ino){(void)ino;return lost_byte;}
__attribute__((unused)) static void wb_error_record_lost(efs_ino_t i) { (void)i; }
static void dcache_install_image(struct dcache_ent *e,uint8_t *img,uint32_t len,uint64_t seq)
{(void)e;(void)img;(void)len;(void)seq;}
uint64_t efs_client_epoch_get(efs_ino_t ino){(void)ino;return 0;}
static uint64_t shown,shown_by_put; /* an epoch a reply first shows while the PUT runs; 0 = none */
int efs_client_epoch_seen(efs_ino_t ino,uint64_t *e){(void)ino;*e=shown;return EFS_OK;}
int efs_client_pull_chunks_range_absent(efs_ino_t ino,uint32_t lo,uint32_t hi,uint8_t *bits)
{(void)ino;(void)lo;(void)hi;bits[0]=0;return EFS_OK;}
static int real_commit; /* 1: the classifier's commits go through the production function */
static int real_note_committed(efs_ino_t ino,uint32_t ci,uint64_t g,uint64_t o,uint64_t s);
static int dcache_note_committed(efs_ino_t ino,uint32_t ci,uint64_t g,uint64_t o,uint64_t s)
{commits++;return real_commit?real_note_committed(ino,ci,g,o,s):1;}
/* the PUT tickets: `stored` is the one object that reads PUBLISHED, every other one ADMITTED. ticket_rc: no verdict.
 * (an admitted one is rejected, and reads back as rejected). */
static uint64_t stored,pub_obj;
static int ticket_rc,rejects,pub_rc;
int efs_client_put_verdict(efs_ino_t ino,uint32_t ci,uint64_t o,uint64_t seq)
{
 (void)ino;(void)ci;(void)seq;
 if(ticket_rc||o==stored)return ticket_rc?ticket_rc:1;
 rejects++;
 return 0;
}
/* the classifier's own read: `pub_obj` reads PUBLISHED, pub_rc: no verdict */
int efs_client_put_published(efs_ino_t ino,uint32_t ci,uint64_t o,uint64_t seq)
{(void)ino;(void)ci;(void)seq;return pub_rc?pub_rc:o==pub_obj;}
static int dcache_cycle_verdict(efs_ino_t ino,uint32_t ci,const struct efs_chunk_entry *ce,uint64_t s)
{(void)ino;(void)ci;(void)ce;(void)s;return 0;}
static uint64_t dcache_base_gen_of(efs_ino_t ino,uint32_t ci,uint64_t fb)
{return slot.ino==ino&&slot.ci==ci?slot.base_gen:fb;}
static uint64_t wb_error_record_add(efs_ino_t ino){assert(ino==INO);wb_errors++;return 1;}
static void wb_error_record_discarded(efs_ino_t ino,uint64_t at){(void)ino;(void)at;}
static int dcache_replay_stale_ex_budgeted(efs_ino_t ino, uint32_t ci, int absent);
static int replay_fan_run(struct stale_pair *rp,uint64_t n)
{int error=EFS_OK;for(uint64_t i=0;i<n;i++){int rc=dcache_replay_stale_ex_budgeted(rp[i].ino,rp[i].ci,rp[i].absent);
 if(rc!=EFS_OK&&!error)error=rc;}return error;}
static uint64_t report_mono_ms(void){return 0;}
static uint64_t dcache_object_seq_of(efs_ino_t ino,uint32_t ci);
static void putid_note(efs_ino_t ino, uint32_t ci, uint64_t gen, uint64_t seq,
                      const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                      const uint8_t cks[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                      uint32_t delta_off, uint32_t delta_len,
                      uint32_t delta_base_n, uint64_t delta_base_seq,
                      const struct efs_chunk_entry *obs, uint64_t span_base_gen,
                      const struct efs_put_ticket *ticket);
/* The PUT lands: putid_note and the slot record, as dcache_put_now_budgeted. */
static int dcache_put_now(efs_ino_t ino,uint32_t ci,const uint8_t *chunk,uint32_t len,uint64_t bg,
                          uint64_t seq,uint32_t end,uint32_t doff,uint32_t dlen,const struct efs_chunk_entry *obs)
{
 if(shown_by_put){shown=shown_by_put;}
 if(put_fail){nput++;put_bg=bg;return EFS_ERR_NET;}
 put_end=end;assert(len==LEN);nput++;put_bg=bg;put_seq=seq;put_off=doff;put_len=dlen;memcpy(put_img,chunk,len);
 uint64_t object=++next_object;
 struct efs_put_ticket t={.object=object,.id={.seq=object},.inode_gen=1,.fragment_len=LEN/2,.member_mask=7};
 putid_note(ino,ci,object,seq,nodes,cks,doff,dlen,0,0,obs,bg,&t);
 if(slot.ino==ino&&slot.ci==ci&&seq>=slot.object_seq){slot.object_gen=object;slot.object_seq=seq;
  slot.object_span_base_gen=bg;slot.object_delta_off=doff;slot.object_delta_len=dlen;}
 return EFS_OK;
}
''' + '\n'.join(fn(n) for n in ['putid_hash','putid_find','putid_rehash','putid_insert_slot']) + '\n' + \
    fn('putid_note') + fn('rec_ticket') + fn('putid_fill') + fn('putid_drop_snapshot') + \
    fn('dcache_unpublished') + fn('dcache_object_of') + fn('report_fill_owned') + \
    fn('chunk_obs_has_live_spans') + fn('chunk_obs_masked') + fn('stale_pair_cmp') + \
    (fn('stale_sent_cmp') if SENT else '') + \
    fn('replay_seq_undo', True) + fn('replay_unheard', True) + \
    (block('struct stale_retry_view {', '\n};') if 'struct stale_retry_view {' in src else '') + fn('span_refused', True) + fn('stale_retry_owned', True) + fn('stale_repull_replay') + fn('dcache_given_up_drop', True) + fn('dcache_identity_abandon', True) + \
    fn('dcache_cut_at_lost', True) + fn('replay_span_without_body', True) + fn('dcache_cycle_epoch', True) + fn('replay_busy_step') + fn('dcache_replay_stale_ex_budgeted') + \
    (fn('dcache_object_seq_of', True) or
     'static uint64_t dcache_object_seq_of(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}') + \
    block('int efs_client_put_referenced(', '\n}') + '\n' + (block('int efs_client_put_held(', '\n}') if 'int efs_client_put_held(' in src else
     'int efs_client_put_held(efs_ino_t i,uint32_t c,uint64_t o){(void)i;(void)c;(void)o;return 0;}') + '\n' + \
    fn('dcache_add_range') + fn('dcache_lazy_open') + fn('dcache_lazy_takes') + fn('dcache_lazy_settle') + fn('dcache_patch_full') + fn('dcache_patch') + fn('dcache_cycle_sent', True) + \
    re.sub(r'if \(e->writer && e->writer->has_publication\)\s*\(void\)efs_writer_state_report\([^;]*;', '',
           fn('dcache_note_committed').replace('efs_buf_pressure_progress();', '(void)0;').replace(
               'efs_buf_pressure_renew();', '(void)0;')).replace(  # no waiter here
               'dcache_note_committed(', 'real_note_committed(') + r'''
static void reset(void)
{
 for(uint64_t i=0;g_putid&&i<=g_putid_mask;i++)g_putid[i].ino=0;
 g_putid_live=g_putid_used=0;
 memset(&slot,0,sizeof(slot));memset(&row,0,sizeof(row));
 row.generation=NEW_BASE;memcpy(row.fragment_nodes,nodes,sizeof(nodes));
 settled=fetches=overlays=nput=wb_errors=commits=0;fetch_rc=overlay_rc=0;put_bg=put_seq=0;
 real_commit=ticket_rc=rejects=pub_rc=0;stored=pub_obj=0;put_fail=0;
}
/* Span A's PUT (snapshot 5) on base c289 lands. */
static void land_span_a(void)
{
 struct efs_put_ticket t={.object=SPAN_A,.id={.seq=105},.inode_gen=1,.fragment_len=LEN/2,.member_mask=7};
 putid_note(INO,CI,SPAN_A,5,nodes,cks,SPAN_OFF,SPAN_LEN,0,0,NULL,OLD_BASE,&t);
}
/* One STALE round: classify, replay, rebuild the record. 1 = a record is built. */
static int round_after_stale(int *replay_rc,struct efs_chunk_rec *rec)
{
 efs_ino_t inos[1]={INO};uint32_t cis[1]={CI};struct dirty_snap ds={1,inos,cis};
 uint64_t seq=0,sent_seq=0;
 /* the record the STALE round sent, built as report_dirty_ino_run builds it */
 struct efs_chunk_rec sent={.ino=INO,.chunk_index=CI,.base_gen=dcache_base_gen_of(INO,CI,0)};
 if(!report_fill_owned(INO,CI,&sent,&sent_seq,nodes)){*replay_rc=EFS_OK;return 0;}
 *replay_rc=''' + ('stale_repull_replay(&ds,INO,&sent,&sent_seq,1)' if SENT else 'stale_repull_replay(&ds,INO)') + r''';
 memset(rec,0,sizeof(*rec));rec->ino=INO;rec->chunk_index=CI;rec->base_gen=dcache_base_gen_of(INO,CI,0);
 return report_fill_owned(INO,CI,rec,&seq,nodes);
}
/* K225 follow-up: a whole write() 'C' and its first PUT; the object's name. */
static uint8_t whole_c[LEN];
static uint64_t put_image(void)
{
 uint64_t s=dcache_seq_next(&slot);slot.dirty=0; /* the snapshot owns the body's bytes */
 assert(dcache_put_now(INO,CI,whole_c,LEN,EFS_CHUNK_BASE_UNCOND,s,LEN,0,0,NULL)==EFS_OK);
 return slot.object_gen;
}
static uint64_t whole_written(void)
{
 reset();real_commit=1;slot.ino=INO;slot.ci=CI;slot.len=LEN;slot.data=calloc(1,LEN);slot.have_base=1;slot.base_gen=OLD_BASE;
 memset(whole_c,'C',LEN);assert(dcache_patch_full(INO,CI,whole_c,LEN)==0);
 return put_image();
}
/* A REPORT's record of the slot's object, as it leaves. */
static uint64_t send_report(struct efs_chunk_rec *r)
{
 uint64_t seq=0;
 memset(r,0,sizeof(*r));r->ino=INO;r->chunk_index=CI;r->base_gen=slot.base_gen;
 assert(report_fill_owned(INO,CI,r,&seq,nodes));dcache_cycle_sent(r,seq);return seq;
}
static int stale(const struct efs_chunk_rec *r,uint64_t seq)
{
 efs_ino_t inos[1]={INO};uint32_t cis[1]={CI};struct dirty_snap ds={1,inos,cis};
 nput=0;
 return stale_repull_replay(&ds,INO,r,&seq,1);
}
static void no_stale_resend(int built,const struct efs_chunk_rec *rec,const char *what)
{
 if(built&&rec->delta_len&&rec->base_gen==OLD_BASE){
  fprintf(stderr,"K38 %s: the rebuilt REPORT re-sends span %llx+%u+%u on base %llx against "
          "committed %llx (replay returned without a body; livelock)\n",what,
          (unsigned long long)rec->chunk_generation,rec->delta_off,rec->delta_len,
          (unsigned long long)rec->base_gen,(unsigned long long)NEW_BASE);
  exit(1);
 }
}
int main(void)
{
 struct efs_chunk_rec rec;int rc,built;

 /* superseded: snapshot 6 (full image B = 244b) landed, its REPORT committed and
  * freed the body; A's slower PUT lands afterwards and re-inserts its putid. */
 reset();slot.ino=INO;slot.ci=CI;
 land_span_a();
 slot.object_gen=0xb6;slot.object_seq=6;slot.committed_object=0xb6;slot.committed_seq=6;
 slot.snap_seq=6;slot.base_gen=NEW_BASE;slot.data=NULL;
 built=round_after_stale(&rc,&rec);
 no_stale_resend(built,&rec,"superseded");
 assert(rc==EFS_OK&&!built&&!nput&&!wb_errors);
 assert(settled==1); /* A's ticket: no REPORT carries it any more */
 /* the guard: the same late landing no longer re-inserts the putid */
 reset();slot.ino=INO;slot.ci=CI;slot.object_gen=0xb6;slot.object_seq=6;
 slot.committed_object=0xb6;slot.committed_seq=6;slot.snap_seq=6;slot.base_gen=NEW_BASE;
 land_span_a();
 { struct efs_chunk_rec r={.ino=INO};uint64_t s=0;assert(!putid_fill(INO,CI,&r,&s)&&settled==1); }

 /* rebuild: A is the slot's newest object, its body gone (no slot body). */
 reset();slot.ino=INO;slot.ci=CI;slot.object_gen=SPAN_A;slot.object_seq=5;slot.snap_seq=5;
 slot.object_delta_off=SPAN_OFF;slot.object_delta_len=SPAN_LEN;slot.object_span_base_gen=OLD_BASE;
 slot.base_gen=OLD_BASE;slot.stored_end=SPAN_OFF+SPAN_LEN;
 land_span_a();
 built=round_after_stale(&rc,&rec);
 no_stale_resend(built,&rec,"rebuild");
 assert(rc==EFS_OK&&fetches==1&&overlays==1&&nput==1&&!wb_errors);
 assert(put_end==SPAN_OFF+SPAN_LEN); /* K201: the rebuilt object holds what the old one stored */
 assert(overlay_d.generation==SPAN_A&&overlay_d.off==SPAN_OFF&&overlay_d.len==SPAN_LEN&&
        overlay_d.nodes[0]==1&&overlay_d.nodes[2]==3);
 assert(put_bg==NEW_BASE&&put_off==SPAN_OFF&&put_len==SPAN_LEN&&put_seq>=5);
 for(uint32_t i=0;i<LEN;i++)assert(put_img[i]==(i>=SPAN_OFF&&i<SPAN_OFF+SPAN_LEN?'A':'P'));
 assert(built&&rec.base_gen==NEW_BASE&&rec.chunk_generation==next_object&&
        rec.delta_off==SPAN_OFF&&rec.delta_len==SPAN_LEN);
 assert(settled==1); /* the replaced object A */
 /* the same rebuild with no slot node at all (reused after a reclaim) */
 reset();land_span_a();
 built=round_after_stale(&rc,&rec);
 no_stale_resend(built,&rec,"rebuild-noslot");
 assert(rc==EFS_OK&&nput==1&&put_bg==NEW_BASE&&built&&rec.base_gen==NEW_BASE);
 /* K122 S-4: with no slot the rebuild keeps the span's own snapshot order. A slot that is gone while the
  * identity lives means no newer same-session image committed (that would have dropped the identity), and
  * a fresh order would let the old span bytes win over a newer image on the overlap. */
 { struct efs_chunk_rec r={.ino=INO};uint64_t s=0;(void)r;(void)s; assert(put_seq==5); }

 /* lost: A's own object is gone. Fail closed, release the identity. */
 reset();slot.ino=INO;slot.ci=CI;slot.object_gen=SPAN_A;slot.object_seq=5;slot.snap_seq=5;
 slot.object_delta_off=SPAN_OFF;slot.object_delta_len=SPAN_LEN;slot.object_span_base_gen=OLD_BASE;
 slot.wend=SPAN_OFF+SPAN_LEN;land_span_a();overlay_rc=EFS_ERR_NOT_FOUND;
 built=round_after_stale(&rc,&rec);
 no_stale_resend(built,&rec,"lost");
 assert(rc==EFS_OK&&!built&&!nput&&wb_errors==1);
 assert(slot.committed_object==SPAN_A&&slot.committed_seq==5&&!dcache_unpublished(&slot));
 assert(settled==1);
 /* K201: and the chunk's written bytes are noted as given up, so no claim passes them */
 assert(loss_at==(uint64_t)CI*LEN&&loss_end==loss_at+SPAN_OFF+SPAN_LEN);
 assert(!drops&&!forgets&&!opens); /* a recorded byte: the next REPORT's discard takes the copies */
 /* K217: the same loss wholly below the published size, with a cached identity and without any slot (the path that has
  * no body): the identity, the entry, the cached image and the row's age all go at once. */
 for(int noslot=0;noslot<2;noslot++){
  reset();loss_noted=0;drops=forgets=opens=0;
  if(!noslot){slot.ino=INO;slot.ci=CI;slot.object_gen=SPAN_A;slot.object_seq=5;slot.snap_seq=5;slot.pin_held=1;
   slot.object_delta_off=SPAN_OFF;slot.object_delta_len=SPAN_LEN;slot.object_span_base_gen=OLD_BASE;slot.wend=SPAN_OFF+SPAN_LEN;}
  land_span_a();overlay_rc=EFS_ERR_NOT_FOUND;
  built=round_after_stale(&rc,&rec);
  assert(rc==EFS_OK&&!built&&!nput&&wb_errors==1&&settled==1);
  assert(drops==1&&forgets==1&&opens==1&&!slot.ino);
  { struct efs_chunk_rec r={.ino=INO};uint64_t s=0;assert(!putid_fill(INO,CI,&r,&s)); }
 }
 loss_noted=1;

 /* K485: every exit of a replay that stores nothing puts its snapshot number back: the PUT of the span replay (0),
  * then of the whole-chunk replay the alloc of the base (1), no verdict (2) and a body with no record and no base (3).
  * Its fetch and PUT: test_k485_unreported_base.py. */
 for(int how=0;how<4;how++){
  reset();slot.ino=INO;slot.ci=CI;slot.object_gen=SPAN_A;slot.object_seq=5;slot.snap_seq=5;
  slot.base_gen=OLD_BASE;
  if(how==0){slot.object_delta_off=SPAN_OFF;slot.object_delta_len=SPAN_LEN;slot.object_span_base_gen=OLD_BASE;
   land_span_a();put_fail=1;}
  else{slot.data=calloc(1,LEN);slot.len=LEN;slot.wend=LEN;}
  if(how==1){alloc_left=1;}
  if(how==2){slot.have_base=1;slot.unheard=0xc1;ticket_rc=EFS_ERR_NET;}
  int got=dcache_replay_stale_ex_budgeted(INO,CI,0);
  if(got==EFS_OK||slot.snap_seq!=5){
   fprintf(stderr,"replay exit %d: rc=%d snap_seq=%llu, want an error and 5\n",how,got,(unsigned long long)slot.snap_seq);exit(1);}
  free(slot.data);slot.data=NULL;put_fail=0;alloc_left=-1;ticket_rc=0;
 }

 /* K208: a rebase on an absent row is noted under the epoch a reply showed, not the row's 0. */
 reset();slot.ino=INO;slot.ci=CI;slot.data=malloc(LEN);memset(slot.data,'B',LEN);slot.len=LEN;slot.have_base=1;
 slot.base_gen=EFS_CHUNK_BASE_UNCOND;shown=7;OWN_WHOLE();
 assert(dcache_replay_stale_ex_budgeted(INO,CI,1)==EFS_OK&&nput==1);
 if(''' + ('1' if 'dcache_cycle_epoch(' in src else '0') + r''')assert(slot.pending_cycle.valid&&slot.pending_cycle.epoch==7&&!slot.pending_cycle.generation);
 free(slot.data);
 /* K208: a truncate first shown while the PUT runs is newer than what the image rests on: it stays out of the
  * baseline, so the refusal that follows counts as movement. */
 for(int absent=1;absent>=0;absent--) { /* an absent row, and a fetched one */
  reset();slot.ino=INO;slot.ci=CI;slot.data=malloc(LEN);memset(slot.data,'B',LEN);slot.len=LEN;slot.have_base=1;
  slot.base_gen=EFS_CHUNK_BASE_UNCOND;shown=7;shown_by_put=9;if(!absent){row.read_view.count=1;}
  OWN_WHOLE();
  assert(dcache_replay_stale_ex_budgeted(INO,CI,absent)==EFS_OK&&nput==1&&shown==9);
  if(''' + ('1' if 'dcache_cycle_epoch(' in src else '0') + r''')assert(slot.pending_cycle.valid&&slot.pending_cycle.epoch==7);
  free(slot.data);shown=shown_by_put=0;
 }
 /* K508: cut, conditional, no own-range record, and no object_gen at the replay. The body is not the chunk's bytes:
  * it must not be stored unconditionally with the cut's zeros. Nothing is stored and the caller gets EIO. No path into
  * this state is known. */
 {
  reset();slot.ino=INO;slot.ci=CI;slot.data=malloc(LEN);memset(slot.data,'B',LEN);slot.len=LEN;slot.dirty=1;
  lost_byte=(uint64_t)CI*LEN+600;slot.wend=LEN;slot.object_gen=0;slot.object_seq=slot.snap_seq=5;
  slot.base_gen=OLD_BASE;slot.have_base=1;
  int k508=dcache_replay_stale_ex_budgeted(INO,CI,0);
  if(nput||k508!=EFS_ERR_IO){fprintf(stderr,"FAIL K508 replay without object_gen: rc=%d puts=%d unconditional=%d byte600=%d\n",k508,(int)nput,nput&&put_bg==EFS_CHUNK_BASE_UNCOND,nput?put_img[600]:-1);exit(1);}
  free(slot.data);
 }
 /* D71: a re-dirtied body holds bytes of a given-up write() from byte 600 on. 0: two ranges, 1: a whole image,
  * 2: nothing of this client's below the byte, 3: a whole image that was patched (K225: still all its own),
  * 4: a patched one whose whole write() is committed (only the patch is this client's). */
 for(int shape=0;shape<5;shape++){
  reset();slot.ino=INO;slot.ci=CI;slot.data=malloc(LEN);memset(slot.data,'B',LEN);slot.len=LEN;slot.dirty=1;
  memset((uint8_t *)slot.data+550,'F',150);lost_byte=(uint64_t)CI*LEN+600;slot.wend=700;
  slot.object_gen=SPAN_A;slot.object_seq=slot.snap_seq=5;
  if(shape==1){slot.have_base=1;slot.base_gen=EFS_CHUNK_BASE_UNCOND;slot.wend=LEN;}
  else{slot.base_gen=OLD_BASE;own_set(&slot,550,150);}
  if(shape==0)own_add(&slot,100,4);
  if(shape==2)own_set(&slot,600,100);
  if(shape>=3){slot.have_base=1;slot.base_gen=EFS_CHUNK_BASE_UNCOND;slot.wend=LEN;}
  if(shape==1||shape==3){OWN_WHOLE();}
  assert(dcache_replay_stale_ex_budgeted(INO,CI,0)==EFS_OK);
  if(shape==2){assert(!nput&&!fetches&&!slot.dirty&&!dcache_unpublished(&slot));}
  else{
   assert(nput==1);
   for(uint32_t i=0;i<LEN;i++){
    int all=shape==1||shape==3,own=all?i<600:(i>=100&&i<104&&!shape)||(i>=550&&i<600);
    assert(put_img[i]==(own?(i>=550&&i<600?'F':'B'):'P')); /* K508: past the cut, the stored base: no zeros */
   }
   assert(put_end==600&&put_bg==NEW_BASE);
   /* K500: the record of the cut image goes on that PUT's base, whatever the entry says by then */
   struct efs_chunk_rec r={.ino=INO,.chunk_index=CI,.base_gen=slot.base_gen};uint64_t rs=0; /* as the builder fills it */
   assert(report_fill_owned(INO,CI,&r,&rs,nodes)&&r.base_gen==NEW_BASE);
  }
  free(slot.data);
 }
 /* K508, the branch of the cut that stays as it was: a conditional body with no own-range record, a byte given up.
  * The other mount's fsync() came after this one read its base, so the PUT was refused and replays: the row is newer
  * than this mount's object. Nothing of the body, and no zeros, goes over those bytes ('P'). */
 for(int hb=0;hb<2;hb++){
  reset();slot.ino=INO;slot.ci=CI;slot.data=malloc(LEN);memset(slot.data,'B',LEN);slot.len=LEN;slot.dirty=1;
  lost_byte=(uint64_t)CI*LEN+600;slot.wend=LEN;slot.object_gen=SPAN_A;slot.object_seq=slot.snap_seq=5;
  slot.base_gen=OLD_BASE;slot.have_base=hb;
  int k508=dcache_replay_stale_ex_budgeted(INO,CI,0);
  if(hb){assert(k508==EFS_OK&&nput==1&&put_bg==NEW_BASE);for(uint32_t i=0;i<LEN;i++)assert(put_img[i]=='P');}
  else assert(k508==EFS_ERR_IO&&!nput); /* K474: no record and no base */
  free(slot.data);
 }
 /* K500: the row is this mount's own committed object (row bytes 'P'), then a write() of 'F' over [550,700) is given
  * up from byte 600 on and the body is cut. What the replay stores there must be the row's bytes, not the cut's zeros. */
 for(int cut=1;cut>=0;cut--){ /* cut=0, the control: an uncut body of that object is still copied whole */
 reset();slot.ino=INO;slot.ci=CI;slot.data=malloc(LEN);memset(slot.data,'P',LEN);slot.len=LEN;slot.have_base=1;
 slot.base_gen=NEW_BASE;slot.object_gen=slot.committed_object=NEW_BASE;BODY_LABEL(slot,NEW_BASE);
 slot.object_seq=slot.committed_seq=slot.snap_seq=5;
 memset((uint8_t *)slot.data+550,'F',150);own_set(&slot,550,150);slot.dirty=1;slot.wend=700;if(cut){lost_byte=(uint64_t)CI*LEN+600;}else{lost_byte=UINT64_MAX;((uint8_t *)slot.data)[10]='Q';}
 assert(dcache_replay_stale_ex_budgeted(INO,CI,0)==EFS_OK&&nput==1&&put_end==(cut?600:700)&&put_bg==NEW_BASE);
 for(uint32_t i=0;i<LEN;i++){
  int want=i>=550&&i<(cut?600:700)?'F':!cut&&i==10?'Q':'P';
  if(put_img[i]!=want){fprintf(stderr,"K500 cut=%d then replay: byte %u stored %d, wanted %d\n",cut,i,put_img[i],want);exit(1);}
 }
 free(slot.data);
 }
 lost_byte=UINT64_MAX;
 /* K500, one mount's own chain: object 1 and, before its REPORT is answered, object 2 are PUT on one base. 1's answer
  * moves the entry's base; 2's record keeps its PUT's base, is refused and replayed. b: another mount's row lies on
  * top by then. fail: the replay's PUT fails, and no record takes the fetched row as its base. */
 for(int b=0;b<2;b++)for(int fail=0;fail<2;fail++){
  struct efs_chunk_rec r;reset();real_commit=1;row.generation=OLD_BASE;
  slot.ino=INO;slot.ci=CI;slot.len=LEN;slot.data=calloc(1,LEN);slot.have_base=1;slot.base_gen=OLD_BASE;
  memset(slot.data,'X',100);own_add(&slot,0,100);slot.wend=100;
  uint64_t s1=dcache_seq_next(&slot);
  assert(dcache_put_now(INO,CI,slot.data,LEN,OLD_BASE,s1,LEN,0,0,NULL)==EFS_OK);
  uint64_t first=slot.object_gen;
  memset((uint8_t *)slot.data+200,'Y',100);own_add(&slot,200,100);slot.wend=300;
  uint64_t s2=dcache_seq_next(&slot);
  assert(dcache_put_now(INO,CI,slot.data,LEN,OLD_BASE,s2,LEN,0,0,NULL)==EFS_OK);
  (void)real_note_committed(INO,CI,first,first,s1);
  assert(slot.base_gen==first);
  row.generation=b?NEW_BASE:first;
  uint64_t seq=send_report(&r);
  if(r.base_gen!=OLD_BASE){fprintf(stderr,"K500 own chain b=%d: object 2, PUT on the old row, sent with base %llx\n",b,(unsigned long long)r.base_gen);exit(1);}
  put_fail=fail;
  int rc=stale(&r,seq);
  assert(nput==1&&put_bg==row.generation);
  if(fail){
   assert(rc!=EFS_OK);
   struct efs_chunk_rec x={.ino=INO,.chunk_index=CI};uint64_t xs=0;
   int got=report_fill_owned(INO,CI,&x,&xs,nodes);
   if(!got||x.base_gen!=OLD_BASE){ /* it keeps its own PUT's base, so it is refused again */
    fprintf(stderr,"K500 failed replay PUT: object %llx named with base %llx\n",(unsigned long long)x.chunk_generation,(unsigned long long)x.base_gen);exit(1);}
  }else{
   assert(rc==EFS_OK);
   for(uint32_t i=200;i<300;i++)assert(put_img[i]=='Y');
   assert(put_img[500]=='P'); /* the fetched row's bytes outside this mount's own */
   (void)send_report(&r);assert(r.base_gen==row.generation&&r.chunk_generation==next_object);
  }
  free(slot.data);
 }
 /* K500: a whole-chunk write() 'C' (patch_full, no own record) is stored and reported while a second upload of the
  * same body is out; then another mount's row ('P') lies on top and that second record is refused. The other mount's
  * bytes must stay. (Before the first report the write() still owns every byte: K225 step 2 below.) */
 {
  struct efs_chunk_rec r;uint64_t first=whole_written(),s1=slot.object_seq;(void)put_image();
  (void)real_note_committed(INO,CI,first,first,s1);
  assert(slot.data&&!slot.whole_seq&&!slot.own);
  uint64_t seq=send_report(&r);assert(stale(&r,seq)==EFS_OK&&nput==1&&put_bg==NEW_BASE);
  for(uint32_t i=0;i<LEN;i++)
   if(put_img[i]!='P'){fprintf(stderr,"K500 whole write stored, another mount's row on top: byte %u stored %d, the row has 80\n",i,put_img[i]);exit(1);}
  free(slot.data);
 }
 /* K225, through the real write(), patch and commit paths. A 4-byte span's PUT (snapshot s1) is not yet committed; a
  * whole write() 'C' follows. 0: patched, 1: patched after the span's REPORT is accepted, 2: not patched,
  * 3: the whole write()'s own snapshot is committed while the patch waits,
  * 4: as 3, then the patch's image is sent with no answer and a second patch follows: the ranges are all that was
  * written since the committed object, not since the last send. */
 for(int absent=0;absent<2;absent++)for(int step=0;step<5;step++){
  reset();slot.ino=INO;slot.ci=CI;slot.len=LEN;slot.data=calloc(1,LEN);slot.have_base=1;slot.base_gen=OLD_BASE;
  own_set(&slot,0,4);slot.dirty=1;slot.wend=4;
  uint64_t s1=dcache_seq_next(&slot);
  slot.object_gen=SPAN_A;slot.object_seq=s1;slot.object_delta_len=4;slot.object_span_base_gen=OLD_BASE;
  uint8_t c[LEN],d[50];memset(c,'C',LEN);memset(d,'D',sizeof(d));
  slot.sent_whole=77;assert(dcache_patch_full(INO,CI,c,LEN)==0&&!slot.sent_whole);
  if(step>=3){uint64_t s2=dcache_seq_next(&slot);slot.object_gen=0xc0;slot.object_seq=s2;slot.object_delta_len=0;}
  if(step!=2){assert(dcache_patch(INO,CI,200,d,sizeof(d))==0);}
  if(step==1){assert(!real_note_committed(INO,CI,0,SPAN_A,s1)||slot.committed_seq==s1);}
  if(step>=3){(void)real_note_committed(INO,CI,0xc0,0xc0,slot.object_seq);assert(slot.sent_whole==0xc0);}
  if(step==4){
   uint64_t s3=dcache_seq_next(&slot);slot.object_gen=0xd0;slot.object_seq=s3;slot.object_span_base_gen=EFS_CHUNK_BASE_UNCOND;
   struct efs_chunk_rec sent={.ino=INO,.chunk_index=CI,.chunk_generation=0xd0,.base_gen=EFS_CHUNK_BASE_UNCOND};
   dcache_cycle_sent(&sent,s3);assert(sent.base_gen==0xc0);
   uint8_t e2[50];memset(e2,'E',sizeof(e2));assert(dcache_patch(INO,CI,400,e2,sizeof(e2))==0);
  }
  assert(slot.data);
  assert(dcache_replay_stale_ex_budgeted(INO,CI,absent)==EFS_OK&&nput==1);
  for(uint32_t i=0;i<LEN;i++){
   int patched=step!=2&&i>=200&&i<250,second=step==4&&i>=400&&i<450;
   int want=patched?'D':second?'E':step<3?'C':absent?0:'P';
   if(put_img[i]!=want){fprintf(stderr,"K225 absent=%d step=%d: byte %u stored %d, want %d\n",absent,step,i,put_img[i],want);exit(1);}
  }
  assert(put_bg==(absent?0:NEW_BASE));
  assert(slot.sent_whole==(step<3?0u:0xc0u)); /* until its own record is sent, the next rests there */
  free(slot.data);
 }
 /* K225 follow-up, path 2: a REPORT answered STALE for another chunk stored this record; another mount's image
  * replaced it before the repull. Its ticket reads PUBLISHED: nothing is stored again. 0: the whole write()'s own
  * image, 1: the patched image that rests on it. */
 for(int patched=0;patched<2;patched++){
  struct efs_chunk_rec r;uint64_t object=whole_written();
  if(patched){
   uint64_t s0=send_report(&r);assert(dcache_patch(INO,CI,200,(const uint8_t *)"DDDD",4)==0);
   assert(dcache_note_committed(INO,CI,object,object,s0)==1);object=put_image();
  }
  uint64_t seq=send_report(&r);pub_obj=object;if(patched){assert(r.base_gen!=EFS_CHUNK_BASE_UNCOND);}
  assert(stale(&r,seq)==EFS_OK);
  assert(!rejects); /* stored: nothing to reject */
  if(nput){fprintf(stderr,"K225 stored record patched=%d: stored again over the newer image (byte 0 '%c')\n",patched,put_img[0]);exit(1);}
  assert(!slot.whole_seq&&slot.committed_object==object);
  { struct efs_chunk_rec x={.ino=INO};uint64_t xs=0;assert(!putid_fill(INO,CI,&x,&xs)); }
  free(slot.data);
  /* its ticket cannot be read: nothing is stored, the error is the REPORT's, the body stays */
  object=whole_written();seq=send_report(&r);pub_obj=0;pub_rc=EFS_ERR_NET;
  {int rc=stale(&r,seq);if(rc!=EFS_ERR_NET||nput||!slot.whole_seq){fprintf(stderr,"K225 unreadable ticket: rc=%d nput=%d whole=%llu\n",rc,nput,(unsigned long long)slot.whole_seq);exit(1);}}
  pub_rc=0;free(slot.data);
 }
 pub_obj=0;
 /* Path 1: the first image's answer is lost, the patched image replaces its object, the one sent next is refused.
  * 0: the first was stored: only the patch goes onto what is published. 1: it was not: it is rejected and the whole
  * write() replays. 2: its ticket cannot be read: nothing is stored, the error is the REPORT's. */
 for(int how=0;how<3;how++){
  struct efs_chunk_rec r;uint64_t first=whole_written();(void)send_report(&r);
  assert(dcache_patch(INO,CI,200,(const uint8_t *)"DDDD",4)==0);
  (void)put_image();
  /* the ticket is kept although the patched image replaced the object */
  if(!efs_client_put_held(INO,CI,first)||!efs_client_put_referenced(INO,CI,first)){
   fprintf(stderr,"K225 lost answer: the unanswered object's ticket was given up with its verdict unread\n");exit(1);}
  uint64_t seq=send_report(&r);assert(r.base_gen==first);
  stored=how?0:first;ticket_rc=how==2?EFS_ERR_NET:0;
  int rc=stale(&r,seq);
  if(how==2){
   assert(rc==EFS_ERR_NET&&!nput&&efs_client_put_held(INO,CI,first));free(slot.data);continue;}
  assert(rc==EFS_OK&&nput==1&&put_bg==NEW_BASE);
  assert(rejects==(how?1:0)); /* the unanswered one is rejected before anything replaces it */
  for(uint32_t i=0;i<LEN;i++){
   int want=i>=200&&i<204?'D':how?'C':'P';
   if(put_img[i]!=want){fprintf(stderr,"K225 lost answer how=%d: byte %u stored %d, want %d\n",how,i,put_img[i],want);exit(1);}
  }
  assert(!efs_client_put_held(INO,CI,first));
  free(slot.data);
 }
 /* An image whose own REPORT was answered STALE and that reads admitted was refused: it is rejected on the host
  * too, so no late copy of it can apply, and the whole write() replays. */
 {
  struct efs_chunk_rec r;(void)whole_written();uint64_t seq=send_report(&r);
  assert(stale(&r,seq)==EFS_OK&&nput==1&&rejects==1&&put_bg==NEW_BASE);
  for(uint32_t i=0;i<LEN;i++)assert(put_img[i]=='C');
  free(slot.data);
 }
''' + (r''' /* the unheard image ends with an accepted one that rests on it, and with a new whole write() */
 for(int how=0;how<2;how++){
  struct efs_chunk_rec r;uint64_t first=whole_written();(void)send_report(&r);
  assert(dcache_patch(INO,CI,200,(const uint8_t *)"DDDD",4)==0);
  uint64_t second=put_image(),seq=send_report(&r);assert(slot.unheard==first);
  if(how){assert(dcache_patch_full(INO,CI,whole_c,LEN)==0);}
  else{assert(dcache_note_committed(INO,CI,second,second,seq)==1);}
  assert(!slot.unheard&&!efs_client_put_held(INO,CI,first));
  free(slot.data);
 }
''' if 'unheard' in src else '') + r''' /* transient: the committed image fetch is BUSY. Retain, no verdict. */
 reset();land_span_a();fetch_rc=EFS_ERR_BUSY;
 built=round_after_stale(&rc,&rec);
 assert(rc==EFS_ERR_BUSY&&!nput&&!wb_errors&&built&&rec.chunk_generation==SPAN_A);
 /* The once-only retry belongs to the immutable PUT, not each callback. */
 reset();land_span_a();putid_find(INO,CI)->stale_retry=1;land_span_a();
 assert(putid_find(INO,CI)->stale_retry==1);
 struct efs_put_ticket fresh={.object=SPAN_A+1,.id={.seq=106},.inode_gen=1,.fragment_len=LEN/2,.member_mask=7};
 putid_note(INO,CI,SPAN_A+1,6,nodes,cks,SPAN_OFF,SPAN_LEN,0,0,NULL,OLD_BASE,&fresh);
 assert(!putid_find(INO,CI)->stale_retry);
 puts("K38 STALE span without body: superseded drop + late-PUT guard, rebuild on committed base "
      "from own object, fail-closed lost object, retained transient PASS");
 return 0;
}
'''
if 'uint8_t stale_retry;' not in src:
    a=code.index(' /* The once-only retry belongs')
    b=code.index(' puts("K38 STALE span',a)
    code=code[:a]+code[b:]
with tempfile.TemporaryDirectory(prefix='efs-k38-replay-') as d:
    p = Path(d)/'test.c'; p.write_text('#define BODY_LABEL(e,g) %s\n' % LABEL + code)
    cmd = shlex.split(os.getenv('CC', 'cc'))+['-std=gnu11', '-g', '-O1', '-Wall', '-Wextra', '-Werror',
        '-Wno-unused-function', '-pthread', '-I'+str(root/'include'), '-I'+str(root/'src/client')]
    cmd += shlex.split(os.environ.get('WB_RUNTIME_CFLAGS', ''))
    subprocess.run(cmd+[str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
