#!/usr/bin/env python3
"""K500/K514: a record must not be judged stuck for STALE rounds it did not lose on its own.

The record goes on row 7 and is sent unchanged in two STALE rounds; then another mount's object reaches the export
table before the rebuild (a second mount publishes a chunk while this mount's ticket is admitted: arm (2) of
tests/test_k501_late_image.c on claude/fix-k501). Arms: whole, a whole write() replayed once, lost with its unit (K500: the record now carries the upload's
base); span, the same with a span record (K514); own, two rounds built while the table showed our own object. Controls
in every arm: a record that loses twice on a base that is not the row's is still given up. Real upload record,
stale_retry_owned(), streak functions, report_rec_stuck() and the STALE rebuild block, cut from write.c by text.

usage: test_k500_stuck_whole.py [write.c]   (another tree's write.c as a control)"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
from sanitize_env import cflags, wrap  # noqa: E402
text = Path(sys.argv[1] if len(sys.argv) > 1 else root / 'src/client/write.c').read_text()


def fn(name):
    m = re.search(r'^static [^\n;{]*\b' + name + r'\([^;{]+?\)\n\{', text, re.M)
    assert m, name
    return text[m.start():text.index('\n}', m.end()) + 2]


def struct(name):
    start = text.index('struct ' + name + ' {\n')
    return text[start:text.index('\n};', start) + 3]


at = text.index('int replay_rc = report_replay_snapshot(&ds')
start = text.index('crecs[cn].ino = ds.chunk_inos[i];', at)
rebuild = text[start:text.index('if (stuck) {', start)]

# K514: the verdict of the round that was built goes with the note
new = 'report_rec_lost_alone(' in text
note = ('struct report_streak judged[1]={{.ino=rec.ino,.ci=rec.chunk_index,'
        '.alone=report_rec_lost_alone(&rec,seen)}};report_streak_note(&streaks,&nstreaks,&rec,1,judged,1);'
        if new else 'report_streak_note(&streaks,&nstreaks,&rec,1);')
names = ['rec_ticket', 'putid_note', 'putid_fill', 'dcache_object_of', 'report_fill_owned', 'dcache_base_gen_of',
         'dcache_cycle_sent', 'stale_retry_owned', 'report_streak_cmp', 'report_streak_find', 'report_streak_same',
         'report_streak_note'] + (['report_rec_lost_alone'] if new else []) + ['report_rec_stuck']

code = r'''
#include "client_internal.h"
#include "efs/put_ticket.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define DCACHE_NR 32
#define PUTID_TOMB UINT64_MAX
''' + '\n'.join(map(struct, ['put_id', 'dcache_ent', 'report_streak', 'stale_retry_view'])) + r'''
static struct put_id owned;
static struct dcache_ent slot;
static unsigned have_owned;
static uint64_t g_putid_live;
static pthread_mutex_t g_putid_mu=PTHREAD_MUTEX_INITIALIZER,mu=PTHREAD_MUTEX_INITIALIZER;
static struct put_id *putid_find(efs_ino_t ino,uint32_t ci) {
 return have_owned && owned.ino==ino && owned.ci==ci ? &owned : NULL;
}
static struct put_id *putid_insert_slot(efs_ino_t ino,uint32_t ci) {(void)ino;(void)ci;have_owned=1;return &owned;}
static void dcache_ensure(void) {}
static uint32_t dcache_slot(efs_ino_t ino,uint32_t ci) {(void)ino;(void)ci;return 0;}
static pthread_mutex_t *dcache_mu(uint32_t i) {(void)i;return &mu;}
static struct dcache_ent *dcache_find_meta(uint32_t i,efs_ino_t ino,uint32_t ci) {
 (void)i;return slot.ino==ino && slot.ci==ci ? &slot : NULL;
}
static void putid_miss_note(efs_ino_t ino,uint32_t ci,const efs_node_id_t *nodes) {(void)ino;(void)ci;(void)nodes;}
static void report_retry_without_identity(efs_ino_t ino,uint32_t ci) {(void)ino;(void)ci;}
static uint64_t dcache_object_seq_of(efs_ino_t ino,uint32_t ci) {(void)ino;(void)ci;return 0;}
static void cbase_apply(struct efs_chunk_rec *r) {(void)r;} /* changes only a base of 0 */
static uint64_t report_view_mix(uint64_t h,const struct efs_chunk_entry *ce) {(void)ce;return h;}
void efs_client_put_done(efs_ino_t ino,uint32_t ci,uint64_t object) {(void)ino;(void)ci;(void)object;}
static int span_refused(const struct efs_chunk_rec *r,const struct efs_chunk_entry *ce) {(void)r;(void)ce;return 0;}
int efs_client_put_retry_admitted(efs_ino_t ino,uint32_t ci,uint64_t object,uint64_t put_seq) {
 (void)ino;(void)ci;(void)object;(void)put_seq;return 1;
}
int efs_client_rpc_writer_view(efs_ino_t ino,uint64_t gen,uint32_t ci,struct efs_msg_inode_writer_view_reply *out) {
 (void)ino;(void)ci;memset(out,0,sizeof(*out));out->generation=gen;return EFS_OK;
}
''' + '\n'.join(fn(n) for n in names) + r'''
static efs_node_id_t nodes[3]={1,2,3};
static uint8_t checksums[3][EFS_SUM_SIZE];
static struct report_streak *streaks;
static uint32_t nstreaks;
/* The STALE round's rebuild of one record against the row the table shows now. */
static struct efs_chunk_rec build(uint64_t row, int *given_up) {
 efs_ino_t inos[1]={42};uint32_t idxs[1]={0},cn=0;
 struct {efs_ino_t *chunk_inos;uint32_t *chunk_idxs;} ds={inos,idxs};
 struct efs_chunk_rec crecs[1];uint64_t cseq[1],view_h=0,epoch_max=0;
 memset(crecs,0,sizeof(crecs));*given_up=0;
 for(uint32_t i=0;i<1;i++){
  struct efs_chunk_entry ce;memset(&ce,0,sizeof(ce));ce.generation=row;
  memcpy(ce.fragment_nodes,nodes,sizeof(nodes));
  ''' + rebuild + r'''
  *given_up=stuck!=NULL;
 }
 (void)view_h;(void)epoch_max;
 return crecs[0];
}
/* Two STALE rounds that send the record unchanged, built while the table showed `seen`, then a rebuild that sees
 * `row`. Returns 1 when it is given up. */
static int rounds(uint32_t span, uint64_t entry_base, uint64_t seen, uint64_t row, uint64_t want_base) {
 struct efs_put_ticket t={.object=20,.id={.seq=120},.inode_gen=5,.fragment_len=64,.member_mask=7};
 struct efs_chunk_entry then;memset(&then,0,sizeof(then));then.generation=seen;
 free(streaks);streaks=NULL;nstreaks=0;have_owned=0;
 putid_note(42,0,20,4,nodes,checksums,0,span,0,0,NULL,7,&t); /* the upload, built on row 7 */
 memset(&slot,0,sizeof(slot));slot.ino=42;slot.base_gen=entry_base;
 int up=0;struct efs_chunk_rec was;memset(&was,0,sizeof(was));
 for(int r=0;r<2;r++){
  struct efs_chunk_rec rec=build(seen,&up);assert(!up);
  dcache_cycle_sent(&rec,4);
  assert(rec.base_gen==want_base);
  if(r) /* byte-equal across the rounds: the streak is about one record */
   assert(rec.chunk_generation==was.chunk_generation && rec.base_gen==was.base_gen &&
          rec.delta_off==was.delta_off && rec.delta_len==was.delta_len);
  was=rec;
  if(seen==want_base || want_base==EFS_CHUNK_BASE_UNCOND){
   struct stale_retry_view view;memset(&view,0,sizeof(view));
   assert(stale_retry_owned(&rec,4,&then,0,&view)==1); /* kept: another chunk of its unit lost */
  }
  ''' + note + r'''
 }
 struct efs_chunk_rec rec=build(row,&up);
 assert(rec.chunk_generation==20 && rec.base_gen==want_base);
 return up;
}
int main(int argc,char **argv) {
 const char *arm=argc>1?argv[1]:"whole";
 assert(rounds(10,EFS_CHUNK_BASE_UNCOND,9,9,7)==1);
 assert(rounds(0,7,9,9,7)==1);
 assert(rounds(0,7,7,7,7)==0);
 int up=!strcmp(arm,"span") ? rounds(10,7,7,9,7) : !strcmp(arm,"own") ? rounds(0,7,20,9,7)
        : rounds(0,EFS_CHUNK_BASE_UNCOND,7,9,WHOLE_BASE);
 printf("%s: %s\n",arm,up?"given up (EIO)":"sent again");
 return up;
}
'''
# devel rebuilds a whole entry's record with the entry's unconditional base; with K500 it is the upload's
prefill = 'dcache_base_gen_of' in rebuild.split('report_fill_owned')[0]
code = code.replace('WHOLE_BASE', 'EFS_CHUNK_BASE_UNCOND' if prefill else '7')
with tempfile.TemporaryDirectory(prefix='efs-k500-stuck-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    exe = str(p.with_suffix(''))
    subprocess.run(shlex.split(os.getenv('CC', 'cc')) + ['-std=gnu11', '-g', '-O1', '-w', '-pthread'] + cflags() + [
                   '-I' + str(root / 'include'), '-I' + str(root / 'src/client'), str(p), '-o', exe], check=True)
    sys.exit(any([subprocess.run(wrap() + [exe, arm]).returncode for arm in ('whole', 'span', 'own')]))
