#!/usr/bin/env python3
"""K38/W161 bound: a REPORT stops re-sending a record that lost twice unchanged.

Executes the production streak helpers of src/client/write.c
(report_streak_note, report_rec_stuck) over the rounds of one REPORT, then
checks that the STALE branch of report_dirty_ino_run drives them: it notes
every STALE round's records before the replay, and a rebuilt record the
bound flags is not sent, gets the inode's writeback error and releases its
identity (putid and slot), so the rest of its K32 unit can commit.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K38_BOUND_SOURCE', root/'src/client/write.c')).read_text()


def fn(name):
    m = re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{', src, re.M)
    assert m, name
    return src[m.start():src.index('\n}', m.end())+2]


a = src.index('struct report_streak {')
streak = src[a:src.index('\n};', a)+3]
code = r'''
#include "efs/protocol.h"
#include "efs/metadata.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
''' + streak + '\n' + '\n'.join(fn(n) for n in ['report_streak_cmp', 'report_streak_find',
    'report_streak_same', 'report_rec_lost_alone', 'report_streak_note', 'report_rec_stuck', 'report_round_sig', 'report_view_mix', 'report_no_progress']) + r'''
#define OLD 0xc289ull
#define NEW 0x244bull
static struct efs_chunk_rec rec(efs_ino_t ino,uint32_t ci,uint64_t gen,uint64_t base,uint32_t len)
{struct efs_chunk_rec r;memset(&r,0,sizeof(r));r.ino=ino;r.chunk_index=ci;r.chunk_generation=gen;
 r.base_gen=base;r.delta_off=len?100:0;r.delta_len=len;return r;}
/* one STALE round of records built while the table showed `committed` */
static void note(struct report_streak **st,uint32_t *n,const struct efs_chunk_rec *r,uint32_t cn,uint64_t committed)
{struct report_streak judged[4];
 for(uint32_t k=0;k<cn;k++)judged[k]=(struct report_streak){.ino=r[k].ino,.ci=r[k].chunk_index,.alone=report_rec_lost_alone(&r[k],committed)};
 if(cn)qsort(judged,cn,sizeof(*judged),report_streak_cmp);
 report_streak_note(st,n,r,cn,judged,cn);}
int main(void)
{
 struct report_streak *st=NULL;uint32_t n=0;
 /* stuck: span on a superseded base; bystander: same unit, committed base;
  * full: a full image on the same stale base; uncond: never stuck. */
 struct efs_chunk_rec sent[4]={rec(7,2033,0xa5,OLD,300),rec(7,2034,0xb1,NEW,0),
                               rec(7,2035,0xc1,OLD,0),rec(7,2036,0xd1,EFS_CHUNK_BASE_UNCOND,0)};
 /* round 1 STALE, rebuild unchanged: one loss is not yet a livelock */
 note(&st,&n,sent,4,NEW);
 assert(n==4&&!report_rec_stuck(st,n,&sent[0],NEW));
 /* round 2 STALE, rebuild unchanged again: stop sending it */
 note(&st,&n,sent,4,NEW);
 const struct report_streak *s=report_rec_stuck(st,n,&sent[0],NEW);
 assert(s&&s->stale==2&&s->ino==7&&s->ci==2033);
 assert(report_rec_stuck(st,n,&sent[2],NEW)); /* a full image on a moved base too */
 assert(!report_rec_stuck(st,n,&sent[1],NEW)); /* lost with its unit only */
 assert(!report_rec_stuck(st,n,&sent[3],NEW));
 /* the committed base caught up with the record: it can win, keep it */
 assert(!report_rec_stuck(st,n,&sent[0],OLD));
 /* a replay that changed the record (new object or new base) restarts the count */
 struct efs_chunk_rec moved=rec(7,2033,0xa6,NEW,300);
 assert(!report_rec_stuck(st,n,&moved,0x9999));
 struct efs_chunk_rec next[1]={moved};
 note(&st,&n,next,1,0x9999);
 assert(n==1&&st[0].stale==1&&!report_rec_stuck(st,n,&moved,0x9999));
 note(&st,&n,next,1,0x9999);
 assert(report_rec_stuck(st,n,&moved,0x9999));
 /* Retained node9901 TCP failure: full object gen == local table gen,
  * base zero. That table entry can be our unpublished PUT placeholder for
  * an authoritative absent row. Two unit STALE replies prove no own loss. */
 struct efs_chunk_rec placeholder=rec(7,57,0x9cf386ef7c2e7bd2ull,0,0);
 note(&st,&n,&placeholder,1,placeholder.chunk_generation);note(&st,&n,&placeholder,1,placeholder.chunk_generation);
 assert(!report_rec_stuck(st,n,&placeholder,placeholder.chunk_generation));
 /* K514: nor does a later row prove one: those two rounds do not count. */
 assert(!report_rec_stuck(st,n,&placeholder,0x1111));
 /* Real changed-base evidence still enforces the original two-round bound. */
 note(&st,&n,&placeholder,1,0x1111);note(&st,&n,&placeholder,1,0x1111);
 assert(report_rec_stuck(st,n,&placeholder,0x1111));
 /* a record absent from the last STALE round starts over */
 note(&st,&n,sent+1,1,NEW);
 assert(!report_rec_stuck(st,n,&moved,0x9999)&&!report_rec_stuck(st,n,&sent[0],NEW));
 note(&st,&n,NULL,0,0);
 assert(!n&&!st);
 free(st);
 /* B-1 (K122 round 5): a refusal that never changes. Round 1 is STALE: the
  * digest is new. The replay retained the owned record, so round 2 sends the
  * same records and is STALE again: same digest, the loop ends (two rounds,
  * not the deadline). Any change of a record (object, ticket, CAS base, delta
  * view, span) or of the set is another round. */
 struct efs_chunk_rec same[2]={rec(7,5,0xa5,EFS_CHUNK_BASE_UNCOND,0),rec(7,6,0xb5,3,200)};
 same[0].put_seq=81;same[1].put_seq=82;
 uint64_t prev=0,s1=report_round_sig(same,2),s2=report_round_sig(same,2);
 assert(s1&&s1!=prev&&s2==s1);
 struct efs_chunk_rec c[2];
 memcpy(c,same,sizeof(c));c[0].chunk_generation++;assert(report_round_sig(c,2)!=s1);
 memcpy(c,same,sizeof(c));c[1].put_seq++;assert(report_round_sig(c,2)!=s1);
 memcpy(c,same,sizeof(c));c[1].base_gen++;assert(report_round_sig(c,2)!=s1);
 memcpy(c,same,sizeof(c));c[0].delta_base_n++;assert(report_round_sig(c,2)!=s1);
 memcpy(c,same,sizeof(c));c[0].delta_base_seq++;assert(report_round_sig(c,2)!=s1);
 memcpy(c,same,sizeof(c));c[1].delta_len++;assert(report_round_sig(c,2)!=s1);
 assert(report_round_sig(same,1)!=s1&&report_round_sig(same+1,1)!=report_round_sig(same,1));
 /* The real decision (report_no_progress, report_view_mix as the loop calls them). A host that refuses the
  * same records against the same pulled state ends the loop on the second round; one that moves between rounds
  * (another writer's publish: generation, span count or newest span seq of any record's chunk) never trips it;
  * an empty rebuild never does (the seeds of the two hashes cancel: sig would equal the initial prev). */
 { const uint64_t seed=1469598103934665603ull;
   struct efs_chunk_entry ce;memset(&ce,0,sizeof(ce));ce.generation=9;ce.ndelta=1;ce.delta_seq=40;
   uint64_t vh=report_view_mix(seed,&ce),prev=0;
   assert(vh!=seed);
   struct efs_chunk_entry m=ce;m.generation++;assert(report_view_mix(seed,&m)!=vh);
   m=ce;m.ndelta++;assert(report_view_mix(seed,&m)!=vh);
   m=ce;m.delta_seq++;assert(report_view_mix(seed,&m)!=vh);
   /* constant refusal: 2 rounds */
   int rounds=0;
   for(;rounds<1000;){rounds++;if(report_no_progress(&prev,same,2,vh))break;}
   assert(rounds==2);
   /* the same records, the host moves every round: never */
   prev=0;rounds=0;m=ce;
   for(;rounds<1000;){rounds++;m.delta_seq++;if(report_no_progress(&prev,same,2,report_view_mix(seed,&m)))break;}
   assert(rounds==1000);
   /* the records move, the host does not: never */
   prev=0;rounds=0;memcpy(c,same,sizeof(c));
   for(;rounds<1000;){rounds++;c[0].put_seq++;if(report_no_progress(&prev,c,2,vh))break;}
   assert(rounds==1000);
   /* an empty rebuild with the initial view: no stop, at any round count, and it forgets the previous round */
   prev=0;assert(!report_no_progress(&prev,same,0,seed));assert(!report_no_progress(&prev,same,0,seed));
   assert(!report_no_progress(&prev,same,2,vh)); /* arms again */
   assert(!report_no_progress(&prev,same,0,seed)&&prev==0);
   assert(!report_no_progress(&prev,same,2,vh)); /* the empty round in between: not consecutive */
   /* BUSY between two STALE rounds: the loop zeroes prev (see the wiring assert); then equal digests are
    * the first round again, not the second */
   prev=0;assert(!report_no_progress(&prev,same,2,vh));prev=0; /* BUSY */
   assert(!report_no_progress(&prev,same,2,vh)); assert(report_no_progress(&prev,same,2,vh)); }
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k38-bound-') as d:
    p = Path(d)/'test.c'; p.write_text(code)
    cmd = shlex.split(os.getenv('CC', 'cc'))+['-std=gnu11', '-g', '-O1', '-Wall', '-Wextra', '-Werror',
        '-I'+str(root/'include')] + shlex.split(os.environ.get('WB_RUNTIME_CFLAGS', ''))
    subprocess.run(cmd+[str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)

# The REPORT loop drives the helpers: notes each STALE round before its replay,
# and drops a flagged record from the rebuild with a writeback error.
loop = fn('report_dirty_ino_run')
stale = loop[loop.index('if (rc == EFS_ERR_STALE) {'):]
note = stale.index('report_streak_note(&streaks, &nstreaks, crecs, cn, judged, nj);')
assert note < stale.index('report_replay_snapshot(&ds, only_ino, crecs, cseq, cn, irecs, in)'), 'streaks must be noted before the replay'
assert 'int rc=stale_repull_replay(ds,only_ino,crecs,cseq,cn);' in fn('report_replay_snapshot')
rebuild = stale[stale.index('report_rec_stuck(streaks, nstreaks, &crecs[cn], ce.generation)'):]
rebuild = rebuild[:rebuild.index('cn++;')]
for need in ('report-stuck ino=', 'wb_error_record_add(crecs[cn].ino)', 'dcache_identity_abandon(',
             'putid_drop_snapshot(', 'ds.chunk_inos[i] = 0;', 'continue;'):
    assert need in rebuild, need
assert 'free(streaks);' in loop
# K514: both builds, the first and the rebuild, hand their verdicts to the note (the rebuild is run by test_k122)
assert loop.count('judged[nj++]') == 2 and loop.count('qsort(judged') == 2
# the loop ends on a repeated digest, after the pull and rebuild (so the host's state is in it), before the
# next send; a non-STALE retry (BUSY, NET, ...) restarts the comparison
call = stale.index('if (report_no_progress(&prev_sig, crecs, cn, view_h)) {')
assert 'break; /* rc is the host' in stale[call:]
assert call > stale.index('report_replay_snapshot(') and call > stale.index('report_units_shape(')
assert 'view_h = report_view_mix(view_h, &ce);' in stale[:call]
retry = loop[loop.index('rc != EFS_ERR_NOT_FOUND)\n            break;'):]
assert 'prev_sig = 0;' in retry[:retry.index('report_retry_pause')], 'BUSY/NET resend must restart the no-progress compare'
print('K38 REPORT bound: two unchanged STALE rounds on a moved base stop the record; '
      'unit bystanders, UNCOND, caught-up base and changed records stay; no-progress exit, view hash, '
      'empty rebuild, BUSY restart; loop wiring PASS')
