#!/usr/bin/env python3
"""Production STALE classifier must have pull authority before ACK or replay.

K38: a chunk is done only when the host holds the object the round SENT; a
newer PUT that landed after the pull (its own generation in the local table)
is not a commit, and a chunk the round did not send is left to the rebuild.
"""
from pathlib import Path
import os,re,shlex,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
current=Path(os.environ.get('OWNED_RETRY_SOURCE',root/'src/client/write.c')).read_text()
w=Path(os.environ.get('STALE_CLASSIFIER_SOURCE',root/'src/client/write.c')).read_text()
def function(name,source=None):
    source=w if source is None else source
    m=re.search(r'^(?:static )?[^\n;]*\b'+name+r'\([^;]+?\)\n\{',source,re.M)
    return source[m.start():source.index('\n}',m.end())+2]
a=w.index('struct stale_pair {');pair=w[a:w.index('\n};',a)+3]
a=w.index('struct stale_sent {');pair+='\n'+w[a:w.index('\n};',a)+3]
a=w.index('#define CBASE_SLOTS');cbase=w[a:w.index(';\n',w.index('g_cbase[CBASE_SLOTS]'))+2]
a=current.index('struct put_id {');put=current[a:current.index('\n};',a)+3]
a=current.index('struct stale_retry_view {');put+='\n'+current[a:current.index('\n};',a)+3]
source=r'''
#include "efs/protocol.h"
#include "efs/metadata.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int fail_bits;
static void *test_calloc(size_t n,size_t z) {return fail_bits?NULL:calloc(n,z);}
#define calloc test_calloc
struct dirty_snap {uint64_t chunk_count;efs_ino_t *chunk_inos;uint32_t *chunk_idxs;};
'''+pair+r'''
static int pull_error, absent, verdict_error, replay_error;
static unsigned verdicts,replays,commits,pulls;
static int mixed;static uint32_t pulled_lo,pulled_hi;
static struct efs_chunk_entry map,observed;
static uint64_t report_mono_ms(void) {return 0;}
static int efs_client_pull_chunks_range_absent(efs_ino_t ino,uint32_t lo,
                                             uint32_t hi,uint8_t *bits) {
    (void)ino;pulled_lo=lo;pulled_hi=hi;pulls++;bits[0]=absent?1:0;return pull_error;
}
static int export_chunk_copy(efs_ino_t ino,uint32_t ci,struct efs_chunk_entry *out) {
    (void)ino;*out=map;if(mixed&&ci==1)out->generation=20;return EFS_OK;
}
/* The round sent object 10 (snapshot 11) for chunk (1,0). */
static struct efs_chunk_rec sent[2]={{.ino=1,.chunk_index=0,.chunk_generation=10}};
static uint64_t sent_seq[2]={11,11};
static uint32_t nsent=1;
static int dcache_note_committed(efs_ino_t ino,uint32_t ci,uint64_t gen,uint64_t obj,uint64_t seq) {
    (void)ino;(void)ci;(void)gen;(void)obj;(void)seq;commits++;return 1;
}
static void putid_drop_snapshot(efs_ino_t ino,uint32_t ci,uint64_t obj,uint64_t seq) {
    (void)ino;(void)ci;(void)obj;(void)seq;
}
static int dcache_trace_on(void) {return 0;}
static uint64_t dcache_base_gen_of(efs_ino_t ino,uint32_t ci,uint64_t g) {
    (void)ino;(void)ci;return g;
}
static int dcache_cycle_verdict(efs_ino_t ino,uint32_t ci,const struct efs_chunk_entry *ce,uint64_t seq) {
    (void)ino;(void)ci;assert(seq==11);verdicts++;observed=*ce;return verdict_error;
}
static int replay_fan_run(struct stale_pair *rp,uint64_t n) {
    if(!n)return EFS_OK;
    assert(n<=2&&rp[0].absent==absent);replays+=(unsigned)n;return replay_error;
}
'''+put+r'''
static struct put_id owner;
/* K208: the newest epoch a reply showed this mount, for inode 1 and inode 2; 0 = none. */
static int seen_rc;static uint64_t seen_epoch,seen_two;
static int efs_client_epoch_seen(efs_ino_t ino,uint64_t *e) {assert(ino==1||ino==2);*e=ino==1?seen_epoch:seen_two;return seen_rc;}
static pthread_mutex_t g_putid_mu=PTHREAD_MUTEX_INITIALIZER;
static struct put_id *putid_find(efs_ino_t ino,uint32_t ci);
static uint32_t data_chunk_size(void){return EFS_DEFAULT_CHUNK_SIZE;}
#define cbase_apply cbase_apply_product
'''+cbase+'\n'+function('cbase_slot')+'\n'+function('cbase_note')+'\n'+function('cbase_apply')+r'''
#undef cbase_apply
/* K631: the product takes the hint only for a record with its own put entry that covers what was noted; give each one that. */
static void cbase_apply(struct efs_chunk_rec *r)
{struct put_id keep=owner;owner=(struct put_id){.ino=r->ino,.ci=r->chunk_index,.gen=r->chunk_generation,.own_run=UINT32_MAX};
 cbase_apply_product(r);owner=keep;}
'''+'\n'+function('cbase_reconcile',current)+'\n'+function('cbase_hint',current)+r'''
static struct efs_msg_inode_writer_view_reply authority;
static int attr_error;static unsigned attr_reads;
static int ticket_live=1;static unsigned ticket_checks;
int efs_client_put_retry_admitted(efs_ino_t ino,uint32_t ci,uint64_t object,uint64_t seq)
{assert(ino==1&&((ci==0&&object==10&&seq==81)||(ci==1&&object==11&&seq==82)));ticket_checks++;return ticket_live;}
static struct put_id *putid_find(efs_ino_t ino,uint32_t ci) {return owner.ino==ino&&owner.ci==ci?&owner:NULL;}
static int efs_client_rpc_writer_view(efs_ino_t ino,uint64_t gen,uint32_t ci,struct efs_msg_inode_writer_view_reply *out)
{assert((ino==1||ino==2)&&ci<2&&gen==22);attr_reads++;*out=authority;return attr_error;}
static uint64_t pub_obj;static int pub_rc;static unsigned pub_reads;
int efs_client_put_published(efs_ino_t ino,uint32_t ci,uint64_t object,uint64_t seq)
{(void)ino;(void)ci;(void)seq;pub_reads++;return pub_rc?pub_rc:object==pub_obj;}
'''+(function('span_refused',current)+'\n' if 'static int span_refused(' in current else '')+function('stale_retry_owned',current)+'\n'+function('stale_pair_cmp')+'\n'+function('stale_sent_cmp')+'\n'+function('stale_repull_replay')+r'''
static void reset(void) {
    memset(&map,0,sizeof(map));map.generation=7;
    verdicts=replays=commits=pulls=0;pull_error=absent=verdict_error=replay_error=fail_bits=0;
}
/* K88: the real cbase table; a slot-less second image takes the committed
 * generation as its CAS base, a different FileID or generation does not, and
 * a slot collision only forgets. */
static void cbase_check(void) {
    struct efs_chunk_rec n={.ino=5,.chunk_index=3,.chunk_generation=10,.file_generation=22};
    struct efs_chunk_rec r={.ino=5,.chunk_index=3,.chunk_generation=11,.file_generation=22};
    cbase_note(&n);cbase_apply(&r);assert(r.base_gen==10);
    r.base_gen=0;r.file_generation=23;cbase_apply(&r);assert(!r.base_gen);
    r.file_generation=22;r.chunk_generation=10;cbase_apply(&r);assert(!r.base_gen);
    efs_ino_t ino=6;while(cbase_slot(ino,3)!=cbase_slot(5,3))ino++;
    struct efs_chunk_rec o={.ino=ino,.chunk_index=3,.chunk_generation=30,.file_generation=22};
    cbase_note(&o);r.chunk_generation=11;cbase_apply(&r);assert(!r.base_gen);
    o.chunk_generation=31;cbase_apply(&o);assert(o.base_gen==30);
    /* K88 Task DK: two chunks of one file committed in one REPORT keep their
     * own hints (the old slot dropped the chunk index: the second note
     * replaced the first), and a repull that disproves one retires only it. */
    struct efs_chunk_rec c3={.ino=5,.chunk_index=3,.chunk_generation=40,.file_generation=22};
    struct efs_chunk_rec c4={.ino=5,.chunk_index=4,.chunk_generation=50,.file_generation=22};
    cbase_note(&c3);cbase_note(&c4);c3.chunk_generation=41;c4.chunk_generation=51;
    cbase_apply(&c3);cbase_apply(&c4);assert(c3.base_gen==40&&c4.base_gen==50);
    cbase_reconcile(&c3,0);c3.base_gen=c4.base_gen=0;
    cbase_apply(&c3);cbase_apply(&c4);assert(!c3.base_gen&&c4.base_gen==50);
    /* K190: the absent-row retirement takes the hint read before the pull, and only that generation. */
    assert(cbase_hint(5,4,0)==50&&!cbase_hint(5,5,0)&&!cbase_hint(ino,4,0));
    assert(cbase_hint(5,4,49)==50&&cbase_hint(5,4,0)==50);
    assert(cbase_hint(5,4,50)==50&&!cbase_hint(5,4,0));
    for(uint32_t ci=1;ci<CBASE_SLOTS;ci++)assert(cbase_slot(5,ci)!=cbase_slot(5,0));
    memset(g_cbase,0,sizeof(g_cbase));
}
/* K38 (`pub-stale why=image-base`): the slot says base 0 but the K88 hint
 * names the image a truncate swept (same FileID). The host refuses any other
 * base on a row with no generation; eight unchanged rounds are publish-stalled.
 * `no_row` picks the sweep's two forms: no row, or a row at generation 0. */
static unsigned swept_rounds(struct dirty_snap *ds,int no_row) {
    struct efs_chunk_rec img={.ino=1,.chunk_index=0,.chunk_generation=10,.file_generation=22};
    for(unsigned round=1;round<=8;round++) {
        img.base_gen=0;cbase_apply(&img);
        if(!img.base_gen)return round;
        sent[0]=img;reset();absent=no_row;map.generation=0;
        ds->chunk_inos[0]=ds->chunk_inos[1]=1;
        assert(!stale_repull_replay(ds,1,sent,sent_seq,nsent));
        assert(replays==1&&!commits);
    }
    return 0;
}
static void swept_hint_check(struct dirty_snap *ds) {
    struct efs_chunk_rec prior={.ino=1,.chunk_index=0,.chunk_generation=7,.file_generation=22};
    struct efs_chunk_rec retry={.ino=1,.chunk_index=0,.chunk_generation=10,.file_generation=22};
    const struct efs_chunk_rec clean=sent[0];
    for(int no_row=0;no_row<2;no_row++) {
        cbase_note(&prior);
        assert(swept_rounds(ds,no_row)==2);
    }
    /* A failed pull proves nothing: the hint stays. */
    cbase_note(&prior);sent[0]=retry;sent[0].base_gen=7;
    reset();absent=1;pull_error=EFS_ERR_BUSY;
    assert(stale_repull_replay(ds,1,sent,sent_seq,nsent)==EFS_ERR_BUSY);
    retry.base_gen=0;cbase_apply(&retry);assert(retry.base_gen==7);
    /* The row still holds the hint's image: the record lost for another reason. */
    reset();map.generation=7;
    assert(!stale_repull_replay(ds,1,sent,sent_seq,nsent));
    retry.base_gen=0;cbase_apply(&retry);assert(retry.base_gen==7);
    /* A newer commit noted after this record was built wins over the repull. */
    prior.chunk_generation=8;cbase_note(&prior);reset();absent=1;
    assert(!stale_repull_replay(ds,1,sent,sent_seq,nsent));
    retry.base_gen=0;cbase_apply(&retry);assert(retry.base_gen==8);
    memset(g_cbase,0,sizeof(g_cbase));sent[0]=clean;
}
/* K208: two records, the first one the host would keep (its put_id stands, the view matches). A record of the same
 * file older than a shown epoch, in either order, replays both without the view; no such record (none shown, equal,
 * older, an incomplete table, another file's) asks the view once as before. */
/* `bare` names the records (bit 0, bit 1) that captured no epoch: they carry 0. */
static efs_ino_t k208_only; /* the round's only_ino; 0 = all files */
static void k208_bare(unsigned bare,efs_ino_t other,uint64_t first,uint64_t second,uint64_t shown,uint64_t shown_two,
                      int rc,unsigned asks,unsigned replayed_want) {
    efs_ino_t inos[2]={1,other};uint32_t cis[2]={0,1};struct dirty_snap ds={2,inos,cis};
    for(unsigned i=0;i<2;i++){
        sent[i]=(struct efs_chunk_rec){.ino=i?other:1,.chunk_index=i,.chunk_generation=10+i,.base_gen=EFS_CHUNK_BASE_UNCOND,
          .put_seq=81+i,.file_generation=22,.publish_epoch=i?second:first,
          .publish_flags=EFS_CHUNK_REC_F_FRESH_OBJECT|EFS_CHUNK_REC_F_CAPTURED_EPOCH};
        if(bare&(1u<<i)){sent[i].publish_epoch=0;sent[i].publish_flags=EFS_CHUNK_REC_F_FRESH_OBJECT;}
        sent_seq[i]=11;
    }
    owner=(struct put_id){.ino=1,.ci=0,.gen=10,.seq=11,.put_seq=81,.file_generation=22,.publish_epoch=first};
    authority=(struct efs_msg_inode_writer_view_reply){.generation=22,.authority_epoch=first};
    reset();attr_reads=0;attr_error=0;ticket_live=1;seen_epoch=shown;seen_two=shown_two;seen_rc=rc;
    assert(!stale_repull_replay(&ds,k208_only,sent,sent_seq,2)&&!commits);
    assert(attr_reads==asks&&replays==replayed_want);
    seen_epoch=seen_two=0;seen_rc=EFS_OK;
}
static void k208_round(efs_ino_t other,uint64_t first,uint64_t second,uint64_t shown,uint64_t shown_two,int rc,
                       unsigned asks,unsigned replayed_want) {
    k208_bare(0,other,first,second,shown,shown_two,rc,asks,replayed_want);
}
static void k208_check(void) {
    k208_bare(2,1,4,0,4,0,EFS_OK,1,1); /* a record with no captured epoch replays, its sibling is asked and kept */
    k208_bare(1,1,0,4,4,0,EFS_OK,1,2); /* the same, first in the round */
    k208_bare(3,1,0,0,4,0,EFS_OK,0,2); /* only such records: nobody is asked */
    k208_round(1,4,3,4,0,EFS_OK,0,2); /* the older record second: the first is not asked about either */
    k208_round(1,3,4,4,0,EFS_OK,0,2); /* the older record first */
    k208_round(1,3,3,4,0,EFS_OK,0,2); /* both older */
    k208_round(1,4,4,4,0,EFS_OK,1,1); /* all at the shown epoch: asked, the owned one kept */
    k208_round(1,4,4,3,0,EFS_OK,1,1);
    k208_round(1,4,3,0,0,EFS_OK,1,1); /* nothing shown: the view decides */
    k208_round(1,4,3,5,0,EFS_ERR_NOMEM,1,1);
    k208_round(2,4,3,4,4,EFS_OK,1,1); /* another file's older record leaves this one asked and kept */
    k208_round(2,3,4,4,4,EFS_OK,1,2); /* and this file's older record does not pass to the next, which is asked */
    /* An only_ino round: the lower file's older record is in the sent table alone, and passes nothing. */
    k208_only=2;k208_round(2,3,4,4,4,EFS_OK,1,1);k208_only=0;
}
int main(void) {
    cbase_check();
    (void)cbase_reconcile; /* a baseline classifier control may not call it */
    (void)stale_retry_owned; /* baseline classifier may not call this helper */
    efs_ino_t inos[2]={1,1};uint32_t cis[2]={0,0};
    struct dirty_snap ds={2,inos,cis};
    swept_hint_check(&ds);
    inos[0]=inos[1]=1;
    reset();assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent));assert(verdicts==1&&replays==1&&!commits);
    reset();map.generation=10;pull_error=EFS_ERR_BUSY;
    assert(stale_repull_replay(&ds,1,sent,sent_seq,nsent)==EFS_ERR_BUSY);
    assert(!commits&&!verdicts&&!replays&&inos[0]&&inos[1]);
    reset();fail_bits=1;
    assert(stale_repull_replay(&ds,1,sent,sent_seq,nsent)==EFS_ERR_NOMEM);
    assert(!commits&&!verdicts&&!replays&&inos[0]&&inos[1]);
    reset();map.generation=10;absent=1;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent));
    assert(!commits&&verdicts==1&&replays==1&&!observed.generation&&inos[0]);
    reset();verdict_error=1;
    assert(stale_repull_replay(&ds,1,sent,sent_seq,nsent)==EFS_ERR_IO);
    assert(verdicts==1&&!replays&&!commits&&inos[0]);
    reset();replay_error=EFS_ERR_NO_QUORUM;
    assert(stale_repull_replay(&ds,1,sent,sent_seq,nsent)==EFS_ERR_NO_QUORUM);
    assert(verdicts==1&&replays==1&&!commits&&inos[0]);
    /* K170: the replay fan's budget cut (EFS_ERR_DRAIN_BUDGET) leaves unchanged. */
    reset();replay_error=-1000;
    assert(stale_repull_replay(&ds,1,sent,sent_seq,nsent)==-1000);
    assert(verdicts==1&&replays==1&&!commits&&inos[0]);
    reset();map.generation=10;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent));
    assert(commits==1&&!verdicts&&!replays&&!inos[0]&&!inos[1]);
    /* K38: a newer PUT (object 12) landed after the pull and set the table to
     * its own generation: the host does not hold what the round sent. */
    inos[0]=inos[1]=1;
    reset();map.generation=12;sent[0].chunk_generation=10;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent));
    assert(!commits&&verdicts==1&&replays==1&&inos[0]&&inos[1]);
    /* the same for a span: our newer span in the table's list is not the sent one */
    reset();map.generation=7;map.ndelta=1;map.deltas[0].generation=12;map.deltas[0].off=0;map.deltas[0].len=8;
    sent[0].chunk_generation=10;sent[0].delta_len=8;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent)&&!commits&&replays==1);
    map.deltas[0].generation=10;reset();map.generation=7;map.ndelta=1;map.deltas[0].generation=10;map.deltas[0].len=8;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent)&&commits==1&&!replays&&!inos[0]);
    /* a chunk the round did not send: neither done nor replayed */
    inos[0]=inos[1]=1;sent[0].delta_len=0;
    reset();map.generation=10;sent[0].ino=2;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent)&&!commits&&!verdicts&&!replays&&inos[0]);
    /* K225: the row does not show the record, but its ticket reads PUBLISHED: another mount replaced it after it was
     * stored. It is committed and not replayed, whatever the row holds. A record whose base is still the row's was
     * refused: its ticket is not read. A ticket that cannot be read ends the round, with nothing replayed. */
    sent[0]=(struct efs_chunk_rec){.ino=1,.chunk_index=0,.chunk_generation=10,.base_gen=7,.put_seq=91};
    inos[0]=inos[1]=1;reset();map.generation=12;pub_reads=0;pub_obj=10;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent)&&commits==1&&!replays&&!verdicts&&!inos[0]&&!inos[1]&&pub_reads==1);
    inos[0]=inos[1]=1;reset();map.generation=12;pub_obj=0;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent)&&!commits&&replays==1&&inos[0]&&pub_reads==2);
    inos[0]=inos[1]=1;reset();map.generation=7;pub_reads=0;pub_obj=10;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent)&&!commits&&replays==1&&!pub_reads);
    inos[0]=inos[1]=1;reset();map.generation=12;pub_rc=EFS_ERR_NET;
    assert(stale_repull_replay(&ds,1,sent,sent_seq,nsent)==EFS_ERR_NET&&!commits&&!replays&&!verdicts&&inos[0]);
    pub_rc=0;sent[0].base_gen=EFS_CHUNK_BASE_UNCOND;inos[0]=inos[1]=1;reset();map.generation=7;pub_reads=0;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,nsent)&&commits==1&&!replays&&pub_reads==1);
    pub_obj=0;
    /* A transiently aborted atomic unit is not proof that its bytes moved.
     * Its fresh mapping and FileID/epoch still match: retain the exact PUT
     * for one new publication, without ACK, release, or physical re-upload. */
    inos[0]=inos[1]=1;sent[0]=(struct efs_chunk_rec){.ino=1,.chunk_index=0,
      .chunk_generation=10,.base_gen=7,.put_seq=81,.file_generation=22,
      .publish_epoch=3,.publish_flags=EFS_CHUNK_REC_F_FRESH_OBJECT|EFS_CHUNK_REC_F_CAPTURED_EPOCH};
    owner=(struct put_id){.ino=1,.ci=0,.gen=10,.seq=11,.put_seq=81,.file_generation=22,.publish_epoch=3};
    authority=(struct efs_msg_inode_writer_view_reply){.generation=22,.authority_epoch=3};attr_reads=0;attr_error=0;
    reset();assert(!stale_repull_replay(&ds,1,sent,sent_seq,1));
    assert(!commits&&!replays&&!verdicts&&inos[0]&&inos[1]&&attr_reads==1);
    /* K122: a ticket the server rejected (a refused late image) is replayed on the FIRST round, never resent.
     * A fresh object: its own put_id, never retained before, so nothing earlier in this test can have primed a
     * per-object "retried once" state; the probe is asked in this one call, once. */
    owner=(struct put_id){.ino=1,.ci=0,.gen=10,.seq=11,.put_seq=81,.file_generation=22,.publish_epoch=3};
    {unsigned before=ticket_checks;uint64_t keep_base=sent[0].base_gen;sent[0].base_gen=EFS_CHUNK_BASE_UNCOND;ticket_live=0;reset();
     assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1&&!commits&&ticket_checks==before+1);ticket_live=1;sent[0].base_gen=keep_base;}
    /* Repeated unchanged refusals retain the same ADMITTED body, never ACK. */
    for(unsigned i=0;i<8;i++){reset();assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&!replays&&!commits);}
    assert(ticket_checks==10); /* K122: the first retry asks too */
    ticket_live=EFS_ERR_BUSY;reset();assert(stale_repull_replay(&ds,1,sent,sent_seq,1)==EFS_ERR_BUSY&&!replays&&!commits);
    ticket_live=0;reset();assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1&&!commits);
    ticket_live=1;
    /* A span with the same immutable range/base and unchanged observed map
     * is reusable too; a changed range/base must take ordinary rebase. */
    sent[0].delta_len=16;sent[0].delta_off=7;
    owner.delta_len=16;owner.delta_off=7;owner.span_base_gen=7;
    reset();
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&!replays&&!commits);
    reset();assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&!replays&&!commits);
    owner.span_base_gen=8;reset();assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    owner.span_base_gen=7;owner.delta_off=8;reset();assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    owner.delta_off=7;reset();map.generation=8;assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    /* K38 recurrence (Nov 9, ior hard): the span's view matches the host (base
     * 7, one live span, seq 4) but the host refuses it by rule: it overlaps
     * a live span of another object, or the chain is full. The same record
     * can never win, so it takes the rebase (a fold), not the retained
     * retry. A disjoint span stays retained; the record's own landed span is
     * done. */
    owner.delta_base_n=sent[0].delta_base_n=1;owner.delta_base_seq=sent[0].delta_base_seq=4;
    for(unsigned c=0;c<5;c++){
        static const uint32_t off[5]={40,10,7,100,0};
        static const uint32_t len[5]={8,8,16,8,0};
        static const uint64_t gen[5]={99,99,10,99,0};
        inos[0]=inos[1]=1;reset();
        map.delta_seq=4;map.ndelta=1;
        map.deltas[0]=(struct efs_chunk_delta){.off=off[c],.len=len[c],.generation=gen[c],.seq=4};
        if(c==3){map.ndelta=EFS_CHUNK_DELTA_MAX;
            for(unsigned i=1;i<EFS_CHUNK_DELTA_MAX;i++)
                map.deltas[i]=(struct efs_chunk_delta){.off=200+20*i,.len=8,.generation=50+i,.seq=4};
            owner.delta_base_n=sent[0].delta_base_n=EFS_CHUNK_DELTA_MAX;}
        if(c==4){ /* a tombstone (len 0) is no live span */
            map.deltas[0].off=10;map.deltas[0].len=0;}
        assert(!stale_repull_replay(&ds,1,sent,sent_seq,1));
        if(c==1||c==3){assert(replays==1&&!commits&&inos[0]);} /* overlap, full chain: rebase */
        else if(c==2){assert(!replays&&commits==1&&!inos[0]);} /* its own landed span: done */
        else {assert(!replays&&!commits&&inos[0]);} /* disjoint, tombstone: retained */
        owner.delta_base_n=sent[0].delta_base_n=1;
    }
    owner.delta_base_n=sent[0].delta_base_n=0;owner.delta_base_seq=sent[0].delta_base_seq=0;
    inos[0]=inos[1]=1;
    owner.delta_off=owner.delta_len=0;sent[0].delta_off=sent[0].delta_len=0;
    authority.authority_epoch=4;reset();
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    authority.authority_epoch=3;authority.generation=23;reset();
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    authority.generation=22;attr_error=EFS_ERR_BUSY;reset();
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    attr_error=0;owner.seq=12;reset();
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    owner.seq=11;reset();map.ndelta=1;map.delta_seq=4;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    reset();map.generation=8;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    /* The staging row naming our own PUT is never an absence proof. */
    reset();map.generation=10;absent=1;sent[0].base_gen=0;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&!commits&&!replays&&inos[0]);
    /* No captured current epoch => no reuse of a post-truncate image. */
    sent[0].publish_flags=EFS_CHUNK_REC_F_FRESH_OBJECT;
    reset();absent=1;map.generation=10;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    sent[0].publish_flags|=EFS_CHUNK_REC_F_CAPTURED_EPOCH;sent[0].base_gen=7;
    reset();owner.gen=12;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    owner.gen=10;owner.nodes[0]=2;reset();
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    owner.nodes[0]=0;reset();sent[0].base_gen=EFS_CHUNK_BASE_UNCOND;
    /* An explicit full overwrite is not conditional on row absence or the
     * base, but the host refuses it while a span newer than its delta view is
     * listed (FOLD_LIST): it stays the same owned image only while the pulled
     * list is the one the record names, never an ACK. */
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&!replays&&!commits&&pulls==1);
    reset();map.generation=8;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&!replays&&!commits&&pulls==1);
    /* K130: the host lists a span (seq 4) the record's view does not name, or
     * the client's own span with the seq the client could not know. */
    reset();map.generation=8;map.ndelta=1;map.delta_seq=4;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1&&!commits&&pulls==1);
    owner.delta_base_n=sent[0].delta_base_n=1;
    reset();map.ndelta=1;map.delta_seq=4;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1&&!commits);
    owner.delta_base_seq=sent[0].delta_base_seq=4;reset();map.ndelta=1;map.delta_seq=4;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&!replays&&!commits);
    owner.delta_base_n=sent[0].delta_base_n=0;owner.delta_base_seq=sent[0].delta_base_seq=0;
    reset();pull_error=EFS_ERR_BUSY;
    assert(stale_repull_replay(&ds,1,sent,sent_seq,1)==EFS_ERR_BUSY&&pulls==1&&!commits&&!replays);
    reset();ticket_live=EFS_ERR_BUSY;
    assert(stale_repull_replay(&ds,1,sent,sent_seq,1)==EFS_ERR_BUSY&&pulls==1&&!commits&&!replays);
    ticket_live=0;reset();map.generation=10;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&pulls==1&&commits==1&&!replays);
    inos[0]=inos[1]=1;ticket_live=1;
    reset();authority.authority_epoch=4;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    authority.authority_epoch=3;reset();sent[0].delta_len=16;owner.delta_len=16;
    assert(!stale_repull_replay(&ds,1,sent,sent_seq,1)&&replays==1);
    sent[0].delta_len=owner.delta_len=0;
    sent[0].base_gen=7;reset();pull_error=EFS_ERR_BUSY;attr_reads=0;
    assert(stale_repull_replay(&ds,1,sent,sent_seq,1)==EFS_ERR_BUSY&&!attr_reads&&!replays);
    /* A mixed unit fetches only its conditional chunk. A failed conditional
     * proof retains both records, including the unconditional owner, no ACK. */
    mixed=1;cis[1]=1;
    sent[0].base_gen=EFS_CHUNK_BASE_UNCOND;sent[1]=sent[0];
    sent[1].chunk_index=1;sent[1].chunk_generation=11;sent[1].base_gen=20;
    reset();assert(!stale_repull_replay(&ds,1,sent,sent_seq,2));
    assert(pulls==1&&pulled_lo==0&&pulled_hi==2&&!commits&&replays==1&&inos[0]&&inos[1]);
    reset();pull_error=EFS_ERR_BUSY;
    assert(stale_repull_replay(&ds,1,sent,sent_seq,2)==EFS_ERR_BUSY);
    assert(pulls==1&&!commits&&!replays&&inos[0]&&inos[1]);
    mixed=0;cis[1]=0;
    /* One authority read covers this inode's chunks in this one round. */
    struct stale_retry_view cached={0};reset();attr_reads=0;
    sent[0].base_gen=7;sent[0].publish_flags|=EFS_CHUNK_REC_F_CAPTURED_EPOCH;
    owner.ci=0;
    assert(stale_retry_owned(sent,11,&map,0,&cached));
    owner.ci=1;owner.gen=11;owner.put_seq=82;
    sent[0].chunk_index=1;sent[0].chunk_generation=11;sent[0].put_seq=82;
    assert(stale_retry_owned(sent,11,&map,0,&cached)&&attr_reads==1);
    k208_check();
    puts("K88 cbase: committed generation becomes base only for the same FileID; collisions forget PASS");
    puts("STALE recovery: authoritative pull, sent-object identity, owned unchanged-view reuse with fresh ADMITTED-ticket proof; changed epochs/mappings/identities replay and unknown authority refuses PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-stale-recovery-') as directory:
    p=Path(directory)/'test.c';p.write_text(source)
    command=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-O1','-g','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include')]
    command+=shlex.split(os.environ.get('WB_RUNTIME_CFLAGS',''))
    subprocess.run(command+[str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)
