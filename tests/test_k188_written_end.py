#!/usr/bin/env python3
"""K188 unit: a REPORT claims this client's own written end, and keeps claiming it until a REPORT applies it.

Executes the production claim, replay wrapper and written-end functions over a stub cache and a stub STALE
repull. A failed REPORT leaves the cache's ends alone, so the next claim is the same. A replay that finds the
higher record applied drops it from the snapshot; the next round, and a later REPORT, still claim its end: the
host completes an O_APPEND reservation only from a REPORT it answers OK, and only when that REPORT claims
offset+length. A file with no record left to send is owed nothing: its end would come back after another client's
truncate. A file with records and no known end gets no size record, so the server refuses the batch. The reset of an applied end is checked in test_client_memory.py.
"""
from pathlib import Path
import os, re, shlex, subprocess, tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K188_WRITE_SOURCE', root / 'src/client/write.c')).read_text()


def fn(name):
    m = re.search(r'^static [^\n;]*\b' + name + r'\([^;]+?\)\n\{', src, re.M)
    assert m, name
    return src[m.start():src.index('\n}', m.end()) + 2]


a = src.index('struct size_owed {')
owed = src[a:src.index('static struct size_owed **report_owed_find', a)]
owed += '\n'.join(fn(n) for n in ('report_owed_find', 'report_owed_add', 'report_owed_end', 'report_owed_clear',
                                  'report_owed_settle', 'report_written_end', 'report_claim_sizes'))
code = r'''
#include "efs/protocol.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
struct dirty_snap {uint64_t chunk_count; efs_ino_t *chunk_inos;};
struct report_held {efs_ino_t ino; uint32_t ci;};
static uint64_t ends[2][8];
static uint64_t dcache_written_end(efs_ino_t ino,uint32_t ci){assert((ino==7||ino==9)&&ci<8);return ends[ino==9][ci];}
static uint64_t report_snap_live(const struct dirty_snap *d){uint64_t n=0;for(uint64_t i=0;i<d->chunk_count;i++)n+=d->chunk_inos[i]!=0;return n;}
static int report_replay_stale(efs_ino_t ino){(void)ino;return 0;}
static int land=-1,replay_rc;
static int stale_repull_replay(struct dirty_snap *d,efs_ino_t ino,const struct efs_chunk_rec *r,const uint64_t *s,uint32_t cn){
 (void)ino;(void)r;(void)s;(void)cn;if(land>=0)d->chunk_inos[land]=0;return replay_rc;
}
''' + owed + fn('report_replay_snapshot') + r'''
int main(void){
 const uint64_t cs=131072,high=cs+4096;
 ends[0][0]=100;ends[0][1]=high;ends[0][2]=2*cs+5;ends[1][0]=7;
 struct efs_chunk_rec r[3]={{.ino=7,.chunk_index=0},{.ino=9,.chunk_index=0},{.ino=7,.chunk_index=1}};
 struct efs_ino_size_rec ir[3]={{.ino=7},{.ino=9},{.ino=11}};
 uint64_t cap[3]={1u<<20,1u<<20,1u<<20},seq[3]={0};
 /* Per file, the largest own end among the records carried: chunk 2 is held back, the cached 1 MiB and a file
  * with no record claim nothing. A failed REPORT changes nothing, so its retry claims the same. */
 for(int again=0;again<2;again++){
  report_claim_sizes(r,3,ir,cap,3);assert(ir[0].size==high&&ir[1].size==7&&ir[2].size==0);
 }
 /* The cached size only lowers a claim (this client's own truncate). */
 cap[0]=50;report_claim_sizes(r,3,ir,cap,3);assert(ir[0].size==50);cap[0]=1u<<20;
 /* A STALE round with nothing applied owes nothing. */
 efs_ino_t inos[3]={7,9,7};struct dirty_snap ds={3,inos};
 report_claim_sizes(r,3,ir,cap,3);
 assert(!report_replay_snapshot(&ds,0,r,seq,3,ir,3)&&!report_owed_end(7));
 /* The higher record of file 7 applies: its cache end is gone and it left the snapshot; the lower one is
  * re-sent alone and still claims the higher end, in this REPORT and in the next one. */
 land=2;replay_rc=EFS_ERR_BUSY;
 assert(report_replay_snapshot(&ds,0,r,seq,3,ir,3)==EFS_ERR_BUSY&&report_owed_end(7)==high);
 ends[0][1]=0;
 for(int again=0;again<2;again++){
  report_claim_sizes(r,2,ir,cap,3);assert(ir[0].size==high&&ir[1].size==7);
 }
 /* The cached size caps an owed end too. */
 cap[0]=200;report_claim_sizes(r,2,ir,cap,3);assert(ir[0].size==200);cap[0]=1u<<20;
 /* An applied REPORT: file 7 keeps its owed end while a unit of it is held back, and loses it with none. */
 struct report_held held={.ino=7};
 report_owed_settle(ir,3,NULL,&held,1);assert(report_owed_end(7)==high&&!report_owed_end(9));
 report_owed_settle(ir,3,NULL,NULL,0);assert(!g_size_owed);
 report_claim_sizes(r,2,ir,cap,3);assert(ir[0].size==100);
 /* Two files, and every record of file 9 applies in a round that then fails: nothing is left to carry its end, so
  * it is not owed, and a later 4 KiB of file 9, after another client's truncate, claims 4 KiB. */
 ends[0][0]=100;ends[1][0]=1u<<20;
 efs_ino_t two[2]={7,9};struct dirty_snap both={2,two};struct efs_chunk_rec q[2]={{.ino=7},{.ino=9}};
 ir[0]=(struct efs_ino_size_rec){.ino=7};ir[1]=(struct efs_ino_size_rec){.ino=9};
 cap[0]=cap[1]=1u<<20;assert(report_claim_sizes(q,2,ir,cap,2)==2&&ir[1].size==1u<<20);
 land=1;replay_rc=EFS_ERR_BUSY;
 assert(report_replay_snapshot(&both,0,q,seq,2,ir,2)==EFS_ERR_BUSY);
 assert(report_owed_end(7)==100&&!report_owed_end(9));
 ends[1][0]=4096;struct efs_ino_size_rec later={.ino=9};uint64_t lcap=1u<<20;
 assert(report_claim_sizes(&q[1],1,&later,&lcap,1)==1&&later.size==4096);
 /* A failed REPORT whose last record of a file was dropped since: settled at its end too. */
 two[0]=0;report_owed_settle(ir,2,&both,NULL,0);assert(!g_size_owed);
 /* Records and no end: that file's size record is left out, the others move up with their caps. A file with no
  * record keeps its size record (times), claiming nothing. */
 ends[0][0]=0;
 struct efs_ino_size_rec three[3]={{.ino=7},{.ino=9},{.ino=11,.mtime=5}};uint64_t c3[3]={10,20,30};
 assert(report_claim_sizes(q,2,three,c3,3)==2);
 assert(three[0].ino==9&&three[0].size==20&&c3[0]==20&&three[1].ino==11&&!three[1].size&&three[1].mtime==5&&c3[1]==30);
 puts("K188 written end: own end claimed, owed only while records remain, none without a known end PASS");return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k188-end-') as d:
    p = Path(d) / 'test.c'
    p.write_text(code)
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + cflags() + ['-std=gnu11', '-Wall', '-Wextra', '-Werror',
                   '-pthread', '-I' + str(root / 'include'), str(p), '-o', str(Path(d) / 'test')], check=True)
    subprocess.run(wrap() + [str(Path(d) / 'test')], check=True)
