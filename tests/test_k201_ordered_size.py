#!/usr/bin/env python3
"""K201 unit: a REPORT's claimed size never covers a byte this client accepted, has not published, and no published
size covers yet (rule a2, D70); the records past that byte wait.

Where that byte was given up, the records past it are marked to be discarded instead, and a write() unit with a given-up
chunk is discarded whole.

Runs the production claim, unit shape, hold, drop, cut walk and discard from write.c and the published-size table from ops.c over a
small cache (2 shards, so a cut more than 2 chunks up takes the table walk). The listed checks: a chunk dirty, in
flight, landed but not in the REPORT, or rewritten behind a landed object; overwrites below the published size; a
unit held whole; a unit with a given-up chunk (wholly past the published size, straddling it, wholly below it, merged
with a later write's, still being copied, with a PUT in flight across a truncate, given up by the forced unmount, marked
before or after the shape, formed after the give-up, marked without memory); a held record below the byte; this client's truncate; the forced unmount's discard; a record given up with a writeback error; what a
drop discards and what it leaves (nothing counted as held, no entry left cached); the epoch rule of the published size;
a claim raising nothing after a cut; the cut of a re-dirtied copy at the lost byte, which changes no claim; an owed O_APPEND end clamped to the cut; the stored end a landing keeps for its object; the
table, the walk and the discard from three threads at once (checked under EFS_TEST_TSAN=1). Not covered here: a file
written by several clients, a partly applied REPORT, and anything mounted.
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K201_WRITE_SOURCE', root / 'src/client/write.c')).read_text()
ops = (root / 'src/client/ops.c').read_text()


def fn(name, text=src):
    m = re.search(r'^(?:static )?[a-z][^\n;]*\b' + name + r'\([^;]+?\)\n\{', text, re.M)
    assert m, name
    return text[m.start():text.index('\n}', m.end()) + 2]


a = ops.index('#define EPOCH_BUCKETS')
table = ops[a:ops.index('static void epoch_seen_raise', a)].replace('static int g_epoch_seen_lost;', 'static int g_epoch_seen_lost __attribute__((unused));')
table += '\n'.join(fn(n, ops) for n in (
    'efs_client_published_note', 'efs_client_published_round', 'efs_client_published_raise', 'efs_client_published_cut',
    'efs_client_lost_note', 'efs_client_lost_byte',
    'efs_client_published', 'efs_client_lost_clear_if'))
a = src.index('struct size_owed {')
product = src[a:src.index('static struct size_owed **report_owed_find', a)]
product += 'static __thread efs_ino_t t_lost_defer[16];\nstatic __thread unsigned t_lost_defer_n;\n'
product += 'static uint64_t g_lost_scan_gen;\n' + fn('lost_scan_moved') + '\nstatic void (*g_scan_hook)(void);\n'
a = src.index('struct cut_carried {')
product += src[a:src.index('};', a) + 3] + fn('cut_carried_cmp')
product += '\n'.join(fn(n) for n in (
    'report_owed_find', 'report_owed_unlink', 'efs_client_append_reserved', 'efs_client_append_closed',
    'report_owed_keep', 'report_owed_claim', 'dcache_written_end', 'report_written_end', 'report_hold_file', 'dcache_unpublished_at',
    'dcache_unpublished_from', 'report_cut_files', 'report_size_hash', 'report_claim_sizes', 'efs_dcache_discard_dirty', 'efs_dcache_discards',
    'dcache_newer_dirt', 'dcache_forget_images', 'dcache_given_up_drop', 'shared_take_back_chunk', 'efs_dcache_taken_back_pending', 'dcache_identity_abandon',
    'dcache_unpublished', 'report_drop_chunk', 'report_drop_rest', 'report_lost_defer', 'report_units_remark',
    'unit_find', 'unit_chunk_state', 'unit_empty', 'unit_kill', 'report_cut_units', 'unit_retire_dead',
    # how a REPORT takes a dirty chunk's record, and what ends an older PUT's hold on the entry
    'dcache_keep_on_drop', 'dcache_pending_of', 'report_retry_without_identity', 'dcache_object_of', 'report_fill_owned',
    'dcache_snapshot_done_locked', 'dcache_snapshot_done', 'dcache_cut_at_lost'))
# K403 (b): the walk's queues. The publication slots and the metadata flush ring are stubbed: a case sets them directly
product += '''
#define PUB_SLOTS 64
#define EFS_META_FLUSH_QLEN 64
struct pub_queued {struct pub_queued *next; efs_ino_t ino;};
static struct pub_queued *pub_queue;
static efs_ino_t g_pub_held_ino;
static int pub_slot_holds(int i, efs_ino_t ino){(void)i;return g_pub_held_ino == ino;}
static struct { pthread_mutex_t dirty_mu, meta_flush_mu; unsigned meta_flush_qh, meta_flush_qn; efs_ino_t meta_flush_q[EFS_META_FLUSH_QLEN]; }
    g_client = {PTHREAD_MUTEX_INITIALIZER, PTHREAD_MUTEX_INITIALIZER, 0, 0, {0}};
'''
def counted(text, var):
    head, brace, rest = text.partition('{\n')
    assert brace
    return head + brace + '    ' + var + '++;\n' + rest
walk_text = fn('dcache_lost_refused_left')
# the race unit: the hook runs after the dcache scan and before the queue scans, where a backward move can land
marker = '    pthread_mutex_lock(&g_client.dirty_mu);\n    int queued = 0;'
assert walk_text.count(marker) == 1
walk_text = walk_text.replace(marker, '    if (g_scan_hook) g_scan_hook();\n' + marker)
product += walk_text + '\n' + fn('efs_dcache_lost_settle')
# K403: the latch registry the give-up raises (write.c wb_error_*): its record, mutex and buckets
a = src.index('struct wb_inode_error {')
product = '\n#include "efs/wb_recovery.h"\n#define WB_ERROR_BUCKETS 256\n' + src[a:src.index('};', a) + 3] + '\n' + \
    'static pthread_mutex_t g_wb_error_mu = PTHREAD_MUTEX_INITIALIZER;\nstatic struct wb_inode_error *g_wb_errors[WB_ERROR_BUCKETS];\n' + \
    fn('wb_error_get') + '\n' + fn('wb_error_retire') + '\n' + counted(fn('wb_error_record_resolve'), 'resolved') + '\n' + fn('wb_error_record_add') + '\n' + fn('efs_wb_inode_stalled') + '\n' + counted(fn('wb_error_record_lost'), 'losses') + '\n' + fn('dcache_owed_clear_locked') + '\n' + fn('dcache_owed_mark') + '\n' + fn('dcache_metadata_idle') + '\n' + fn('efs_dcache_owed_teardown') + '\n' + product
cut_units = fn('report_cut_units')
assert cut_units.count('realloc(*held') == 1
product = product.replace(cut_units, cut_units.replace('realloc(*held', 'cut_realloc(*held'))
# Hooks around the cut's walk of the cache, for what happens beside a REPORT between its reads of the lost byte.
walk = fn('report_cut_files')
assert product.count(walk) == 1
product = product.replace(walk, '''static void (*g_walk_before)(void),(*g_walk_after)(void);
static uint64_t walk_hooked(efs_ino_t ino,uint64_t from,uint64_t upto,const struct cut_carried *car,uint32_t n){
 if(ino==7&&g_walk_before)g_walk_before();
 uint64_t cut=dcache_unpublished_from(ino,from,upto,car,n);
 if(ino==7&&g_walk_after)g_walk_after();
 return cut;}
#define dcache_unpublished_from walk_hooked
''' + walk + '\n#undef dcache_unpublished_from\n')
# Publication units: the table, and the shape that frames and holds them.
a = src.index('#define UNIT_BUCKETS')
b = src.index('PTHREAD_MUTEX_INITIALIZER;\n', src.index('static pthread_mutex_t g_unit_mu = ', a))
units = src[a:b] + 'PTHREAD_MUTEX_INITIALIZER;\nstatic uint64_t g_unit_version;\n'
units += 'static __thread const struct efs_chunk_rec *unit_sort_recs;\n'
units += '\n'.join(fn(n) for n in ('unit_ord_cmp', 'unit_rec_find'))
shape = '\n'.join(fn(n) for n in ('report_units_shape', 'report_units_published', 'unit_gate_cut'))
product = '\n' + units + product + shape
# The ends the cut reads are kept by the snapshot and by its landing, a statement inside dcache_put_now_budgeted.
product += '\nstatic uint64_t g_dcache_seq;\n' + fn('dcache_seq_next') + '\n' + fn('dcache_body_first_put')
a = src.rindex('\n        if (de', 0, src.index('de->object_gen = obj;\n'))  # with its guard against an older PUT
product += ('\n#define dcache_index_set(slots, s) ((void)(s))\n'
            'static void landed_end(struct dcache_ent *de, uint64_t obj, uint64_t snap_seq, uint32_t snap_end)\n{\n'
            'uint64_t superseded = 0; int first = 0; uint32_t sl = dcache_slot(de->ino, de->ci);\n' +
            src[a:src.index('de->object_span_base_gen', a)] + '}\n(void)superseded; (void)sl; (void)first;\n}\n')
code = r'''
#include "efs/protocol.h"
#define unit_wake() ((void)0) /* K237: the PUT landing wakes a held unit (write.c) */
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CS 131072ull
#define DCACHE_SLOTS 128u
#define DCACHE_SHARDS 2u
struct report_held {efs_ino_t ino; uint32_t ci; int gone;};
struct unit_sent {efs_ino_t ino; uint32_t lo, hi; uint64_t version;};
struct dcache_ent {efs_ino_t ino; uint32_t ci, len, wend, stored_end, snapshots; int dirty, pin_held, stalled; uint8_t owed; void *writer; uint8_t *data; int on_dirty, reclaim_claimed, present_extra;
 uint8_t room_noted;
 uint64_t object_delegation_grant, object_gen, object_seq, snap_seq, committed_object, committed_seq, given_up_seq, given_up_mut; unsigned char taken_back; struct dcache_ent *next;
 efs_node_id_t object_nodes[EFS_NUM_FRAGMENTS]; uint8_t object_cks[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
 uint32_t object_delta_off, object_delta_len, object_delta_base_n, object_publish_flags;
 uint64_t object_span_base_gen, object_delta_base_seq, object_publish_epoch;
 uint8_t nrange; int have_base; uint32_t roff[32], rlen[32]; uint64_t base_gen, mutation;};
static struct {struct dcache_ent e[DCACHE_SLOTS]; pthread_mutex_t shard[DCACHE_SHARDS];
 uint64_t pressure_slots[DCACHE_SHARDS][DCACHE_SLOTS/DCACHE_SHARDS/64];} g_dcache;
static uint32_t dcache_slot(efs_ino_t ino,uint32_t ci){(void)ino;return ci%DCACHE_SLOTS;}
static pthread_mutex_t *dcache_mu(uint32_t s){return &g_dcache.shard[s%DCACHE_SHARDS];}
static struct dcache_ent *dcache_find_meta(uint32_t s,efs_ino_t ino,uint32_t ci){
 for(struct dcache_ent *e=&g_dcache.e[s];e;e=e->next)if(e->ino==ino&&e->ci==ci)return e;
 return NULL;}
static uint64_t data_chunk_size(void){return CS;}
static int efs_writer_state_owned(const void *w){return w!=NULL;}
static unsigned g_dcache_ensure_n;
static void dcache_ensure(void){g_dcache_ensure_n++;}
static void dcache_log_discard(const struct dcache_ent *e,const char *c){(void)e;(void)c;}
static void dcache_note_dirty_bytes(int64_t d){(void)d;}
static void dcache_dirty_unlink(struct dcache_ent *e,uint32_t s){(void)e;(void)s;}
static void dcache_pin_release(struct dcache_ent *e){if(e->pin_held&&!e->stalled&&!e->snapshots)e->pin_held=0;}
static pthread_mutex_t g_epoch_mu[64];
struct put_id {uint64_t gen;};
static pthread_mutex_t g_putid_mu=PTHREAD_MUTEX_INITIALIZER;
static struct put_id *putid_find(efs_ino_t i,uint32_t ci){(void)i;(void)ci;return NULL;}
struct unit_gate {efs_ino_t ino; int cut; uint64_t floor;};
static void unit_gate_cut(uint64_t floor);
static __thread struct unit_gate *t_unit_gate;
static __thread __attribute__((unused)) uint32_t t_run_progress;
static __thread __attribute__((unused)) int t_shape_capped;
static void unit_gate_drop_locked(struct unit_gate *g){(void)g;}
struct unit_span;
struct unit_ino;
static struct unit_ino *unit_find(efs_ino_t ino,int create);
static int unit_chunk_state(efs_ino_t ino,uint32_t ci,uint64_t *object);
static int unit_empty(efs_ino_t ino,const struct unit_span *sp);
static int unit_kill(efs_ino_t ino,uint32_t ci,uint64_t *at,uint64_t *end);
static void unit_retire_dead(efs_ino_t ino);
static void report_cut_units(struct efs_chunk_rec *c,uint64_t *s,uint32_t *n,const struct efs_ino_size_rec *ir,uint32_t in,
 struct report_held **h,uint32_t *nh);
/* What a drop asks of the rest of the client, counted. */
static unsigned cleared,given_up,marks,losses,resolved,putids,forgot,invalid,reopened,g_taken_back;
static void efs_wb_loss_cleared(efs_ino_t i){(void)i;__atomic_add_fetch(&cleared,1,__ATOMIC_RELAXED);}
static void wb_error_given_up(efs_ino_t i){(void)i;given_up++;}
static int discarded; /* K403: given-up errors ended because the bytes are gone */
static void wb_error_discarded(efs_ino_t i){(void)i;discarded++;}
static void efs_client_mark_chunk_dirty(efs_ino_t i,uint32_t ci){(void)i;(void)ci;marks++;}
static void efs_client_mark_ino_dirty(efs_ino_t i){(void)i;}
static void putid_drop(efs_ino_t i,uint32_t ci,uint64_t gen){(void)i;(void)ci;(void)gen;putids++;}
/* The identity table has dropped what a verdict settled: the cache entry is the builder's only source. */
static int putid_fill(efs_ino_t i,uint32_t ci,struct efs_chunk_rec *r,uint64_t *q){(void)i;(void)ci;(void)r;(void)q;return 0;}
static void putid_miss_note(efs_ino_t i,uint32_t ci,const efs_node_id_t *n){(void)i;(void)ci;(void)n;}
#define rec_ticket(r,a,b,c,d) ((void)(r))
static void export_forget_unreported(efs_ino_t i,uint32_t ci){(void)i;(void)ci;forgot++;}
/* K217: the order of a give-up's steps: identity, cache entry, count, image, row. */
static uint64_t g_dcache_discards,at_drop,at_invalid;
uint64_t efs_dcache_discards(void);
static unsigned snapdrops,snaps_at_open,invalid_at_open;
static void putid_drop_snapshot(efs_ino_t i,uint32_t ci,uint64_t gen,uint64_t seq){(void)i;(void)ci;(void)gen;(void)seq;snapdrops++;}
static void efs_rdcache_invalidate(efs_ino_t i,uint32_t ci){(void)i;(void)ci;invalid++;at_invalid=efs_dcache_discards();}
static void efs_client_map_opened(efs_ino_t i){(void)i;reopened++;snaps_at_open=snapdrops;invalid_at_open=invalid;}
static int dcache_keep_on_drop(const struct dcache_ent *e);
static void (*g_drop_before)(void);
static int no_memory;
static void *cut_realloc(void *p,size_t n){return no_memory?NULL:realloc(p,n);}
static void dcache_owed_clear_locked(struct dcache_ent *e);
static void dcache_drop_locked(efs_ino_t ino,uint32_t ci,int skip_dirty){
 uint32_t s=dcache_slot(ino,ci);struct dcache_ent *head=&g_dcache.e[s],*prev=NULL;
 if(g_drop_before)g_drop_before();
 at_drop=efs_dcache_discards();
 pthread_mutex_lock(dcache_mu(s));
 for(struct dcache_ent *e=head;e;prev=e,e=e->next){
  if(e->ino!=ino||e->ci!=ci)continue;
  if(e->writer||e->stalled||(skip_dirty>=0&&e->snapshots)||(skip_dirty>0&&dcache_keep_on_drop(e)))break;
  dcache_owed_clear_locked(e); /* K403: the free takes the copy, and with it the give-up's record */
  if(prev){prev->next=e->next;free(e);}
  else if(e->next){struct dcache_ent *n=e->next;*e=*n;free(n);}
  else memset(e,0,sizeof(*e));
  break;}
 pthread_mutex_unlock(dcache_mu(s));}
''' + table + product + r'''
static const char *what;static unsigned failures;
#define CHECK(x) do{if(!(x)){printf("K201 FAIL %s: %s [marks=%u losses=%u resolved=%u forgot=%u invalid=%u reopened=%u snapdrops=%u given_up=%u]\n",what,#x,marks,losses,resolved,forgot,invalid,reopened,snapdrops,given_up);failures++;}}while(0)
static struct dcache_ent *entry(efs_ino_t ino,uint32_t ci){return dcache_find_meta(dcache_slot(ino,ci),ino,ci);}
static struct dcache_ent *add(efs_ino_t ino,uint32_t ci,uint32_t wend){
 uint32_t s=dcache_slot(ino,ci);struct dcache_ent *e=&g_dcache.e[s];
 if(e->ino){struct dcache_ent *n=calloc(1,sizeof(*n));assert(n);n->next=e->next;e->next=n;e=n;}
 e->ino=ino;e->ci=ci;e->wend=wend;
 g_dcache.pressure_slots[s%DCACHE_SHARDS][s/DCACHE_SHARDS/64]|=1ull<<(s/DCACHE_SHARDS%64);
 return e;}
/* The chunk states. Written, never put; its first PUT in flight; landed, not yet reported; applied. */
static void dirty(efs_ino_t ino,uint32_t ci,uint32_t n){add(ino,ci,n)->dirty=1;}
/* A stored copy: its body holds the bytes a give-up refuses (K403: the owed mark needs a body). */
static uint8_t g_copy_body[EFS_CHUNK_SIZE];
static void flying(efs_ino_t ino,uint32_t ci,uint32_t n){struct dcache_ent *e=add(ino,ci,n);e->snapshots=1;e->snap_seq=1;e->data=g_copy_body;}
static struct dcache_ent *landed(efs_ino_t ino,uint32_t ci,uint32_t n){struct dcache_ent *e=add(ino,ci,n);
 e->object_gen=100+ci;e->object_seq=e->snap_seq=1;e->stored_end=n;e->data=g_copy_body;return e;}
struct round {struct efs_chunk_rec c[8];uint64_t seq[8],cap[2];uint32_t n,nsent,nheld;struct efs_ino_size_rec ir[2];
 struct unit_sent sent[8];struct report_held *held;};
static void begin(const char *name){what=name;marks=losses=resolved=putids=forgot=invalid=reopened=given_up=0;snapdrops=0;g_drop_before=NULL;
 for(uint32_t s=0;s<DCACHE_SLOTS;s++)for(struct dcache_ent *e=g_dcache.e[s].next,*n;e;e=n){n=e->next;free(e);}
 memset(g_dcache.e,0,sizeof(g_dcache.e));memset(g_dcache.pressure_slots,0,sizeof(g_dcache.pressure_slots));
 for(uint32_t b=0;b<UNIT_BUCKETS;b++){for(struct unit_ino *u=g_units[b],*n;u;u=n){n=u->next;free(u->span);free(u);}g_units[b]=NULL;}g_unit_dead=0;g_walk_before=g_walk_after=NULL;
 for(uint32_t b=0;b<WB_ERROR_BUCKETS;b++){for(struct wb_inode_error *n=g_wb_errors[b],*x;n;n=x){x=n->next;free(n);}g_wb_errors[b]=NULL;}
 efs_client_published_cut(7,0);efs_client_published_cut(9,0);efs_client_append_closed(7);}
/* A REPORT carrying the landed chunks `ci` of file 7 (each its own unit, or one unit `joined`) and chunk 0 of file 9. */
static int joined;
static void report(struct round *r,const uint32_t *ci,uint32_t n){
 free(r->held);memset(r,0,sizeof(*r));
 if(!entry(9,0))landed(9,0,4096);
 for(uint32_t i=0;i<n;i++){r->c[i].ino=7;r->c[i].chunk_index=ci[i];r->c[i].chunk_generation=entry(7,ci[i])->object_gen;
  r->sent[i]=(struct unit_sent){7,ci[i],ci[i],i+1};}
 r->c[n].ino=9;r->c[n].chunk_generation=entry(9,0)->object_gen;r->sent[n]=(struct unit_sent){9,0,0,99};
 r->n=r->nsent=n+1;
 if(joined){r->sent[0]=(struct unit_sent){7,ci[0],ci[n-1],1};r->sent[1]=r->sent[n];r->nsent=2;}
 r->ir[0].ino=7;r->ir[1].ino=9;if(!r->cap[0])r->cap[0]=r->cap[1]=1ull<<30;
 uint32_t files=report_claim_sizes(r->c,r->seq,&r->n,r->ir,r->cap,2,r->sent,&r->nsent,&r->held,&r->nheld);
 CHECK(files==2&&r->ir[1].ino==9&&r->ir[1].size==4096); /* the other file is never touched */
}
static int carries(const struct round *r,uint32_t ci){
 for(uint32_t i=0;i<r->n;i++)if(r->c[i].ino==7&&r->c[i].chunk_index==ci)return 1;
 return 0;}
static int unit(const struct round *r,uint32_t ci){
 for(uint32_t i=0;i<r->nsent;i++)if(r->sent[i].ino==7&&r->sent[i].lo==ci)return 1;
 return 0;}
static uint32_t remark(const struct round *r){return report_units_remark(r->held,r->nheld);}
static int gone(const struct round *r){int n=0;for(uint32_t i=0;i<r->nheld;i++)n+=!!r->held[i].gone;return n;}
static int dead(const struct round *r){int n=0;for(uint32_t i=0;i<r->nheld;i++)n+=r->held[i].gone==2;return n;}
/* A publication unit of file 7, as unit_begin leaves one. */
static struct unit_span *span(uint32_t lo,uint32_t hi){
 struct unit_ino *u=unit_find(7,1);assert(u);
 if(!u->cap){u->cap=8;u->span=calloc(u->cap,sizeof(*u->span));assert(u->span);}
 assert(u->n<u->cap);u->span[u->n]=(struct unit_span){lo,hi,0,++g_unit_version,0};return &u->span[u->n++];}
static unsigned spans(void){struct unit_ino *u=unit_find(7,0);return u?u->n:0;}
/* A built REPORT in the production order, shape then claim, of the landed chunks `ci` of file 7 and chunk 0 of file 9. */
static struct unit_sent *us;static uint32_t nus;
static void shape(struct round *r,const uint32_t *ci,uint32_t n){
 free(r->held);memset(r,0,sizeof(*r));nus=0;
 if(!entry(9,0))landed(9,0,4096);
 for(uint32_t i=0;i<n;i++)r->c[i]=(struct efs_chunk_rec){.ino=7,.chunk_index=ci[i],.chunk_generation=entry(7,ci[i])->object_gen};
 r->c[n]=(struct efs_chunk_rec){.ino=9,.chunk_generation=entry(9,0)->object_gen};r->n=n+1;
 r->ir[0].ino=7;r->ir[1].ino=9;r->cap[0]=r->cap[1]=1ull<<30;
 CHECK(report_units_shape(r->c,r->seq,&r->n,&us,&nus,&r->held,&r->nheld)==EFS_OK);}
static void claim(struct round *r){
 CHECK(report_claim_sizes(r->c,r->seq,&r->n,r->ir,r->cap,2,us,&nus,&r->held,&r->nheld)==2);}
static void shaped(struct round *r,const uint32_t *ci,uint32_t n){shape(r,ci,n);claim(r);}
static unsigned cached(efs_ino_t ino){unsigned n=0;
 for(uint32_t s=0;s<DCACHE_SLOTS;s++)for(struct dcache_ent *e=&g_dcache.e[s];e;e=e->next)n+=e->ino==ino;
 return n;}
static uint64_t pub(void){uint64_t lost;return efs_client_published(7,&lost);}
/* A REPORT of chunk 0 of file 7, marked dirty: its record, if the builder takes one, then the claim. */
static void filled(struct round *r){
 free(r->held);memset(r,0,sizeof(*r));r->c[0].ino=7;r->n=(uint32_t)report_fill_owned(7,0,&r->c[0],&r->seq[0],r->c[0].nodes);
 r->ir[0].ino=7;r->cap[0]=1ull<<30;
 CHECK(report_claim_sizes(r->c,r->seq,&r->n,r->ir,r->cap,1,r->sent,&r->nsent,&r->held,&r->nheld)==1);}
/* A landed object of 200 bytes in a pinned entry, as report-stuck finds it, over 100 published bytes. */
static struct dcache_ent *stuck(void){static uint8_t body;efs_client_published_note(7,2,100);
 struct dcache_ent *e=landed(7,0,200);e->data=&body;e->pin_held=1;return e;}
static void dirtied(void){entry(7,0)->dirty=1;}
/* A landed object below the published size in a pinned entry, an older PUT of the chunk still in flight. */
/* K403: a stalled entry holds its pending error's record (write.c: the add when stalled is first set), so a fixture that
 * stalls an entry adds that record too. */
static struct dcache_ent *stall_entry(struct dcache_ent *e,int on){if(on&&!e->stalled)wb_error_record_add(e->ino);e->stalled=on;return e;}
static struct dcache_ent *kept(void){static uint8_t body;efs_client_published_note(7,2,CS+100);
 struct dcache_ent *e=landed(7,0,CS);e->data=&body;e->pin_held=1;e->snapshots=1;return e;}
/* Run beside the walk: the forced unmount's discard, a byte given up, this mount's truncate to it. */
static void beside_discard(void){efs_dcache_discard_dirty("unit");}
static void beside_note(void){CHECK(efs_client_lost_note(7,CS,2*CS));}
static void beside_truncate(void){efs_client_published_cut(7,CS);}
/* Beside report(): server replies, this mount's truncates and discards, for ThreadSanitizer. */
static void *replies(void *arg){
 for(uint64_t k=1;k<=4000;k++){uint64_t lost;efs_client_published_round();efs_client_published_note(7,k/500,k*64);
  efs_client_published_raise(7,k*32);if(!(k%97))efs_client_published_cut(7,k);efs_client_lost_note(8,k,k+1);
  (void)efs_client_published(7,&lost);}
 return arg;}
static void *discards(void *arg){
 for(int k=0;k<2000;k++){uint32_t s=dcache_slot(7,1);pthread_mutex_lock(dcache_mu(s));
  dcache_find_meta(s,7,1)->dirty=1;pthread_mutex_unlock(dcache_mu(s));efs_dcache_discard_dirty("unit");}
 return arg;}
/* K403 (b) red: a chunk past the first DCACHE_SHARDS indexes, with a PUT in flight, not dirty, and outside the pressure set.
 * dcache_unpublished_from misses it (it scans only those indexes and the pressure set), so the old check clears the
 * lost byte; the walk keeps it until the entry is gone. */
static struct dcache_ent *stray_in_flight(efs_ino_t ino, uint32_t ci, uint32_t n)
{
    uint32_t s = dcache_slot(ino, ci); /* linked without a pressure bit: the case's point */
    struct dcache_ent *e = calloc(1, sizeof(*e));
    assert(e);
    e->ino = ino; e->ci = ci; e->wend = n; e->snapshots = 1; e->snap_seq = 1;
    e->next = g_dcache.e[s].next; g_dcache.e[s].next = e;
    return e;
}

/* K403 (b) order: the lost byte stays while a refused copy at or past it is in flight or dirty, and clears when the
 * last one is gone. Kept dirt below the lost byte is not a refused copy: the walk does not hold the clear for it. */
static void lost_order_cases(void)
{
    begin("order-refused-put-in-flight-stays");
    CHECK(efs_client_lost_note(7, CS, 2 * CS));
    uint64_t lost = efs_client_lost_byte(7);
    struct dcache_ent *e = stray_in_flight(7, 2, CS);     /* a refused PUT at chunk 2, past the lost byte */
    efs_dcache_lost_settle(7);
    CHECK(efs_client_lost_byte(7) == lost);
    e->snapshots = 0;                                      /* the PUT ends */
    efs_dcache_lost_settle(7);
    CHECK(efs_client_lost_byte(7) == UINT64_MAX);

    begin("order-refused-copy-dirty-stays");
    CHECK(efs_client_lost_note(7, CS, 2 * CS));
    e = stray_in_flight(7, 3, CS); e->snapshots = 0; e->dirty = 1;   /* dirty at or past the lost byte */
    efs_dcache_lost_settle(7);
    CHECK(efs_client_lost_byte(7) != UINT64_MAX);
    e->dirty = 0;
    efs_dcache_lost_settle(7);
    CHECK(efs_client_lost_byte(7) == UINT64_MAX);

    begin("walk-not-entered-without-lost-byte");
    {
        unsigned before = g_dcache_ensure_n;
        CHECK(efs_client_lost_byte(9) == UINT64_MAX);
        e = stray_in_flight(9, 2, CS); e->snapshots = 1;             /* a refused copy, but no lost byte */
        efs_dcache_lost_settle(9);
        CHECK(g_dcache_ensure_n == before);                          /* the walk is not entered */
        e->snapshots = 0;
    }

    begin("order-kept-dirt-below-does-not-hold");
    CHECK(efs_client_lost_note(7, CS, 2 * CS));
    e = stray_in_flight(7, 0, CS); e->snapshots = 0; e->dirty = 1;   /* chunk 0 dirty, wholly below the lost byte */
    efs_dcache_lost_settle(7);
    CHECK(efs_client_lost_byte(7) == UINT64_MAX);
}

static void lost_race_case(void);
static void lost_walk_red(void)
{
    const uint64_t cs = CS;
    begin("lost-walk-entry-missed-by-unpublished-from");
    CHECK(efs_client_lost_note(7, CS, 2 * CS));          /* lost byte CS: chunk 1 */
    uint64_t lost = efs_client_lost_byte(7);
    CHECK(lost == CS);
    unsigned before = __atomic_load_n(&cleared, __ATOMIC_RELAXED);
    struct dcache_ent *e = stray_in_flight(7, 80, CS);    /* chunk 80 >= 64 indexes past chunk 1, outside pressure */
    /* the old check: no entry in its scan, so it reports nothing unpublished and the cap would clear */
    CHECK(dcache_unpublished_from(7, lost, 200 * cs, NULL, 0) == UINT64_MAX);
    efs_dcache_lost_settle(7);
    CHECK(efs_client_lost_byte(7) == lost);               /* the walk keeps the cap */
    CHECK(__atomic_load_n(&cleared, __ATOMIC_RELAXED) == before);
    /* the entry ends (its PUT returns): the next event clears the lost byte */
    e->snapshots = 0;
    efs_dcache_lost_settle(7);
    CHECK(efs_client_lost_byte(7) == UINT64_MAX);
    CHECK(__atomic_load_n(&cleared, __ATOMIC_RELAXED) == before + 1);
    lost_order_cases();
    lost_race_case();
}

/* K403 (b) race: a REPORT's remark puts a refused chunk back into the dcache after the dcache scan has passed, and the
 * publication slot is gone before the queue scan. Without the generation check the walk clears; with it, it skips. */
static struct dcache_ent *g_race_e;
static void race_hook(void)
{
    g_scan_hook = NULL;
    g_pub_held_ino = 0;                  /* the REPORT's slot is released ... */
    g_race_e->dirty = 1;                 /* ... and its remark puts the refused chunk back into the dcache */
    lost_scan_moved();                   /* the production remark and release both bump the generation */
}
static void lost_race_case(void)
{
    begin("lost-walk-backward-move-during-scan");
    CHECK(efs_client_lost_note(7, CS, 2 * CS));
    uint64_t lost = efs_client_lost_byte(7);
    CHECK(lost == CS);
    g_race_e = stray_in_flight(7, 5, CS); g_race_e->snapshots = 0;   /* linked in the dcache; the scan below is past it */
    g_race_e->next = NULL;                                           /* out of the table: at the dcache scan it is not there */
    struct dcache_ent *held = g_race_e; (void)held;
    g_pub_held_ino = 7;                                              /* a REPORT holds the file, with the chunk */
    g_scan_hook = race_hook;
    efs_dcache_lost_settle(7);
    CHECK(efs_client_lost_byte(7) == lost);                          /* skipped: the move was seen by the generation */
    g_pub_held_ino = 0;
    g_race_e->dirty = 0;
    efs_dcache_lost_settle(7);
    CHECK(efs_client_lost_byte(7) == UINT64_MAX);                    /* the next event, nothing moved: clears */
}

/* K403: the unresolved record of a give-up whose kept set is empty. report_fault_give_up (EFS_FAULTS only, not sliced)
 * does three things to the registry, at write.c:2999-3001: wb_error_record_add, dcache_identity_abandon, putid_drop_snapshot.
 * They are repeated here in that order, then the drop (report_drop_chunk, kept = 0). The unit reads the inode's unresolved
 * count after each step: a record that ends at 1 with nothing pending is the stuck error (see the page). */
static unsigned inode_unresolved(efs_ino_t ino)
{
    unsigned n = 0;
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *r = wb_error_get(ino, 0);
    if (r) n = (unsigned)r->state.unresolved;
    pthread_mutex_unlock(&g_wb_error_mu);
    return n;
}
static void fault_record_case(int in_flight)
{
    const efs_ino_t ino = in_flight ? 88 : 77; /* a fresh inode: the registry is shared by the cases above */
    begin(in_flight ? "give-up-with-put-in-flight" : "give-up-kept-empty");
    CHECK(efs_client_lost_note(ino, 2 * CS, 3 * CS));        /* the lost byte: chunk 2 */
    struct dcache_ent *e = landed(ino, 2, CS);
    if (in_flight) e->snapshots = 1, e->snap_seq = 1;
    CHECK(inode_unresolved(ino) == 0 && !efs_wb_inode_stalled(ino));
    /* an open description, sampled at open */
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *node = wb_error_get(ino, 1);
    node->descriptions = 1;               /* held by the open description: retire keeps the node */
    uint64_t cursor = node->state.sequence;
    pthread_mutex_unlock(&g_wb_error_mu);
    unsigned peak = 0;
    dcache_identity_abandon(ino, 2, 102, 1);
    putid_drop_snapshot(ino, 2, 102, 1);
    peak = inode_unresolved(ino) > peak ? inode_unresolved(ino) : peak;
    CHECK(inode_unresolved(ino) == 1);
    CHECK(efs_wb_inode_stalled(ino));     /* the window: write() into the lost chunk is gated until the copy is gone */
    if (in_flight) {
        /* the PUT is still in flight: its end calls dcache_given_up_drop twice, once with the snapshot up (no record of its own), then at the drop */
        dcache_given_up_drop(ino, 2, 102, 1);
        CHECK(inode_unresolved(ino) == 1 && efs_wb_inode_stalled(ino));
        e->snapshots = 0;
        dcache_given_up_drop(ino, 2, 102, 1);   /* the drop: resolves the one the give-up added */
        peak = inode_unresolved(ino) > peak ? inode_unresolved(ino) : peak;
        CHECK(inode_unresolved(ino) == 0 && !efs_wb_inode_stalled(ino));
    } else {
        uint32_t chunks = 0, kept = 0; uint64_t bytes = 0;
        (void)report_drop_chunk(ino, 2, 0, &chunks, &bytes, &kept);   /* the drop with kept = 0 */
        CHECK(kept == 0);
        CHECK(inode_unresolved(ino) == 0 && !efs_wb_inode_stalled(ino));
    }
    CHECK(peak == 1);                     /* 0 -> 1 -> 0, never 2 */
    pthread_mutex_lock(&g_wb_error_mu);
    CHECK(efs_wb_error_sync(&node->state, &cursor, 0) == 1);   /* the description's one EIO */
    CHECK(efs_wb_error_sync(&node->state, &cursor, 0) == 0);   /* then 0 */
    pthread_mutex_unlock(&g_wb_error_mu);
    printf("K403 fault-record %s: unresolved after the drop = %u\n", in_flight ? "in-flight" : "kept-empty", inode_unresolved(ino));
}

int main(void){
 (void)dcache_owed_mark; (void)dcache_owed_clear_locked; /* reached through the drop and the retire paths, not sliced here */
 for(int i=0;i<64;i++)pthread_mutex_init(&g_epoch_mu[i],NULL);
 for(uint32_t i=0;i<DCACHE_SHARDS;i++)pthread_mutex_init(&g_dcache.shard[i],NULL);
 struct round r={0};const uint32_t high[2]={1,2},one[1]={1},ends[2]={0,2},both[2]={0,1};
 /* A new file: chunk 0 not stored, chunks 1 and 2 landed. A second mount, or any reader after a killed writer,
  * must never see a size past byte 0. Dirty, first PUT in flight, or landed but not in this REPORT: the same. */
 for(int state=0;state<3;state++){
  begin(state==0?"extension-dirty":state==1?"extension-in-flight":"extension-not-carried");
  if(state==0)dirty(7,0,CS);else if(state==1)flying(7,0,CS);else landed(7,0,CS);
  landed(7,1,CS);landed(7,2,CS);report(&r,high,2);
  CHECK(r.ir[0].size==0&&!carries(&r,1)&&!carries(&r,2)&&!unit(&r,1)&&!unit(&r,2)&&r.nheld==2);
  CHECK(r.n==1&&r.c[0].ino==9&&r.nsent==1&&r.sent[0].ino==9); /* only the other file's go */
 }
 /* The shape of the ior runs: a stored chunk, a lost one, a stored one. */
 begin("middle");landed(7,0,CS);dirty(7,1,CS);landed(7,2,CS);report(&r,ends,2);
 CHECK(r.ir[0].size==CS&&carries(&r,0)&&unit(&r,0)&&!carries(&r,2)&&!unit(&r,2)&&r.nheld==1&&r.held[0].ci==2);
 /* A cut beyond the first probed chunks is found by the table walk. */
 const uint32_t far[2]={3,40};
 begin("walk");efs_client_published_note(7,0,3*CS);landed(7,3,CS);dirty(7,20,CS);landed(7,40,CS);report(&r,far,2);
 CHECK(r.ir[0].size==4*CS&&carries(&r,3)&&!carries(&r,40));
 /* Chunk 1 landed with 100 bytes and 4096 were written: the landed object goes and the size stops at its end,
  * whether the rest is still dirty or its PUT is in flight. */
 for(int fly=0;fly<2;fly++){
  begin(fly?"short-landing-in-flight":"short-landing");landed(7,0,CS);
  {struct dcache_ent *e=landed(7,1,100);e->wend=4096;if(fly){e->snapshots=1;e->snap_seq=2;}else e->dirty=1;}
  report(&r,both,2);CHECK(r.ir[0].size==CS+100&&carries(&r,0)&&carries(&r,1)&&!r.nheld);
 }
 /* An applied chunk is no cut, whatever lies above it. */
 begin("applied");{struct dcache_ent *e=landed(7,0,CS);e->committed_object=e->object_gen;e->committed_seq=e->object_seq;
  e->wend=0;}landed(7,1,CS);efs_client_published_round();efs_client_published_raise(7,CS);report(&r,one,1);CHECK(r.ir[0].size==2*CS&&!r.nheld);
 /* Below the published size (an overwrite, or a hole): nothing is held. */
 begin("below-published");efs_client_published_note(7,0,4*CS);dirty(7,0,CS);landed(7,1,CS);landed(7,2,CS);
 report(&r,high,2);CHECK(carries(&r,1)&&carries(&r,2)&&!r.nheld&&r.ir[0].size==3*CS);
 /* A unit is held whole: chunks 0..2 are one, the cut is in chunk 2's span. */
 const uint32_t three[2]={0,2};
 begin("unit");landed(7,0,CS);dirty(7,1,CS);landed(7,2,CS);joined=1;report(&r,three,2);joined=0;
 CHECK(r.nheld==2&&!carries(&r,0)&&r.ir[0].size==0);
 /* K171: a round that holds records past a byte not yet stored asks its REPORT's gate to refuse new writes past the
  * published size. Not for a round that holds nothing, nor for a given-up byte, which no round passes. */
 {struct unit_gate g={.ino=7};t_unit_gate=&g;
  begin("gate-nothing-held");landed(7,0,CS);dirty(7,1,CS);report(&r,(const uint32_t[]){0},1);CHECK(!r.nheld&&!g.cut);
  begin("gate-held");landed(7,0,CS);dirty(7,1,CS);landed(7,2,CS);report(&r,ends,2);
  CHECK(r.nheld==1&&g.cut&&g.floor==0&&r.ir[0].size==CS);
  begin("gate-floor-published");g.cut=0;efs_client_published_note(7,0,CS);dirty(7,1,CS);landed(7,2,CS);
  report(&r,(const uint32_t[]){2},1);CHECK(r.nheld==1&&g.cut&&g.floor==CS);
  begin("gate-lost-byte");g.cut=0;dirty(7,0,CS);landed(7,1,CS);efs_dcache_discard_dirty("unit");
  report(&r,one,1);CHECK(r.nheld&&!g.cut);
  efs_client_published_cut(7,0);t_unit_gate=NULL;}
 /* This client's own truncate still lowers the claim. */
 begin("truncate");landed(7,0,CS);landed(7,1,CS);memset(&r.cap,0,sizeof(r.cap));
 {const uint32_t two[2]={0,1};report(&r,two,2);CHECK(r.ir[0].size==2*CS);
  r.cap[0]=50;uint32_t files=report_claim_sizes(r.c,r.seq,&r.n,r.ir,r.cap,2,r.sent,&r.nsent,&r.held,&r.nheld);
  CHECK(files==2&&r.ir[0].size==50);}
 /* The forced unmount gives chunk 0 up, then reports once more: still nothing past byte 0. */
 begin("discard");dirty(7,0,CS);landed(7,1,CS);landed(7,2,CS);
 efs_dcache_discard_dirty("unit");CHECK(!entry(7,0)->dirty);memset(&r.cap,0,sizeof(r.cap));
 report(&r,high,2);CHECK(r.ir[0].size==0&&r.nheld==3&&gone(&r)==3); /* 1, 2 and the byte's own chunk */
 report(&r,high,2);CHECK(r.ir[0].size==0); /* and it stays so */
 efs_client_published_cut(7,0);CHECK(cleared);report(&r,high,2);CHECK(r.ir[0].size==3*CS); /* truncated away: no longer lost */
 /* The part of a chunk that landed before the lost rewrite still counts. */
 begin("discard-short");{struct dcache_ent *e=landed(7,0,100);e->wend=4096;e->dirty=1;}landed(7,1,CS);
 efs_dcache_discard_dirty("unit");report(&r,both,2);CHECK(r.ir[0].size==100&&carries(&r,0)&&!carries(&r,1));
 /* its chunk, still to be published, keeps its entry and is marked again; only what lies past the byte is discarded */
 {uint64_t before=efs_dcache_discards();
  CHECK(r.nheld==2&&gone(&r)==2&&remark(&r)==1&&entry(7,0)&&!entry(7,1)&&marks==1&&losses==1&&putids==1&&forgot==1);
  /* K217: this discard moves the count too, before the image goes */
  CHECK(efs_dcache_discards()==before+1&&at_drop==before&&at_invalid==before+1);}
 /* A given-up overwrite below the published size changes nothing. */
 begin("discard-below");efs_client_published_note(7,0,4*CS);dirty(7,0,CS);landed(7,1,CS);landed(7,2,CS);
 efs_dcache_discard_dirty("unit");report(&r,high,2);CHECK(r.ir[0].size==3*CS&&!r.nheld);
 /* A record given up with a writeback error (report-stuck, report-span-lost): its bytes are published by nobody, so
  * the claim stops before them, in every later round, until a truncate takes them away. */
 begin("abandoned");landed(7,0,CS);landed(7,1,CS);landed(7,2,CS);dcache_identity_abandon(7,0,100,1);
 entry(7,1)->snapshots=1; /* a PUT of chunk 1 is in flight: it publishes nothing either */
 CHECK(given_up==1);memset(&r.cap,0,sizeof(r.cap));report(&r,high,2);
 CHECK(r.ir[0].size==0&&!carries(&r,1)&&!carries(&r,2)&&r.nheld==3&&gone(&r)==3);
 /* discarded, but for the chunk whose PUT is in flight: that one is marked again and goes once the PUT ended */
 CHECK(remark(&r)==1&&marks==1&&!entry(7,0)&&entry(7,1)&&!entry(7,2));
 entry(7,1)->snapshots=0;report(&r,one,1);
 /* nothing is held for a later REPORT, no entry of the three stays cached, the loss is told for each */
 CHECK(!remark(&r)&&!entry(7,1)&&entry(9,0)&&marks==1);
 CHECK(losses==3&&putids==4&&forgot==4&&invalid==4&&reopened==2);
 CHECK(!remark(&r)&&losses==3); /* marked again by a later round: nothing left to lose */
 /* A truncate that removes the byte before the discard: the records are marked again and nothing is discarded. */
 begin("abandoned-truncated");landed(7,0,CS);landed(7,1,CS);landed(7,2,CS);dcache_identity_abandon(7,0,100,1);
 report(&r,high,2);efs_client_published_cut(7,0);CHECK(remark(&r)==3&&marks==3&&entry(7,1)&&entry(7,2)&&losses==1);
 report(&r,high,2);CHECK(r.ir[0].size==3*CS&&!r.nheld);
 /* A write() over chunks 1 and 2 past the published size, its upper chunk given up: both are discarded and the claim
  * stops where the write() began. Another mount sees none of it. */
 begin("unit-past");efs_client_published_note(7,0,CS);landed(7,1,CS);landed(7,2,CS);span(1,2);
 discarded=0;dcache_identity_abandon(7,2,102,1);CHECK(efs_client_lost_byte(7)==CS&&given_up==1&&!discarded);
 {const uint32_t c[1]={1};shaped(&r,c,1);}
 CHECK(r.ir[0].size<=CS&&!carries(&r,1)&&!nus&&dead(&r)==2);
 CHECK(!remark(&r)&&!cached(7)&&losses==2&&forgot>=2&&reopened&&!spans()&&!g_unit_dead&&!marks);
 /* The unit straddles the published size: chunk 1 is stored and overwritten, chunk 2 is new and given up. Chunk 1's
  * new bytes are discarded too (every mount keeps reading the old ones), chunk 2 stays absent, the size stays. */
 begin("unit-straddle");efs_client_published_note(7,0,2*CS);landed(7,1,CS);landed(7,2,CS);span(1,2);
 dcache_identity_abandon(7,2,102,1);CHECK(efs_client_lost_byte(7)==2*CS&&given_up==1);
 {const uint32_t c[1]={1};shaped(&r,c,1);}
 CHECK(r.ir[0].size<=2*CS&&!carries(&r,1)&&!nus&&dead(&r)==2);
 CHECK(!remark(&r)&&!cached(7)&&losses==2&&forgot>=2&&reopened&&!spans()&&!g_unit_dead&&pub()==2*CS);
 /* The same with the lower chunk given up: the byte is the published size all the same. */
 begin("unit-straddle-low");efs_client_published_note(7,0,2*CS);landed(7,1,CS);landed(7,2,CS);span(1,2);
 dcache_identity_abandon(7,1,101,1);CHECK(efs_client_lost_byte(7)==2*CS&&given_up==1);
 {const uint32_t c[1]={2};shaped(&r,c,1);}CHECK(!carries(&r,2)&&!remark(&r)&&!cached(7)&&losses==2);
 /* Wholly below the published size: both are discarded, no byte is recorded, nothing counts as one a truncate ends, and
  * the file's other records go on. The row of each member is forgotten and asked for again, cached (chunk 1) or not
  * (chunk 2). */
 begin("unit-below");efs_client_published_note(7,0,4*CS);landed(7,1,CS);landed(7,3,CS);span(1,2);
 discarded=0;dcache_identity_abandon(7,1,101,1);CHECK(efs_client_lost_byte(7)==UINT64_MAX&&!given_up&&discarded==0); /* D128: the copy goes at the next claim, not here */
 {const uint32_t c[1]={3};shaped(&r,c,1);}
 CHECK(r.ir[0].size==4*CS&&carries(&r,3)&&dead(&r)==2);
 CHECK(!remark(&r)&&cached(7)==1&&entry(7,3)&&forgot==2&&reopened==1&&!spans()&&!g_unit_dead&&losses==1);
 /* Its bound: the claim alone discards nothing, so after a REPORT that fails (no report_units_remark) both members are
  * still cached. The next REPORT claims again and, applied, discards them. */
 begin("unit-below-report-fails");efs_client_published_note(7,0,4*CS);landed(7,1,CS);landed(7,2,CS);span(1,2);
 dcache_identity_abandon(7,1,101,1);
 {const uint32_t c[1]={2};shaped(&r,c,1);CHECK(dead(&r)==2&&cached(7)==2&&!forgot&&!reopened);
  shaped(&r,c,1);CHECK(dead(&r)==2&&cached(7)==2&&!forgot);
  CHECK(!remark(&r)&&!cached(7)&&forgot==2&&reopened==1&&!spans());}
 /* K217: a unit's member is K201's to discard; its pin and its pending error stay until then. */
 begin("unit-below-stalled");efs_client_published_note(7,0,4*CS);
 {struct dcache_ent *e=landed(7,1,CS);static uint8_t body;e->data=&body;e->pin_held=1;stall_entry(e,1);}span(1,2);
 dcache_identity_abandon(7,1,101,1);
 CHECK(entry(7,1)&&entry(7,1)->stalled&&entry(7,1)->pin_held&&!resolved&&!reopened&&!invalid);
 /* D128: the latch stays up while the dead copy is cached. The next REPORT claim cuts the dead member; its remark (the REPORT
  * applied) drops the copy and ends its stalled error (report_units_remark -> report_drop_chunk). */
 {const uint32_t c[1]={1};shaped(&r,c,1);CHECK(entry(7,1)&&!resolved);CHECK(!remark(&r)&&!entry(7,1)&&resolved==2&&reopened);}
 /* A dead unit merged with a later write()'s: units 1-2 and 2-3 became 1-3. All three go, each with the writeback error
  * its writer's fsync() reports; the separate unit 5-6 is published. */
 begin("unit-merged");efs_client_published_note(7,0,8*CS);for(uint32_t ci=1;ci<=6;ci++)if(ci!=4)landed(7,ci,CS);
 span(1,3);span(5,6);dcache_identity_abandon(7,1,101,1);
 {const uint32_t c[4]={2,3,5,6};shaped(&r,c,4);}
 CHECK(!carries(&r,2)&&!carries(&r,3)&&carries(&r,5)&&carries(&r,6)&&nus==1&&us[0].lo==5&&dead(&r)==3);
 CHECK(!remark(&r)&&cached(7)==2&&entry(7,5)&&entry(7,6)&&losses==3&&spans()==1);
 /* A write() still copying when its chunk was given up elsewhere: the unit that holds the lost byte's chunk is dead,
  * its records leave, and it is retired once its writer left. */
 begin("unit-copying");efs_client_published_note(7,0,CS);landed(7,1,CS);landed(7,2,CS);
 dcache_identity_abandon(7,1,101,1);CHECK(efs_client_lost_byte(7)==CS);span(1,2)->writers=1;
 {const uint32_t c[1]={2};shaped(&r,c,1);}CHECK(!carries(&r,2)&&dead(&r)==2&&!remark(&r)&&!cached(7)&&spans()==1);
 unit_find(7,0)->span[0].writers=0;report_units_remark(&(struct report_held){7,1,2},1);CHECK(!spans()&&!g_unit_dead);
 /* A dead unit that no record of this REPORT names is neither retired by the shape nor forgotten. */
 begin("unit-unnamed");efs_client_published_note(7,0,8*CS);landed(7,1,CS);landed(7,5,CS);span(1,2);
 dcache_identity_abandon(7,1,101,1);{const uint32_t c[1]={5};shape(&r,c,1);}CHECK(spans()==1);
 claim(&r);CHECK(dead(&r)==2&&carries(&r,5)&&!remark(&r)&&!spans()&&!g_unit_dead&&!entry(7,1));
 /* Given up after the shape framed the unit: the records leave all the same, and the success of this REPORT does not
  * retire it. */
 begin("unit-after-shape");efs_client_published_note(7,0,CS);landed(7,1,CS);landed(7,2,CS);span(1,2);
 {const uint32_t c[2]={1,2};shape(&r,c,2);}CHECK(nus==1);dcache_identity_abandon(7,1,101,1);
 claim(&r);CHECK(!carries(&r,1)&&!carries(&r,2)&&r.n==1&&dead(&r)==2);
 report_units_published(us,nus);CHECK(spans()==1&&!remark(&r)&&!spans()&&!g_unit_dead&&!cached(7));
 /* A PUT of the lower chunk is in flight while the unit is discarded, and ftruncate() to the byte clears the loss
  * before it lands: the chunk still goes, it is never published, and one more writeback error says so. */
 begin("unit-flying-truncate");efs_client_published_note(7,0,2*CS);landed(7,1,CS);landed(7,2,CS);span(1,2);
 entry(7,1)->snapshots=1;dcache_identity_abandon(7,2,102,1);shaped(&r,NULL,0);
 CHECK(g_unit_dead==1&&dead(&r)==2&&remark(&r)==1&&marks==1&&entry(7,1)&&!entry(7,2)&&spans()==1&&losses==1);
 efs_client_published_cut(7,2*CS);CHECK(cleared&&efs_client_lost_byte(7)==UINT64_MAX);
 entry(7,1)->snapshots=0;{const uint32_t c[1]={1};shaped(&r,c,1);}
 CHECK(!carries(&r,1)&&!remark(&r)&&!entry(7,1)&&!spans()&&!g_unit_dead&&losses==2);
 /* The forced unmount gives up one chunk of a unit: the unit goes from its first byte, past the published size ... */
 begin("unit-unmount");efs_client_published_note(7,0,CS);landed(7,1,CS);dirty(7,2,CS);span(1,2);
 efs_dcache_discard_dirty("unit");CHECK(efs_client_lost_byte(7)==CS);
 {const uint32_t c[1]={1};shaped(&r,c,1);}CHECK(!carries(&r,1)&&r.ir[0].size<=CS&&!remark(&r)&&!cached(7)&&!spans()&&!g_unit_dead);
 /* ... and when the dirty chunk lies below it and a landed one past it, the byte is the published size. */
 begin("unit-unmount-straddle");efs_client_published_note(7,0,2*CS);dirty(7,1,CS);landed(7,2,CS);span(1,2);
 efs_dcache_discard_dirty("unit");CHECK(efs_client_lost_byte(7)==2*CS);
 {const uint32_t c[1]={2};shaped(&r,c,1);}CHECK(!carries(&r,2)&&!remark(&r)&&!cached(7));
 /* Behind an accepted byte that is not stored yet, below the given-up one, the records wait: nothing is discarded. */
 begin("abandoned-behind-unstored");dirty(7,0,CS);landed(7,1,CS);landed(7,2,CS);dcache_identity_abandon(7,1,101,1);
 {const uint32_t two[1]={2};report(&r,two,1);CHECK(r.ir[0].size==0&&r.nheld==1&&!gone(&r)&&remark(&r)==1&&entry(7,2));}
 /* An append's own entry is left and marked again; a stalled one is discarded and its pending error ends there. */
 begin("abandoned-owned");landed(7,0,CS);landed(7,1,CS);landed(7,2,CS);entry(7,1)->writer=&g_dcache;
 stall_entry(entry(7,2),1);dcache_identity_abandon(7,0,100,1);report(&r,high,2);
 CHECK(remark(&r)==1&&marks==1&&entry(7,1)&&resolved==2);
 /* Without the memory to record a given-up byte every claim stops at the published size, and nothing is discarded. */
 begin("byte-not-recorded");landed(7,1,CS);landed(7,2,CS);efs_client_published_note(9,1,4096);
 g_lost_byte_dropped=1;report(&r,high,2);g_lost_byte_dropped=0;
 CHECK(r.ir[0].size==0&&r.nheld==2&&!gone(&r)&&remark(&r)==2&&entry(7,1)&&entry(7,2));
 /* A record given up with no cache entry left: its whole chunk counts as lost. */
 begin("abandoned-no-entry");landed(7,1,CS);landed(7,2,CS);dcache_identity_abandon(7,0,100,1);
 CHECK(given_up==1&&efs_client_lost_byte(7)==0);
 /* Chunks past the byte that no REPORT carried (written one by one, not put yet; one with its first PUT in flight)
  * are discarded with the carried ones: afterwards the file has one cached entry left, the one in flight. A clean copy
  * with nothing written stays, and so does another file's entry. */
 begin("uncarried");efs_client_published_note(7,0,CS);
 {struct dcache_ent *e=landed(7,0,CS);e->committed_object=e->object_gen;e->committed_seq=e->object_seq;}
 landed(7,1,CS);landed(7,2,CS);dirty(7,3,CS);dirty(7,70,CS);flying(7,6,CS);add(7,4,0);dirty(9,5,CS);
 dcache_identity_abandon(7,1,101,1);{const uint32_t two[1]={2};report(&r,two,1);}CHECK(cached(7)==7&&r.nheld==2);
 CHECK(!remark(&r)&&cached(7)==3&&entry(7,0)&&entry(7,6)&&entry(7,4)&&entry(9,5)&&!marks&&losses==4);
 /* A loss that records no byte (an overwrite below the published size) is not one a truncate ends. */
 begin("given-up-below");efs_client_published_note(7,0,CS);landed(7,0,CS);landed(7,1,CS);
 dcache_identity_abandon(7,0,100,1);CHECK(!given_up);dcache_identity_abandon(7,1,101,1);CHECK(given_up==1);
 dcache_identity_abandon(7,9,1,1);CHECK(given_up==2);
 /* Newer bytes of the chunk still to be published carry it: no loss is noted, and the size follows them. */
 begin("abandoned-newer");{struct dcache_ent *e=landed(7,0,CS);e->dirty=1;landed(7,1,CS);landed(7,2,CS);
  dcache_identity_abandon(7,0,100,1);memset(&r.cap,0,sizeof(r.cap));report(&r,high,2);CHECK(r.ir[0].size<=CS&&r.nheld==2);
  e->dirty=0;report(&r,high,2);CHECK(r.ir[0].size==3*CS&&!r.nheld&&efs_client_lost_byte(7)==UINT64_MAX&&!given_up);}
 /* The newer bytes are given up too: now nothing publishes the chunk, and it is the lost one. */
 begin("abandoned-newer-too");{struct dcache_ent *e=landed(7,0,CS);e->dirty=1;landed(7,1,CS);landed(7,2,CS);
  dcache_identity_abandon(7,0,100,1);e->dirty=0;e->object_gen=200;e->object_seq=e->snap_seq=2;
  dcache_identity_abandon(7,0,200,2);memset(&r.cap,0,sizeof(r.cap));report(&r,high,2);
  CHECK(r.ir[0].size==0&&gone(&r)==3&&given_up==1&&!remark(&r)&&!entry(7,0)&&!entry(7,2));}
 /* The same while only the newer snapshot's PUT is in flight. */
 begin("abandoned-newer-flying");{struct dcache_ent *e=landed(7,0,CS);e->snapshots=1;e->snap_seq=2;landed(7,1,CS);
  landed(7,2,CS);dcache_identity_abandon(7,0,100,1);e->snapshots=0;memset(&r.cap,0,sizeof(r.cap));report(&r,high,2);
  CHECK(r.ir[0].size==3*CS&&!r.nheld);}
 /* Given up below the published size, or not the object the chunk has now: nothing changes. */
 begin("abandoned-below");efs_client_published_note(7,0,4*CS);landed(7,0,CS);landed(7,1,CS);landed(7,2,CS);
 dcache_identity_abandon(7,0,100,1);memset(&r.cap,0,sizeof(r.cap));report(&r,high,2);CHECK(r.ir[0].size==3*CS&&!r.nheld);
 begin("abandoned-other");landed(7,0,CS);dcache_identity_abandon(7,0,100,2);
 {uint64_t lost;(void)efs_client_published(7,&lost);CHECK(entry(7,0)->committed_object!=100&&lost==UINT64_MAX);}
 /* More records than the stack holds, out of order, another file's between them: each landed chunk still counts as
  * carried, found by chunk, and the one the REPORT does not carry is the cut. */
 begin("many");{static struct efs_chunk_rec many[200];static uint64_t seqs[200];uint32_t nsent=0;
  struct efs_ino_size_rec two[2];uint64_t cap[2];struct report_held *held=NULL;
  for(uint32_t ci=0;ci<100;ci++)landed(7,ci,CS);
  for(int gone=0;gone<2;gone++){uint32_t n=0,nheld=0;
   for(uint32_t i=100;i--;){many[n].ino=9;many[n++].chunk_index=i;
    many[n].ino=7;many[n].chunk_index=i;many[n++].chunk_generation=100+i;}
   if(gone)many[2*(99-90)+1].chunk_generation=0;
   two[0].ino=9;two[1].ino=7;cap[0]=cap[1]=100*CS;
   CHECK(report_cut_files(many,seqs,&n,two,cap,2,NULL,&nsent,&held,&nheld)==2);
   CHECK(two[0].size==UINT64_MAX&&two[1].size==(gone?90*CS:UINT64_MAX)); /* each file's cut, for its claim */
   CHECK(nheld==(gone?10u:0u)&&n==200-nheld);}
  free(held);}
 /* The published size: an applied claim raises it, a newer content epoch replaces it, an older reply is ignored. */
 begin("published");efs_client_published_note(8,1,500);efs_client_published_note(8,1,200);
 {uint64_t lost;CHECK(efs_client_published(8,&lost)==500&&lost==UINT64_MAX);
  efs_client_published_note(8,2,100);CHECK(efs_client_published(8,&lost)==100);
  efs_client_published_note(8,1,900);CHECK(efs_client_published(8,&lost)==100);
  efs_client_published_round();efs_client_published_raise(8,300);CHECK(efs_client_published(8,&lost)==300&&pub()==0);}
 /* A claim chosen before the file was cut (this mount's truncate, or a newer epoch seen) raises nothing; the cut of
  * another file does not matter. */
 begin("raise-after-truncate");efs_client_published_round();efs_client_published_cut(7,10);
 efs_client_published_raise(7,5*CS);CHECK(pub()==10);
 efs_client_published_round();efs_client_published_note(7,1,20);efs_client_published_raise(7,5*CS);CHECK(pub()==20);
 efs_client_published_round();efs_client_published_cut(9,0);efs_client_published_raise(7,CS);CHECK(pub()==CS);
 /* An owed O_APPEND end passes the cut no more than the claim does, and is still owed afterwards. */
 begin("owed-past-cut");efs_client_append_reserved(7,1);
 {uint64_t ep;report_owed_claim(7,5*CS,&ep);report_owed_keep(7);}
 landed(7,0,CS);dirty(7,1,CS);{const uint32_t zero[1]={0};report(&r,zero,1);}
 CHECK(r.ir[0].size==CS&&r.ir[0].owed_end==CS&&r.ir[0].owed_epoch==1);
 begin("owed-cut-at-0");efs_client_append_reserved(7,2);
 {uint64_t ep;report_owed_claim(7,5*CS,&ep);report_owed_keep(7);}
 dirty(7,0,CS);landed(7,1,CS);report(&r,one,1);
 CHECK(r.ir[0].size==0&&r.ir[0].owed_end==0&&r.ir[0].owed_epoch==0);
 entry(7,0)->dirty=0;entry(7,0)->wend=0;report(&r,one,1);CHECK(r.ir[0].owed_end==5*CS&&r.ir[0].owed_epoch==2);
 /* The stored end is that of the object the chunk has now: written to 100 and put; to 4096 and snapshot; to 8192 and
  * snapshot; then the PUT of the middle one lands. The claim covers what its object holds and nothing past it, and the
  * forced unmount, with newer bytes still dirty, notes its byte at the same place. */
 begin("stored-end");{struct dcache_ent *e=add(7,0,100);uint64_t first=dcache_seq_next(e);
  landed_end(e,100,first,100);CHECK(e->stored_end==100);
  e->wend=4096;uint64_t second=dcache_seq_next(e);e->snapshots=1;
  e->wend=8192;uint64_t third=dcache_seq_next(e);e->snapshots=2;
  landed_end(e,101,second,4096);e->snapshots=1;CHECK(e->stored_end==4096);
  {const uint32_t zero[1]={0};report(&r,zero,1);CHECK(carries(&r,0)&&r.ir[0].size==4096&&!r.nheld);}
  e->dirty=1;efs_dcache_discard_dirty("unit");CHECK(efs_client_lost_byte(7)==4096);
  landed_end(e,102,third,8192);CHECK(e->stored_end==8192&&e->object_gen==102);
  /* and the older PUT of the two, landing after it, changes neither */
  e->snapshots=1;landed_end(e,101,second,4096);CHECK(e->stored_end==8192&&e->object_gen==102&&e->object_seq==third);}
 /* A unit formed after chunk 2 was given up, around it: it is lost from its first byte, so a truncate between that and
  * the old byte ends nothing. */
 begin("unit-formed-after");landed(7,1,CS);landed(7,2,CS);dcache_identity_abandon(7,2,102,1);
 CHECK(efs_client_lost_byte(7)==2*CS);span(1,2);{const uint32_t c[1]={1};shaped(&r,c,1);}
 CHECK(!carries(&r,1)&&dead(&r)==2&&efs_client_lost_byte(7)==CS);
 cleared=0;efs_client_published_cut(7,CS+1);CHECK(!cleared&&efs_client_lost_byte(7)==CS);
 efs_client_published_cut(7,CS);CHECK(cleared&&efs_client_lost_byte(7)==UINT64_MAX);
 /* Without memory to mark a dead unit's members, what was already held of them stays held. */
 begin("unit-no-memory");landed(7,1,CS);landed(7,2,CS);span(1,2)->dead=1;g_unit_dead=1;
 free(r.held);memset(&r,0,sizeof(r));r.ir[0].ino=7;r.held=calloc(2,sizeof(*r.held));assert(r.held);
 r.held[0]=(struct report_held){7,1,0};r.held[1]=(struct report_held){9,3,0};r.nheld=2;
 no_memory=1;report_cut_units(r.c,r.seq,&r.n,r.ir,1,&r.held,&r.nheld);no_memory=0;
 CHECK(r.nheld==2&&r.held[0].ino==7&&r.held[0].ci==1&&r.held[1].ino==9);
 report_cut_units(r.c,r.seq,&r.n,r.ir,1,&r.held,&r.nheld);
 CHECK(r.nheld==3&&r.held[0].ino==9&&dead(&r)==2);
 /* A held unit that reaches below the byte: its lower member, landed and not published, is marked again. */
 begin("held-below-byte");landed(7,0,CS)->pin_held=1;landed(7,2,CS);CHECK(efs_client_lost_note(7,2*CS,3*CS));
 joined=1;report(&r,ends,2);joined=0;CHECK(!carries(&r,0)&&gone(&r)==3);
 CHECK(remark(&r)==1&&marks==1&&entry(7,0)&&!entry(7,2));
 /* Epoch 2 from here: an earlier case raised the file's, and a note of an older epoch says nothing. */
 /* K403 open: losses==2 here is the give-up's own loss (identity_abandon) plus the REPORT drop's take-back loss for the
  * same bytes (write.c shared take-back, wend). Red until the ruling on whether a drop of an owed chunk records again. */
 /* report-stuck gives a chunk up while its body is cached, so the entry stays pinned. A published size inside the chunk
  * puts the lost byte there, and the chunk is not past it: it is still discarded by that REPORT, and marked no more.
  * Stalled too. With an older PUT of it in flight it is asked for again until that PUT ended. */
 for(int k=0;k<3;k++){begin(k==0?"pinned-byte":k==1?"pinned-byte-stalled":"pinned-byte-held");
  efs_client_published_note(7,2,100);
  {struct dcache_ent *e=landed(7,0,200);static uint8_t body;e->data=&body;e->wend=200;e->pin_held=1;stall_entry(e,k==1);e->snapshots=k==2;}
  dcache_identity_abandon(7,0,100,1);CHECK(efs_client_lost_byte(7)==100);
  report(&r,NULL,0);CHECK(!r.ir[0].size&&r.nheld==1&&gone(&r)==1);
  if(k==2){CHECK(remark(&r)==1&&marks==1&&entry(7,0)&&losses==1);entry(7,0)->snapshots=0;marks=0;report(&r,NULL,0);}
  CHECK(!remark(&r)&&!marks&&!entry(7,0)&&losses==1&&resolved==(unsigned)(1+(k==1))&&forgot==1&&reopened);}
 /* K217: one given up wholly below the published size has no byte to its name, so no later REPORT discards it: its
  * cached copies go at the give-up. The identity first, then the entry, the count, the image and the row's age. */
 begin("pinned-below");efs_client_published_note(7,2,CS+100);
 {uint64_t before=efs_dcache_discards();struct dcache_ent *e=landed(7,0,CS);static uint8_t body;e->data=&body;e->wend=CS;e->pin_held=1;
  dcache_identity_abandon(7,0,100,1);
  CHECK(!entry(7,0)&&snapdrops==1&&invalid==1&&reopened==1&&!forgot&&resolved==1&&given_up==0);
  CHECK(at_drop==before&&at_invalid==before+1&&snaps_at_open==1&&invalid_at_open==1);}
 CHECK(efs_client_lost_byte(7)==UINT64_MAX);
 landed(7,2,CS);CHECK(efs_client_lost_note(7,2*CS,3*CS));report(&r,NULL,0);
 CHECK(!remark(&r)&&!marks&&!entry(7,0)&&!entry(7,2));
 /* Marked dirty nevertheless, no object is named for it and, with nothing to publish, it is not marked again. */
 for(int k=0;k<2;k++){filled(&r);CHECK(!r.n&&!marks&&!remark(&r)&&!entry(7,0));}
 /* The same with a byte already lost higher up, and for a stalled entry, whose own error ends with it. */
 for(int k=0;k<2;k++){begin(k?"below-dropped-stalled":"below-dropped-beside-loss");efs_client_published_note(7,2,CS+100);
  CHECK(efs_client_lost_note(7,2*CS,3*CS));{struct dcache_ent *e=landed(7,0,CS);static uint8_t body;e->data=&body;e->pin_held=1;stall_entry(e,k);}
  dcache_identity_abandon(7,0,100,1);
  CHECK(!entry(7,0)&&efs_client_lost_byte(7)==2*CS&&!given_up&&resolved==(unsigned)(k+1)&&reopened==1);}
 /* Nothing newer is the condition: dirty, an older PUT in flight, a writer's entry, or another object keeps it all. */
 for(int k=0;k<4;k++){const char *n[4]={"below-kept-dirty","below-kept-flying","below-kept-owned","below-kept-newer"};
  begin(n[k]);efs_client_published_note(7,2,CS+100);
  {struct dcache_ent *e=landed(7,0,CS);static uint8_t body;e->data=&body;e->pin_held=1;e->dirty=k==0;e->snapshots=k==1;
   e->writer=k==2?&g_dcache:NULL;if(k==3){e->object_gen=200;e->object_seq=e->snap_seq=2;}}
  dcache_identity_abandon(7,0,100,1);
  /* No lost byte: all dirt present at the give-up is refused (D86, D128), so the dirty copy drops and ends its error;
   * the clean-but-in-flight, owned and newer cases keep. The lost-byte case below keeps the part below the byte. */
  if(k==0)CHECK((!entry(7,0)||!entry(7,0)->pin_held)&&invalid==1&&reopened==1&&snapdrops==1); /* pin released: the drop (data is the harness buffer) */
  else CHECK(entry(7,0)&&entry(7,0)->data&&entry(7,0)->pin_held&&!invalid&&!reopened&&!snapdrops&&resolved==(unsigned)(k==3));
  if(k==2&&entry(7,0))entry(7,0)->writer=NULL;}
 /* With a lost byte above chunk 0 (D131): the dirty copy's dirt is below it, so it is kept and stored, not refused. */
 begin("below-kept-dirty-lost-byte");efs_client_published_note(7,2,CS+100);
 {struct dcache_ent *e=landed(7,0,CS);static uint8_t body;e->data=&body;e->pin_held=1;e->dirty=1;}
 efs_client_lost_note(7,2*CS,3*CS);
 dcache_identity_abandon(7,0,100,1);
 CHECK(entry(7,0)&&entry(7,0)->data&&entry(7,0)->pin_held&&!invalid&&!reopened&&!snapdrops&&!resolved);
 /* K217: the PUT in flight at the give-up ends, and then the copies go, a stall's own error with them. Nothing is left
  * for a REPORT to name. */
 for(int k=0;k<2;k++){begin(k?"flying-ends-stalled":"flying-ends");stall_entry(kept(),k);
  dcache_identity_abandon(7,0,100,1);CHECK(entry(7,0)&&!invalid&&!reopened&&!resolved);
  dcache_snapshot_done(7,0);CHECK(!entry(7,0)&&snapdrops==1&&invalid==1&&reopened==1&&resolved==(unsigned)(k+1)&&!forgot);
  CHECK(snaps_at_open==1&&invalid_at_open==1);filled(&r);CHECK(!r.n&&!marks&&!remark(&r)&&!entry(7,0));}
 /* Two in flight: the last one's end drops. */
 begin("flying-two");kept()->snapshots=2;dcache_identity_abandon(7,0,100,1);dcache_snapshot_done(7,0);
 CHECK(entry(7,0)&&!invalid&&!reopened);dcache_snapshot_done(7,0);CHECK(!entry(7,0)&&reopened==1);
 /* Newer bytes by then, waiting, a writer's, or recorded as the chunk's object: the entry stays. The mark ends with the
  * last PUT, so a later one's end drops nothing either. */
 for(int k=0;k<4;k++){const char *n[4]={"flying-redirtied","flying-owned","flying-newer-object","flying-taken"};begin(n[k]);
  struct dcache_ent *e=kept();if(k==2){e->snapshots=2;e->snap_seq=2;}
  dcache_identity_abandon(7,0,100,1);
  /* a write() after the give-up: its dirt is newer (the latch is up by then, so production cannot reach this state; pinned) */
  if(k==0){e->dirty=1;e->mutation++;}else if(k==1)e->writer=&g_dcache;else if(k==2)landed_end(e,200,2,CS);else e->object_gen=0;
  while(e->snapshots)dcache_snapshot_done(7,0);
  CHECK(entry(7,0)&&entry(7,0)->data&&!invalid&&!reopened&&!snapdrops);
  e->dirty=0;e->writer=NULL;e->snapshots=1;dcache_snapshot_done(7,0);CHECK(entry(7,0)&&!invalid&&!reopened&&!snapdrops);}
 /* A lost byte past the size, or a dead unit's member: K201's to discard, and a PUT's end drops nothing. */
 begin("flying-past-size");efs_client_published_note(7,0,CS);landed(7,1,CS)->snapshots=1;
 dcache_identity_abandon(7,1,101,1);dcache_snapshot_done(7,1);
 CHECK(entry(7,1)&&efs_client_lost_byte(7)==CS&&!invalid&&!reopened);
 begin("flying-dead-unit");efs_client_published_note(7,0,4*CS);landed(7,1,CS)->snapshots=1;landed(7,2,CS);span(1,2);
 dcache_identity_abandon(7,1,101,1);dcache_snapshot_done(7,1);CHECK(cached(7)==2&&!invalid&&!reopened);
 /* A write() that gets in between the verdict and the drop keeps its bytes. */
 begin("below-raced-write");efs_client_published_note(7,2,CS+100);
 {struct dcache_ent *e=landed(7,0,CS);static uint8_t body;e->data=&body;e->pin_held=1;}
 g_drop_before=dirtied;dcache_identity_abandon(7,0,100,1);CHECK(entry(7,0)&&entry(7,0)->dirty);
 /* The window: report-stuck gives the newer object up while an older PUT of the chunk is in flight. The REPORT of that
  * time names no object and claims nothing; chunk and file are marked again. Once that PUT ended, the next REPORT
  * discards the chunk and nothing is marked: one more REPORT, which a sync call makes after it waited for the PUT. */
 begin("window");{struct dcache_ent *e=stuck();e->snapshots=1;dcache_identity_abandon(7,0,100,1);
  CHECK(efs_client_lost_byte(7)==100);
  filled(&r);CHECK(!r.n&&!r.ir[0].size&&marks==1&&gone(&r)==1);CHECK(remark(&r)==1&&marks==2&&entry(7,0)&&losses==1);
  dcache_snapshot_done_locked(e);CHECK(!e->snapshots&&!e->pin_held);marks=0;
  filled(&r);CHECK(!r.n&&!marks&&gone(&r)==1);CHECK(!remark(&r)&&!marks&&!entry(7,0)&&losses==1&&forgot==1);}
 /* The same hold over an object a REPORT has applied, a newer snapshot in flight: not named again, asked for again. */
 begin("committed-flying");{struct dcache_ent *e=stuck();e->committed_object=100;e->committed_seq=1;e->snapshots=1;e->snap_seq=2;
  filled(&r);CHECK(!r.n&&marks==1&&!r.nheld);uint64_t obj;CHECK(!unit_chunk_state(7,0,&obj)&&!obj);
  /* No lower claim stays behind: once the newer PUT landed, the next REPORT names it and claims its written end. */
  e->object_gen=101;e->object_seq=2;e->snapshots=0;e->wend=300;
  filled(&r);CHECK(r.n==1&&r.c[0].chunk_generation==101&&r.ir[0].size==300);}
 /* An object still to be published is named, also under newer bytes. */
 begin("uncommitted");{struct dcache_ent *e=stuck();uint64_t obj=0;
  filled(&r);CHECK(r.n==1&&r.c[0].chunk_generation==100&&r.seq[0]==1&&!marks);CHECK(unit_chunk_state(7,0,&obj)&&obj==100);
  e->dirty=1;filled(&r);CHECK(r.n==1&&r.c[0].chunk_generation==100&&!marks);}
 /* A published one is not, under newer bytes either: the chunk is asked for again and waits for their PUT. */
 begin("committed-dirty");{struct dcache_ent *e=stuck();uint64_t obj=0;e->committed_object=100;e->committed_seq=1;e->dirty=1;
  filled(&r);CHECK(!r.n&&marks==1&&!r.nheld);CHECK(!unit_chunk_state(7,0,&obj));
  /* The file does not stay short: once that PUT landed, the next REPORT carries it and claims its written end. */
  e->dirty=0;e->object_gen=101;e->object_seq=2;e->wend=300;marks=0;
  filled(&r);CHECK(r.n==1&&r.c[0].chunk_generation==101&&r.seq[0]==2&&r.ir[0].size==300&&!marks);}
 /* Given up beside a newer PUT that then fails, the entry is dirty again over the given-up object: not named. The retry
  * lands and the next REPORT names its object. */
 begin("given-up-redirtied");{struct dcache_ent *e=stuck();e->snapshots=1;e->snap_seq=2;dcache_identity_abandon(7,0,100,1);
  CHECK(efs_client_lost_byte(7)==UINT64_MAX);e->snapshots=0;e->dirty=1;filled(&r);CHECK(!r.n&&marks==1);
  e->dirty=0;e->object_gen=101;e->object_seq=2;e->wend=300;filled(&r);CHECK(r.n==1&&r.c[0].chunk_generation==101&&r.ir[0].size==300);}
 /* A unit around a chunk whose object is published, its entry still pinned: nothing of it is awaited. */
 begin("unit-published-pinned");{struct dcache_ent *e=landed(7,1,CS);e->committed_object=101;e->committed_seq=1;e->pin_held=1;
  landed(7,2,CS);span(1,2);const uint32_t c[1]={2};shaped(&r,c,1);CHECK(carries(&r,2)&&!r.nheld);}
 /* A pinned entry with no object at all is not a published one: kept at the byte's chunk, and asked for again. */
 begin("pinned-no-object");efs_client_published_note(7,2,100);{struct dcache_ent *e=add(7,0,200);e->pin_held=1;}
 CHECK(efs_client_lost_note(7,100,200));filled(&r);CHECK(!r.n&&marks==1&&gone(&r)==1);
 CHECK(remark(&r)==1&&marks==2&&entry(7,0)&&!losses);
 /* Newer bytes of that chunk, still to be stored or on their way, keep it and ask for it again. */
 for(int k=0;k<2;k++){begin(k?"pinned-byte-newer-flying":"pinned-byte-newer");efs_client_published_note(7,2,100);
  {struct dcache_ent *e=landed(7,0,200);e->pin_held=1;e->committed_object=e->object_gen;e->committed_seq=e->object_seq;
   if(k){e->snapshots=1;e->snap_seq=2;}else e->dirty=1;}
  CHECK(efs_client_lost_note(7,100,200));report(&r,NULL,0);CHECK(remark(&r)==1&&marks==1&&entry(7,0)&&!losses);}
 /* The forced unmount discards chunk 1 after the REPORT read the lost byte (none) and before its walk gets there: the
  * walk finds nothing to hold at it, and the claim still stops there. */
 begin("discard-beside-walk");efs_client_published_note(7,2,CS);dirty(7,1,CS);landed(7,2,CS);g_walk_before=beside_discard;
 {const uint32_t two[1]={2};report(&r,two,1);CHECK(r.ir[0].size<=CS&&!carries(&r,2)&&!entry(7,1)->dirty);}
 /* A byte given up between the walk and the claim bounds the claim too. */
 begin("noted-after-walk");efs_client_published_note(7,2,CS);landed(7,1,CS);landed(7,2,CS);g_walk_after=beside_note;
 report(&r,high,2);CHECK(r.ir[0].size<=CS&&!carries(&r,2));
 /* One that a truncate clears during the walk still bounds this claim, and nothing is marked to be discarded. */
 begin("cleared-beside-walk");efs_client_published_note(7,2,CS);landed(7,1,CS);landed(7,2,CS);
 CHECK(efs_client_lost_note(7,CS,2*CS));g_walk_before=beside_truncate;
 report(&r,high,2);CHECK(r.ir[0].size<=CS&&!carries(&r,2)&&!gone(&r));
 /* D71: cutting a re-dirtied copy at the lost byte changes no claim and holds the same records, whether or not a
  * peer's larger size is known by then. With nothing left below the byte the entry is then discarded. */
 for(int k=0;k<4;k++){
  int none=k&1,peer=k&2;
  begin("recut");efs_client_published_note(7,2,100);
  struct dcache_ent *e=landed(7,0,200); /* its older object is carried; with nothing below the byte, given up */
  if(none){e->committed_object=e->object_gen;e->committed_seq=1;}
  static uint8_t image[CS];e->data=image;e->dirty=1;e->len=CS;e->pin_held=1;e->nrange=1;e->roff[0]=none?100:10;e->rlen[0]=none?100:190;
  CHECK(efs_client_lost_note(7,0,200));if(peer)efs_client_published_note(7,2,300);
  filled(&r);uint64_t size=r.ir[0].size;uint32_t held=r.nheld;int marked=gone(&r);
  CHECK(r.n==(unsigned)!none&&size==(none?0:100));
  CHECK(dcache_cut_at_lost(e,0)==!none&&e->wend==100&&e->dirty==!none);
  filled(&r);CHECK(r.n==(unsigned)!none&&r.ir[0].size==size&&r.nheld==held&&gone(&r)==marked);
  (void)remark(&r);CHECK(cached(7)==(unsigned)!none);
 }
 /* K217: write() W1 stored past the published size (100) and unreported, then W2 past it too, stored with W1's bytes
  * and given up while an older copy is in flight. Naming W1's object notes no byte and W2's is carried; giving up W2's
  * marks it done in the same call. Dirty again, nothing is left below the byte: no record, nothing claimed. */
 begin("given-up-above");efs_client_published_note(7,2,100);
 {static uint8_t image[CS];struct dcache_ent *e=landed(7,0,150);e->data=image;e->len=CS;e->pin_held=1;
  e->nrange=1;e->roff[0]=100;e->rlen[0]=100;e->wend=e->stored_end=200;e->object_gen=101;e->object_seq=e->snap_seq=2;e->snapshots=1;
  dcache_identity_abandon(7,0,100,1);CHECK(efs_client_lost_byte(7)==UINT64_MAX);
  filled(&r);CHECK(r.n==1&&r.c[0].chunk_generation==101&&r.ir[0].size==200);
  dcache_identity_abandon(7,0,101,2);CHECK(efs_client_lost_byte(7)==100&&e->committed_object==101&&e->committed_seq==2);
  e->snapshots=0;e->dirty=1;filled(&r);CHECK(!r.n&&!r.ir[0].size);
  CHECK(!dcache_cut_at_lost(e,0)&&!e->dirty&&e->committed_object==101&&e->committed_seq==2);
  filled(&r);CHECK(!r.n&&!r.ir[0].size);(void)remark(&r);CHECK(!cached(7));}
 /* The state no call above leaves, made by hand: the object unreported beside the byte. Before the cut its record is
  * carried with a claim at the published size; after it, no record and nothing claimed. */
 begin("above-unreported");efs_client_published_note(7,2,100);
 {static uint8_t image[CS];struct dcache_ent *e=landed(7,0,200);e->data=image;e->len=CS;e->pin_held=1;e->dirty=1;
  e->nrange=1;e->roff[0]=100;e->rlen[0]=100;CHECK(efs_client_lost_note(7,0,200));
  filled(&r);CHECK(r.n==1&&r.c[0].chunk_generation==100&&r.ir[0].size==100);
  CHECK(!dcache_cut_at_lost(e,0));filled(&r);CHECK(!r.n&&!r.ir[0].size);(void)remark(&r);CHECK(!cached(7));}
 begin("threads");landed(7,0,CS);dirty(7,1,CS);landed(7,2,CS);landed(9,0,4096); /* every chunk exists first */
 {pthread_t other[2];CHECK(!pthread_create(&other[0],NULL,replies,NULL));CHECK(!pthread_create(&other[1],NULL,discards,NULL));
  for(int k=0;k<2000;k++)report(&r,ends,2);
  CHECK(!pthread_join(other[0],NULL));CHECK(!pthread_join(other[1],NULL));}
 /* K236: a failed shared-mode write() takes its chunks back: identity, body, row and image go, with no loss recorded
  * (the same write() may succeed next). A chunk in upload is marked and goes at that PUT's end, landed or not. */
 begin("take-back");landed(7,0,CS);dirty(7,1,CS);stall_entry(landed(7,2,CS),1);flying(7,3,CS);
 CHECK(shared_take_back_chunk(7,0)==1&&shared_take_back_chunk(7,1)==1&&shared_take_back_chunk(7,2)==1);
 CHECK(!entry(7,0)&&!entry(7,1)&&!entry(7,2)&&putids==3&&forgot==3&&invalid==3&&reopened==3&&resolved==1);
 CHECK(!losses&&!given_up&&!marks&&efs_client_lost_byte(7)==UINT64_MAX);
 CHECK(!efs_dcache_taken_back_pending(7,0,4));
 CHECK(shared_take_back_chunk(7,3)==0&&entry(7,3)&&entry(7,3)->taken_back&&putids==3&&forgot==3);
 CHECK(shared_take_back_chunk(7,3)==0&&g_taken_back==1); /* marked once */
 CHECK(efs_dcache_taken_back_pending(7,3,4)&&efs_dcache_taken_back_pending(7,0,4)&&!efs_dcache_taken_back_pending(7,0,3)&&!efs_dcache_taken_back_pending(9,3,4));
 entry(7,3)->given_up_seq=1;
 CHECK(dcache_snapshot_done_locked(entry(7,3))==2&&!entry(7,3)->given_up_seq);
 CHECK(efs_dcache_taken_back_pending(7,3,4)); /* until the discard itself */
 CHECK(shared_take_back_chunk(7,3)==1&&!entry(7,3)&&putids==4&&!g_taken_back&&!efs_dcache_taken_back_pending(7,0,4));
 free(r.held);begin("end");

 /* K403: an owed entry blocks the opportunistic frees (idle, which trim and the chain sweep gate on, and take). The
  * blocking is tested through dcache_metadata_idle; trim and take are not sliced here. */
 begin("idle-owed");{struct dcache_ent *e=add(7,0,CS);e->owed=1;CHECK(!dcache_metadata_idle(e));e->owed=0;CHECK(dcache_metadata_idle(e));}
 /* A resolving path resolves once: the drop's free takes the copy and its record, and a second drop finds nothing. */
 begin("owed-drop-once");wb_error_record_add(7);{struct dcache_ent *e=landed(7,0,CS);e->owed=1;}
 dcache_drop_locked(7,0,-1); /* the retire path's drop frees a kept-for-walk entry too (skip -1) */
 CHECK(!entry(7,0)&&resolved==1&&inode_unresolved(7)==0);
 dcache_drop_locked(7,0,-1);CHECK(resolved==1&&inode_unresolved(7)==0);
 /* Teardown resolves what is still owed, once each, and leaves nothing owed. */
 begin("owed-teardown");wb_error_record_add(7);wb_error_record_add(7);{struct dcache_ent *e=landed(7,0,CS);e->owed=2;}
 efs_dcache_owed_teardown();CHECK(resolved==2&&inode_unresolved(7)==0&&entry(7,0)->owed==0);
 /* An owed entry whose body is gone without its clear is a bug state; teardown is the safety net: it resolves the record. */
 begin("owed-no-copy");wb_error_record_add(7);{struct dcache_ent *e=add(7,0,CS);e->owed=1;e->data=NULL;}
 efs_dcache_owed_teardown();CHECK(resolved==1&&inode_unresolved(7)==0&&entry(7,0)->owed==0);
 fault_record_case(0);
 fault_record_case(1);
 /* add/resolve balance: with nothing kept, every record added has been resolved (or lost) */
 {unsigned t=0;for(unsigned b=0;b<WB_ERROR_BUCKETS;b++)for(struct wb_inode_error *n=g_wb_errors[b];n;n=n->next)t+=n->state.unresolved;
  CHECK(t==0);}
 lost_walk_red();
 if(failures){printf("K201 ordered size FAIL: %u checks\n",failures);return 1;}
 puts("K201 ordered size PASS: no claim past an accepted byte that is neither stored nor published");return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k201-') as d:
    c = Path(d) / 't.c'
    c.write_text(code)
    exe = c.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread',
                   '-I' + str(root / 'include'), str(c), '-o', str(exe)] + cflags(), check=True)
    sys.exit(subprocess.run(wrap() + [str(exe)]).returncode)
