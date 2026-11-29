#!/usr/bin/env python3
"""K201 unit: a REPORT's claimed size never covers a byte this client accepted, has not stored, and no published size
covers yet (rule a, D70).

Runs the production claim functions and efs_dcache_discard_dirty over a stub cache. The two queries the rule needs
are stubbed here: dcache_unstored_from(ino, from), the lowest accepted byte at or past `from` that is not stored
(UINT64_MAX none), and report_published_size(ino). A change that names them differently adapts this file.

Without the rule `extension`, `middle`, `short-landing`, `discard` and the two `held` blocks (rule a2 only; a fallback
to a1 changes those alone) fail. `below-published` and `truncate` are guards: they pass without it. Every failing check
is listed. Not covered here: how the cut is computed from the real cache, a granted append's owed end (undecided), a
file written by several clients, a partly applied REPORT, and anything mounted.
"""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile

from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
src = Path(os.environ.get('K201_WRITE_SOURCE', root / 'src/client/write.c')).read_text()


def fn(name):
    m = re.search(r'^(?:static )?[a-z][^\n;]*\b' + name + r'\([^;]+?\)\n\{', src, re.M)
    assert m, name
    return src[m.start():src.index('\n}', m.end()) + 2]


a = src.index('struct size_owed {')
product = src[a:src.index('static struct size_owed **report_owed_find', a)]
product += '\n'.join(fn(n) for n in (
    'report_owed_find', 'report_owed_unlink', 'efs_client_append_reserved', 'efs_client_append_closed',
    'report_owed_claim', 'report_written_end', 'report_hold_file', 'report_claim_sizes',
    'efs_dcache_discard_dirty'))
