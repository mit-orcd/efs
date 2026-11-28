#!/usr/bin/env python3
"""K188 unit: a REPORT claims this client's own written end; a granted append's end is owed until completed or closed.

Executes the production claim, replay wrapper and written-end functions over a stub cache and a stub STALE
repull. A failed REPORT leaves the cache's ends alone, so the next claim is the same. Without a granted append nothing
is owed: an end whose record a STALE round applied is not claimed again, so it cannot undo another client's truncate.
A granted append's end stays claimed after its record applies, because the host completes the reservation only from a
REPORT it answers OK that claims offset+length; this client's last release drops it. A file with records and no known
end has its records held back, and the rest of the REPORT goes. The reset of an applied end is checked in test_client_memory.py.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K188_WRITE_SOURCE', root / 'src/client/write.c')).read_text()


def fn(name):
    m = re.search(r'^(?:static )?[a-z][^\n;]*\b' + name + r'\([^;]+?\)\n\{', src, re.M)
    assert m, name
    return src[m.start():src.index('\n}', m.end()) + 2]


a = src.index('struct size_owed {')
owed = src[a:src.index('static struct size_owed **report_owed_find', a)]
owed += '\n'.join(fn(n) for n in ('report_owed_find', 'report_owed_unlink', 'efs_client_append_reserved',
                                  'efs_client_append_closed', 'report_owed_add', 'report_owed_end', 'report_owed_under',
                                  'report_owed_published', 'report_written_end', 'report_hold_file',
                                  'report_claim_sizes'))
code = r'''
#include "efs/protocol.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct dirty_snap {uint64_t chunk_count; efs_ino_t *chunk_inos;};
struct report_held {efs_ino_t ino; uint32_t ci;};
struct unit_sent {efs_ino_t ino;};
static uint64_t ends[2][8];
static uint64_t dcache_written_end(efs_ino_t ino,uint32_t ci){assert((ino==7||ino==9)&&ci<8);return ends[ino==9][ci];}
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
 in=report_claim_sizes(c,seq,&n,ir,cap,in,NULL,&nsent,&held,&nheld);assert(n==cn&&!nheld);return in;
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
  claim(r,3,ir,cap,3);assert(ir[0].size==high&&ir[1].size==7&&ir[2].size==0);
 }
 /* The cached size only lowers a claim (this client's own truncate). */
 cap[0]=50;claim(r,3,ir,cap,3);assert(ir[0].size==50);cap[0]=1u<<20;
 /* A same-file split with no append granted: chunk 1 applies in a STALE round, chunk 0 does not. The host took
  * chunk 1's size with it, so the next claim is chunk 0's own end: the higher one would undo a later truncate. */
 efs_ino_t inos[3]={7,9,7};struct dirty_snap ds={3,inos};
 claim(r,3,ir,cap,3);land=2;replay_rc=EFS_ERR_BUSY;
 assert(report_replay_snapshot(&ds,0,r,seq,3,ir,3)==EFS_ERR_BUSY&&!g_size_owed_n);
 ends[0][1]=0;claim(r,2,ir,cap,3);assert(ir[0].size==100);ends[0][1]=high;
 /* The same split with both chunks granted as one append: the higher end stays claimed with the lower record, in
  * this REPORT and in the next one, and the cached size caps it only above the open append. */
 efs_client_append_reserved(7,0,high);inos[2]=7;claim(r,3,ir,cap,3);land=2;
 assert(report_replay_snapshot(&ds,0,r,seq,3,ir,3)==EFS_ERR_BUSY&&report_owed_end(7)==high);
 ends[0][1]=0;
 for(int again=0;again<2;again++){claim(r,2,ir,cap,3);assert(ir[0].size==high&&ir[1].size==7);}
 cap[0]=200;claim(r,2,ir,cap,3);assert(ir[0].size==high);cap[0]=1u<<20;
 /* The last release drops it: the host completes the append from then on and another client may cut the file, so a
  * later flush claims its own bytes, and a STALE round claiming them records nothing. Another file's close, or a
  * second one, changes nothing. */
 efs_client_append_closed(9);assert(g_size_owed_n==1);
 efs_client_append_closed(7);efs_client_append_closed(7);assert(!g_size_owed_n);
 cap[0]=4096;claim(r,2,ir,cap,3);assert(ir[0].size==100);cap[0]=1u<<20;
 inos[0]=7;inos[1]=9;inos[2]=7;land=2;
 assert(report_replay_snapshot(&ds,0,r,seq,3,ir,3)==EFS_ERR_BUSY&&!g_size_owed_n);
 /* An O_APPEND of file 7 granted [0, 128 KiB): its record applies in a round answered STALE. The end stays owed with
  * no record left, and a later flush claims it although the cached size has since answered the unmoved 4 KiB. The OK
  * answer to that claim completes the append, and the end is gone. */
 ends[0][0]=cs;ends[1][0]=7;
 efs_ino_t two[2]={7,9};struct dirty_snap both={2,two};struct efs_chunk_rec q[2]={{.ino=7},{.ino=9}};
 efs_client_append_reserved(7,0,cs);
 ir[0]=(struct efs_ino_size_rec){.ino=7};ir[1]=(struct efs_ino_size_rec){.ino=9};
 cap[0]=cap[1]=1u<<20;assert(claim(q,2,ir,cap,2)==2&&ir[0].size==cs);
 land=0;assert(report_replay_snapshot(&both,0,q,seq,2,ir,2)==EFS_ERR_BUSY&&report_owed_end(7)==cs);
 ends[0][0]=4096;struct efs_ino_size_rec later={.ino=7};uint64_t lcap=4096;
 assert(claim(q,1,&later,&lcap,1)==1&&later.size==cs);
 /* An answer for another file's records completes nothing of file 7. */
 report_owed_published(&q[1],1,&later,1);assert(report_owed_end(7)==cs);
 report_owed_published(q,1,&later,1);assert(!g_size_owed_n);
 lcap=4096;assert(claim(q,1,&later,&lcap,1)==1&&later.size==4096);
 /* Two appends: an OK claim short of the second keeps the entry; the claim that reaches it removes it. */
 efs_client_append_reserved(7,0,cs);efs_client_append_reserved(7,cs,2*cs);
 later.size=cs;report_owed_published(q,1,&later,1);assert(g_size_owed_n==1&&report_owed_end(7)==cs);
 later.size=2*cs;report_owed_published(q,1,&later,1);assert(!g_size_owed_n);
 /* The host resolves only the first 32 files of a REPORT: the 33rd keeps its claim. */
 {struct efs_chunk_rec many[34]={{0}};struct efs_ino_size_rec mi[34]={{0}};
  for(int k=0;k<34;k++){efs_ino_t ino=100+(k?k-1:0);many[k].ino=ino;mi[k].ino=ino;mi[k].size=cs;
   efs_client_append_reserved(ino,0,cs);} /* record 0 and 1 are one file: 33 files */
  report_owed_published(many,34,mi,34);
  assert(g_size_owed_n==1&&report_owed_end(132)==cs&&!report_owed_end(100));
  report_owed_published(&many[33],1,&mi[33],1);assert(!g_size_owed_n);}
 /* A size is never recorded for a file without a grant. */
 report_owed_add(7,cs);assert(!g_size_owed_n);
 /* Under an open append the cached size cannot lower an owed end, above it the cache still does. */
 efs_client_append_reserved(7,0,cs);report_owed_add(7,1u<<20);lcap=4096;
 assert(claim(q,1,&later,&lcap,1)==1&&later.size==cs);
 lcap=2*cs;assert(claim(q,1,&later,&lcap,1)==1&&later.size==2*cs);
 /* An end owed from before a cut does not survive the next grant above the new end. */
 efs_client_append_reserved(7,0,4096);assert(!report_owed_end(7));
 efs_client_append_closed(7);assert(!g_size_owed_n);
 /* Records and no end (committed or their slot reused since the snapshot): that file's records are held and its units
  * stay pending; the other files' records, units and sizes go. Its size record stays at 0 for a rebuilt REPORT. */
 ends[0][0]=ends[0][1]=0;ends[1][0]=4096;
 {struct efs_chunk_rec c[4]={{.ino=7,.chunk_index=0},{.ino=9},{.ino=7,.chunk_index=1},{.ino=9,.chunk_index=0}};
  uint64_t cq[4]={70,90,71,91};struct unit_sent u[3]={{7},{9},{7}};uint32_t n=4,nu=3,nheld=1;
  struct report_held *held=calloc(1,sizeof(*held));held[0]=(struct report_held){11,3};
  struct efs_ino_size_rec three[3]={{.ino=7},{.ino=9},{.ino=11,.mtime=5}};uint64_t c3[3]={10,20,30};
  assert(report_claim_sizes(c,cq,&n,three,c3,3,u,&nu,&held,&nheld)==3);
  assert(n==2&&c[0].ino==9&&c[1].ino==9&&cq[0]==90&&cq[1]==91&&nu==1&&u[0].ino==9);
  assert(nheld==3&&held[0].ino==11&&held[1].ino==7&&held[1].ci==0&&held[2].ino==7&&held[2].ci==1);
  assert(three[0].ino==7&&!three[0].size&&three[1].size==20&&c3[1]==20&&three[2].ino==11&&!three[2].size&&three[2].mtime==5);
  /* The rebuilt REPORT carries the file again with an end: claimed. */
  ends[0][0]=100;c3[0]=1u<<20;assert(claim(q,1,three,c3,1)==1&&three[0].size==100);free(held);}
 puts("K188 written end: own end claimed, a granted append's owed until completed or closed, no-end records held PASS");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k188-end-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-pthread', '-I' + str(root / 'include'), str(p), '-o', str(Path(d) / 'test')], check=True)
    subprocess.run(wrap() + [str(Path(d) / 'test')], check=True)
