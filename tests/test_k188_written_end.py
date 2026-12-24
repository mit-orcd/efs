#!/usr/bin/env python3
"""K188/K194 unit: a REPORT claims this client's own written end; an applied claim of an append is owed with its epoch.

Executes the production claim, replay wrapper and written-end functions over a stub cache and a stub STALE
repull. A failed REPORT leaves the cache's ends alone, so the next claim is the same. Without a granted append nothing
is owed: an end whose record a STALE round applied is not claimed again, so it cannot undo another client's truncate.
With a granted append, what was claimed travels beside the size, uncapped, with the grant's content epoch; the host
takes it only for a file still at that epoch. A grant of a newer epoch starts the entry over, and this client's last
release drops it. A file with records and no known end has its records held back, and the rest of the REPORT goes. The
reset of an applied end is checked in test_client_memory.py.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K188_WRITE_SOURCE', root / 'src/client/write.c')).read_text()
# Count record-key inspections, rather than elapsed time: the former quadratic
# implementation makes N*N visits even though it reads each cache end only once.
src = src.replace('crecs[c].ino', 'record_ino(&crecs[c])')
src = src.replace('calloc(slots, sizeof(*index))', '(index_allocs++, fail_index ? NULL : calloc(slots, sizeof(*index)))')
src = src.replace('uint32_t cn = *pcn, mine = 0', 'hold_calls++; uint32_t cn = *pcn, mine = 0')


def fn(name):
    m = re.search(r'^(?:static )?[a-z][^\n;]*\b' + name + r'\([^;]+?\)\n\{', src, re.M)
    if not m and name == 'report_size_hash':
        return ''
    assert m, name
    return src[m.start():src.index('\n}', m.end()) + 2]


a = src.index('struct size_owed {')
owed = src[a:src.index('static struct size_owed **report_owed_find', a)]
a = src.index('struct cut_carried {')
owed += src[a:src.index('};', a) + 3]
owed += '\n'.join(fn(n) for n in ('report_owed_find', 'report_owed_unlink', 'efs_client_append_reserved',
                                  'efs_client_append_closed', 'report_owed_keep', 'report_owed_claim',
                                  'report_written_end', 'cut_carried_cmp', 'report_hold_file', 'report_cut_files',
                                  'report_size_hash', 'report_claim_sizes'))
code = r'''
#include "efs/protocol.h"
#include "efs/delegation.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* A replay re-observes the authority of the sent snapshot. */
struct efs_delegation_view { int owner, phase; uint64_t grant; };
static struct efs_delegation_view snapshot_view = {.phase=EFS_DELEG_SHARED};
static int efs_client_publication_id(uint64_t seq, struct efs_opid *id)
{ assert(seq==1); *id=(struct efs_opid){.session_epoch=3,.seq=seq}; return EFS_OK; }
#define efs_client_delegation_view_retry efs_client_delegation_view
static int efs_client_delegation_view(efs_ino_t ino, uint64_t gen, const struct efs_opid *id,
                                      struct efs_delegation_view *view)
{ (void)ino; (void)gen; assert(id->session_epoch==3); *view=snapshot_view; return EFS_OK; }
struct dirty_snap {uint64_t chunk_count; efs_ino_t *chunk_inos;};
struct report_held {efs_ino_t ino; uint32_t ci; int gone; int first;};
struct unit_sent {efs_ino_t ino; uint32_t lo, hi;};
static uint64_t record_visits, cache_reads, index_allocs, hold_calls;
static int scaling, fail_index;
static efs_ino_t record_ino(const struct efs_chunk_rec *r){record_visits++;return r->ino;}
static uint64_t ends[2][8];
static uint64_t dcache_written_end(efs_ino_t ino,uint32_t ci){cache_reads++;if(scaling)return ino*100+ci;assert((ino==0||ino==7||ino==9)&&ci<8);return ends[ino==9][ci];}
static unsigned data_chunk_size(void){return 131072;}
static void efs_client_published_round(void){}
static void unit_gate_cut(uint64_t f){(void)f;}
static uint64_t efs_client_lost_byte(efs_ino_t i){(void)i;return UINT64_MAX;}
static uint64_t efs_client_published(efs_ino_t i,uint64_t *lost){(void)i;*lost=UINT64_MAX;return 0;}
struct report_held;
static __attribute__((unused)) void report_cut_units(struct efs_chunk_rec *c,uint64_t *s,uint32_t *n,const struct efs_ino_size_rec *ir,uint32_t in,struct report_held **h,uint32_t *nh)
{(void)c;(void)s;(void)n;(void)ir;(void)in;(void)h;(void)nh;} /* no publication unit here */
struct cut_carried;
static uint64_t dcache_unpublished_from(efs_ino_t i,uint64_t from,uint64_t upto,
 const struct cut_carried *car,uint32_t n){(void)i;(void)from;(void)upto;(void)car;(void)n;return UINT64_MAX;}
static uint64_t report_snap_live(const struct dirty_snap *d){uint64_t n=0;for(uint64_t i=0;i<d->chunk_count;i++)n+=d->chunk_inos[i]!=0;return n;}
static int report_replay_stale(efs_ino_t ino){(void)ino;return 0;}
static int land=-1,replay_rc;
static int stale_repull_replay(struct dirty_snap *d,efs_ino_t ino,const struct efs_chunk_rec *r,const uint64_t *s,uint32_t cn){
 (void)ino;(void)r;(void)s;(void)cn;if(land>=0)d->chunk_inos[land]=0;return replay_rc;
}
''' + owed + fn('report_replay_snapshot') + r'''
/* The claim over a copy of the records, for the cases where every file has an end: nothing may be held. */
static uint32_t claim(const struct efs_chunk_rec *r,uint32_t cn,struct efs_ino_size_rec *ir,uint64_t *cap,uint32_t in){
 struct efs_chunk_rec c[40];uint64_t seq[40]={0};struct report_held *held=NULL;uint32_t nheld=0,nsent=0,n=cn;
 assert(cn<=40);memcpy(c,r,cn*sizeof(*c));
 in=report_claim_sizes(c,seq,&n,ir,cap,in,NULL,&nsent,&held,&nheld);assert(n==cn&&!nheld);
 /* K190: a host may excuse a refused record whose written_len the file's size covers, so it is never below the own
  * written end in the chunk: that end, or 0 (the whole chunk) with no end or no memory for the claim's index. */
 for(uint32_t k=0;k<n;k++){
  uint64_t end=ends[c[k].ino==9][c[k].chunk_index],want=end&&!fail_index?end-(uint64_t)c[k].chunk_index*131072:0;
  assert(c[k].written_len==want);}
 return in;
}
int main(void){
 const uint64_t cs=131072,high=cs+4096;
 ends[0][0]=100;ends[0][1]=high;ends[0][2]=2*cs+5;ends[1][0]=7;
 struct efs_chunk_rec r[3]={{.ino=7,.chunk_index=0},{.ino=9,.chunk_index=0},{.ino=7,.chunk_index=1}};
 struct efs_ino_size_rec ir[3]={{.ino=7},{.ino=9},{.ino=11}};
 uint64_t cap[3]={1u<<20,1u<<20,1u<<20},seq[3]={0};
 /* Per file, the largest own end among the records carried: chunk 2 is held back, the cached 1 MiB and a file
  * with no record claim nothing. A failed REPORT changes nothing, so its retry claims the same. */
 for(int again=0;again<2;again++){
  fail_index=again;
  claim(r,3,ir,cap,3);assert(ir[0].size==high&&ir[1].size==7&&ir[2].size==0);
 }
 fail_index=0;
 /* The cached size only lowers a claim (this client's own truncate). */
 cap[0]=50;claim(r,3,ir,cap,3);assert(ir[0].size==50);cap[0]=1u<<20;
 /* A same-file split with no append granted: chunk 1 applies in a STALE round, chunk 0 does not. The host took
  * chunk 1's size with it, so the next claim is chunk 0's own end: the higher one would undo a later truncate. */
 efs_ino_t inos[3]={7,9,7};struct dirty_snap ds={3,inos};
 claim(r,3,ir,cap,3);land=2;replay_rc=EFS_ERR_BUSY;
 assert(report_replay_snapshot(&ds,0,r,seq,3,ir,3)==EFS_ERR_BUSY&&!g_size_owed_n);
 ends[0][1]=0;claim(r,2,ir,cap,3);assert(ir[0].size==100);ends[0][1]=high;
 /* The same split with both chunks granted as one append: the higher end is owed beside the lower record's own, in
  * this REPORT and in the next one, with the grant's epoch, and the cached size caps only the written end. */
 efs_client_append_reserved(7,3);inos[2]=7;claim(r,3,ir,cap,3);assert(!ir[0].owed_end&&!ir[0].owed_epoch);land=2;
 assert(report_replay_snapshot(&ds,0,r,seq,3,ir,3)==EFS_ERR_BUSY&&g_size_owed_n==1);
 ends[0][1]=0;
 for(int again=0;again<2;again++){claim(r,2,ir,cap,3);
  assert(ir[0].size==100&&ir[0].owed_end==high&&ir[0].owed_epoch==3&&ir[1].size==7&&!ir[1].owed_end);}
 cap[0]=50;claim(r,2,ir,cap,3);assert(ir[0].size==50&&ir[0].owed_end==high);cap[0]=1u<<20;
 /* Another file's close changes nothing. */
 efs_client_append_closed(9);assert(g_size_owed_n==1);
 /* The last release drops it: the host completes the append from then on, so a later flush claims its own bytes, and
  * a STALE round claiming them records nothing. A second close changes nothing. */
 efs_client_append_closed(7);efs_client_append_closed(7);assert(!g_size_owed_n);
 claim(r,2,ir,cap,3);assert(ir[0].size==100&&!ir[0].owed_end);
 inos[0]=7;inos[1]=9;inos[2]=7;land=2;
 assert(report_replay_snapshot(&ds,0,r,seq,3,ir,3)==EFS_ERR_BUSY&&!g_size_owed_n);
 /* An O_APPEND of file 7: its record applies in a round answered STALE. The end stays owed with that record gone,
  * and a later flush of other bytes sends it, although the cached size has since answered the unmoved 4 KiB. */
 ends[0][0]=cs;ends[1][0]=7;
 efs_ino_t two[2]={7,9};struct dirty_snap both={2,two};struct efs_chunk_rec q[2]={{.ino=7},{.ino=9}};
 efs_client_append_reserved(7,3);
 ir[0]=(struct efs_ino_size_rec){.ino=7};ir[1]=(struct efs_ino_size_rec){.ino=9};
 cap[0]=cap[1]=1u<<20;assert(claim(q,2,ir,cap,2)==2&&ir[0].size==cs&&!ir[0].owed_end);
 land=0;assert(report_replay_snapshot(&both,0,q,seq,2,ir,2)==EFS_ERR_BUSY);
 ends[0][0]=4096;struct efs_ino_size_rec later={.ino=7};uint64_t lcap=4096;
 assert(claim(q,1,&later,&lcap,1)==1&&later.size==4096&&later.owed_end==cs&&later.owed_epoch==3);
 /* Another grant at the same epoch keeps it. A grant after a cut (newer epoch) drops it, and an answer still to come
  * for the round claimed before that grant raises nothing. A late reply of an older grant changes nothing. */
 efs_client_append_reserved(7,3);assert(claim(q,1,&later,&lcap,1)==1&&later.owed_end==cs);
 efs_client_append_reserved(7,4);
 land=0;both.chunk_inos[0]=7;assert(report_replay_snapshot(&both,0,q,seq,2,ir,2)==EFS_ERR_BUSY);
 efs_client_append_reserved(7,3);
 assert(claim(q,1,&later,&lcap,1)==1&&later.size==4096&&!later.owed_end&&!later.owed_epoch);
 land=0;both.chunk_inos[0]=7;assert(report_replay_snapshot(&both,0,q,seq,2,&later,1)==EFS_ERR_BUSY);
 assert(claim(q,1,&later,&lcap,1)==1&&later.owed_end==4096&&later.owed_epoch==4);
 /* An owed end alone is enough to send a file whose cache has no end for its record. */
 ends[0][0]=0;assert(claim(q,1,&later,&lcap,1)==1&&!later.size&&later.owed_end==4096);
 efs_client_append_closed(7);assert(!g_size_owed_n);
 /* A size is never recorded for a file without a grant. */
 uint64_t ep;assert(!report_owed_claim(7,cs,&ep)&&!ep);report_owed_keep(7);assert(!g_size_owed_n);
 /* Records and no end (committed or their slot reused since the snapshot): that file's records are held and its units
  * stay pending; the other files' records, units and sizes go. Its size record stays at 0 for a rebuilt REPORT. */
 for(int failure=0;failure<2;failure++){
 fail_index=failure;ends[0][0]=ends[0][1]=0;ends[1][0]=4096;
 {struct efs_chunk_rec c[4]={{.ino=7,.chunk_index=0},{.ino=9},{.ino=7,.chunk_index=1},{.ino=9,.chunk_index=0}};
  uint64_t cq[4]={70,90,71,91};struct unit_sent u[3]={{.ino=7},{.ino=9},{.ino=7}};uint32_t n=4,nu=3,nheld=1;
  struct report_held *held=calloc(1,sizeof(*held));held[0]=(struct report_held){11,3,0,0};
  struct efs_ino_size_rec three[3]={{.ino=7},{.ino=9},{.ino=11,.mtime=5}};uint64_t c3[3]={10,20,30};
  assert(report_claim_sizes(c,cq,&n,three,c3,3,u,&nu,&held,&nheld)==3);
  assert(n==2&&c[0].ino==9&&c[1].ino==9&&cq[0]==90&&cq[1]==91&&nu==1&&u[0].ino==9);
  assert(nheld==3&&held[0].ino==11&&held[1].ino==7&&held[1].ci==0&&held[2].ino==7&&held[2].ci==1);
  assert(three[0].ino==7&&!three[0].size&&three[1].size==20&&c3[1]==20&&three[2].ino==11&&!three[2].size&&three[2].mtime==5);
  /* The rebuilt REPORT carries the file again with an end: claimed. */
  ends[0][0]=100;c3[0]=1u<<20;assert(claim(q,1,three,c3,1)==1&&three[0].size==100);free(held);}
 }
 fail_index=0;
 /* Empty and duplicate/zero inode rows preserve their ordinary wire order.
  * Duplicate no-end rows must not attempt a second (zero-length) hold. */
 for(int failure=0;failure<2;failure++){
  fail_index=failure;ends[0][0]=0;
  struct efs_chunk_rec c[2]={{.ino=0},{.ino=7}};uint64_t sq[2]={10,70};
  struct efs_ino_size_rec sizes[4]={{.ino=0},{.ino=7},{.ino=0},{.ino=7}};
  uint64_t caps[4]={10,20,30,40};struct report_held *h=NULL;uint32_t nh=0,ns=0,nc=2;
  record_visits=cache_reads=index_allocs=hold_calls=0;
  assert(!report_claim_sizes(c,sq,&nc,NULL,NULL,0,NULL,&ns,&h,&nh));
  assert(nc==2&&!nh&&!record_visits&&!cache_reads&&!index_allocs);
  assert(report_claim_sizes(c,sq,&nc,sizes,caps,4,NULL,&ns,&h,&nh)==4);
  assert(!nc&&nh==2&&h[0].ino==0&&h[1].ino==7&&hold_calls==2);
  for(unsigned k=0;k<4;k++)assert(sizes[k].ino==(k%2?7:0)&&!sizes[k].size&&caps[k]==10*(k+1));
  free(h);
  ends[0][0]=99;
  struct efs_chunk_rec zero={.ino=0};struct efs_ino_size_rec zr[2]={{.ino=0},{.ino=0}};
  uint64_t zcap[2]={50,70};assert(claim(&zero,1,zr,zcap,2)==2&&zr[0].size==50&&zr[1].size==70);
 }
 fail_index=0;
 /* Unsorted, interleaved records and reversed inode order: aggregate by key,
  * refresh after a retry, preserve size order, and visit records linearly. */
 {enum {N=2048};struct efs_chunk_rec *c=calloc(2*N,sizeof(*c));
  struct efs_ino_size_rec *sizes=calloc(N,sizeof(*sizes));uint64_t *caps=calloc(N,sizeof(*caps));
  uint64_t *seqs=calloc(2*N,sizeof(*seqs));struct report_held *held=NULL;uint32_t nh=0,ns=0;
  assert(c&&sizes&&caps&&seqs);scaling=1;
  for(int retry=0;retry<2;retry++){
   for(unsigned k=0;k<N;k++){
    sizes[k].ino=N-k;caps[k]=UINT64_MAX;
    c[k]=(struct efs_chunk_rec){.ino=k+1,.chunk_index=retry+1};
    c[N+k]=(struct efs_chunk_rec){.ino=N-k,.chunk_index=retry+3};
   }
   uint32_t nc=2*N;record_visits=cache_reads=0;
   assert(report_claim_sizes(c,seqs,&nc,sizes,caps,N,NULL,&ns,&held,&nh)==N);
   assert(nc==2*N&&!nh&&record_visits<=4*N&&cache_reads==2*N);
   for(unsigned k=0;k<N;k++)assert(sizes[k].ino==N-k&&sizes[k].size==(N-k)*100+retry+3);
   printf("E1 retry=%d files=%d records=%d record_visits=%llu baseline=%d\n",retry,N,2*N,(unsigned long long)record_visits,N*2*N);
  }
  free(c);free(sizes);free(caps);free(seqs);free(held);scaling=0;
 }
 puts("K188 written end: own end claimed, an applied append claim owed with its epoch, no-end records held, "
      "K190 written_len PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k188-end-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-pthread', '-I' + str(root / 'include'), str(p), '-o', str(Path(d) / 'test')], check=True)
    subprocess.run(wrap() + [str(Path(d) / 'test')], check=True)