code = r'''
#include "efs/protocol.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CS 131072ull
#define DCACHE_SLOTS 8u
#define UNUSED __attribute__((unused))
struct report_held {efs_ino_t ino; uint32_t ci;};
struct unit_sent {efs_ino_t ino; uint32_t lo, hi; uint64_t version;};
/* One cache entry per chunk: len bytes accepted, wend this client's written end, stored the bytes a PUT landed. */
struct dcache_ent {efs_ino_t ino; uint32_t ci, len, wend, stored; int dirty; struct dcache_ent *next;};
static struct {struct dcache_ent e[DCACHE_SLOTS];} g_dcache;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t *dcache_mu(uint32_t s){(void)s;return &mu;}
static void dcache_ensure(void){}
static void dcache_log_discard(const struct dcache_ent *e,const char *c){(void)e;(void)c;}
static void dcache_note_dirty_bytes(int64_t d){(void)d;}
static void dcache_dirty_unlink(struct dcache_ent *e,uint32_t s){(void)e;(void)s;}
static void dcache_pin_release(struct dcache_ent *e){(void)e;}
static uint64_t published[2];
static struct dcache_ent *entry(efs_ino_t ino,uint32_t ci){
 for(uint32_t s=0;s<DCACHE_SLOTS;s++)if(g_dcache.e[s].ino==ino&&g_dcache.e[s].ci==ci)return &g_dcache.e[s];
 return NULL;
}
static uint64_t dcache_written_end(efs_ino_t ino,uint32_t ci){
 struct dcache_ent *e=entry(ino,ci);return e&&e->wend?ci*CS+e->wend:0;
}
static UNUSED uint64_t dcache_unstored_from(efs_ino_t ino,uint64_t from){
 uint64_t low=UINT64_MAX;
 for(uint32_t s=0;s<DCACHE_SLOTS;s++){struct dcache_ent *e=&g_dcache.e[s];
  if(e->ino!=ino||!e->dirty||e->ci*CS+e->len<=from)continue;
  uint64_t at=e->ci*CS+e->stored;if(at<from)at=from;if(at<low)low=at;}
 return low;
}
static UNUSED uint64_t report_published_size(efs_ino_t ino){return published[ino==9];}
''' + product + r'''
static const char *what;static unsigned failures;
#define CHECK(x) do{if(!(x)){printf("K201 FAIL %s: %s\n",what,#x);failures++;}}while(0)
/* Chunk ci of ino: len bytes accepted, the first `stored` of them landed; dirty while any is not. */
static void chunk(efs_ino_t ino,uint32_t ci,uint32_t len,uint32_t stored){
 for(uint32_t s=0;s<DCACHE_SLOTS;s++)if(!g_dcache.e[s].ino){
  g_dcache.e[s]=(struct dcache_ent){ino,ci,len,len,stored,stored<len,NULL};return;}
 assert(0);
}
struct round {struct efs_chunk_rec c[8];uint64_t seq[8],cap[2];uint32_t n,nsent,nheld;struct efs_ino_size_rec ir[2];
 struct unit_sent sent[8];struct report_held *held;};
static void begin(const char *name){what=name;memset(&g_dcache,0,sizeof(g_dcache));published[0]=published[1]=0;
 efs_client_append_closed(7);}
/* A REPORT carrying the landed chunks `ci` of file 7 (each its own unit) and chunk 0 of file 9. */
static void report(struct round *r,const uint32_t *ci,uint32_t n){
 free(r->held);memset(r,0,sizeof(*r));
 if(!entry(9,0))chunk(9,0,4096,4096);
 for(uint32_t i=0;i<n;i++){r->c[i].ino=7;r->c[i].chunk_index=ci[i];r->sent[i]=(struct unit_sent){7,ci[i],ci[i],i+1};}
 r->c[n].ino=9;r->sent[n]=(struct unit_sent){9,0,0,99};r->n=r->nsent=n+1;
 r->ir[0].ino=7;r->ir[1].ino=9;r->cap[0]=r->cap[1]=1ull<<30;
 uint32_t files=report_claim_sizes(r->c,r->seq,&r->n,r->ir,r->cap,2,r->sent,&r->nsent,&r->held,&r->nheld);
 CHECK(files==2&&r->ir[1].ino==9&&r->ir[1].size==4096); /* the other file is never touched */
}
static int carries(const struct round *r,uint32_t ci){
 for(uint32_t i=0;i<r->n;i++)if(r->c[i].ino==7&&r->c[i].chunk_index==ci)return 1;
 return 0;
}
static int unit(const struct round *r,uint32_t ci){
 for(uint32_t i=0;i<r->nsent;i++)if(r->sent[i].ino==7&&r->sent[i].lo==ci)return 1;
 return 0;
}
int main(void){
 struct round r={0};const uint32_t high[2]={1,2},one[1]={1};
 /* A new file: chunk 0 not stored, chunks 1 and 2 landed. A second mount, or any reader after a killed writer,
  * must never see a size past byte 0. */
 begin("extension");chunk(7,0,CS,0);chunk(7,1,CS,CS);chunk(7,2,CS,CS);report(&r,high,2);
 CHECK(r.ir[0].size==0);
 begin("held");chunk(7,0,CS,0);chunk(7,1,CS,CS);chunk(7,2,CS,CS);report(&r,high,2);
 CHECK(!carries(&r,1)&&!carries(&r,2));CHECK(!unit(&r,1)&&!unit(&r,2));CHECK(r.nheld==2);
 CHECK(r.n==1&&r.c[0].ino==9&&r.nsent==1&&r.sent[0].ino==9); /* only the other file's go */
 /* The shape of the ior runs: a stored chunk, a lost one, a stored one. The size stops at the lost chunk, and
  * what lies below it still goes. */
 const uint32_t ends[2]={0,2};
 begin("middle");chunk(7,0,CS,CS);chunk(7,1,CS,0);chunk(7,2,CS,CS);report(&r,ends,2);
 CHECK(r.ir[0].size==CS&&carries(&r,0)&&unit(&r,0));
 begin("middle-held");chunk(7,0,CS,CS);chunk(7,1,CS,0);chunk(7,2,CS,CS);report(&r,ends,2);
 CHECK(!carries(&r,2)&&!unit(&r,2)&&r.nheld==1&&r.held[0].ci==2);
 /* The same chunks below a published size (an overwrite, or a hole): nothing is held, the size stays what the
  * written ends say. */
 begin("below-published");published[0]=4*CS;chunk(7,0,CS,0);chunk(7,1,CS,CS);chunk(7,2,CS,CS);report(&r,high,2);
 CHECK(carries(&r,1)&&carries(&r,2)&&unit(&r,1)&&unit(&r,2)&&!r.nheld&&r.ir[0].size==3*CS);
 /* Chunk 1 landed with 100 bytes and 4096 were written: the landed part goes and the size stops at its end. */
 const uint32_t both[2]={0,1};
 begin("short-landing");chunk(7,0,CS,CS);chunk(7,1,4096,100);report(&r,both,2);
 CHECK(r.ir[0].size==CS+100&&carries(&r,0)&&carries(&r,1));
 /* This client's own truncate still lowers the claim. */
 begin("truncate");chunk(7,0,CS,CS);chunk(7,1,CS,CS);
 report(&r,one,1);r.cap[0]=50;
 {uint32_t files=report_claim_sizes(r.c,r.seq,&r.n,r.ir,r.cap,2,r.sent,&r.nsent,&r.held,&r.nheld);
  CHECK(files==2&&r.ir[0].size==50);}
 /* The forced unmount gives chunk 0 up, then reports once more: still nothing past byte 0. */
 begin("discard");chunk(7,0,CS,0);chunk(7,1,CS,CS);chunk(7,2,CS,CS);
 efs_dcache_discard_dirty("unit");assert(!entry(7,0)->dirty);
 report(&r,high,2);CHECK(r.ir[0].size==0);
 report(&r,high,2);CHECK(r.ir[0].size==0); /* and it stays so */
 free(r.held);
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
