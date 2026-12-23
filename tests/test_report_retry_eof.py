#!/usr/bin/env python3
"""Two REPORT/fsync attempts claim this client's written end, never a committed EOF.

Executes the production snapshot, repair and claim blocks. RPC, local lookup
and the cache's written end are adapters; this does not simulate the server's
publication. W100: a missing staged row never turns a server EOF into a claim.
K188: nor does a larger one. Set W100_SOURCE_REF=c3d8ee560 for the
original-code negative control.
"""
from pathlib import Path
import os,re,shlex,subprocess,tempfile
root=Path(__file__).resolve().parents[1]
ref=os.environ.get('W100_SOURCE_REF')
source_file=os.environ.get('W100_SOURCE_FILE')
s=Path(source_file).read_text() if source_file else (subprocess.check_output(['git','show',ref+':src/client/write.c'],text=True,cwd=root) if ref else (root/'src/client/write.c').read_text())
a=s.index('    for (uint32_t r = 0; r < n_repair; r++)');b=s.index('    /* A flush of a clean fd',a);repair=s[a:b]
a=s.index('    for (uint64_t i = 0; i <= ds.ino_mask; i++)',s.index('static int report_dirty_ino_run('));b=s.index('    /* Every chunk rec travels',a);snapshot=s[a:b]
def fn(name):
    m=re.search(r'^static [^\n;]*\b'+name+r'\([^;]+?\)\n\{',s,re.M)
    return s[m.start():s.index('\n}',m.end())+2] if m else ''
claim=''
if 'struct size_owed {' in s:
    i=s.index('struct size_owed {');claim=s[i:s.index('static struct size_owed **report_owed_find',i)]
    if 'struct cut_carried {' in s:
        i=s.index('struct cut_carried {');claim+=s[i:s.index('};',i)+3]
    claim+='\n'.join(fn(n) for n in ('report_owed_find','report_owed_claim','report_written_end','cut_carried_cmp','report_hold_file','report_ino_cmp','report_hold_unsized','report_repair_add','report_cut_files','report_size_hash','report_claim_sizes'))
    claim+='\nstatic __attribute__((unused)) size_t *owed_n(void){return &g_size_owed_n;}\n'
code=r'''
#include "efs/protocol.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#define EFS_REPORT_REPAIR_MAX 1
static uint32_t t_report_unsized;
struct {struct efs_export export;efs_export_id_t export_id;} g_client;
struct unit_sent {efs_ino_t ino; uint32_t lo, hi;}; struct report_held {efs_ino_t ino; uint32_t ci; int gone; int first;};
static int present,rpc_error;
static uint64_t server_eof,own_end;
static struct efs_inode staged;
int efs_export_get_inode(struct efs_export *ex,efs_ino_t ino,struct efs_inode *out){(void)ex;(void)ino;if(!present)return -1;*out=staged;return 0;}
/* K224: write.c's locked table read; the locking is test_report_snapshot_locks.py's. */
static __attribute__((unused)) int report_get_inode(efs_ino_t only,efs_ino_t ino,struct efs_inode *out){(void)only;return efs_export_get_inode(&g_client.export,ino,out);}
int efs_client_rpc_getattr(efs_export_id_t ex,efs_ino_t ino,struct efs_inode *out){(void)ex;if(rpc_error)return rpc_error;*out=(struct efs_inode){.ino=ino,.size=server_eof};return EFS_OK;}
/* Match stat_ino's real adopt-on-miss side effect. */
static int __attribute__((unused)) efs_client_stat_ino(efs_ino_t ino,struct efs_inode *out){int rc=efs_client_rpc_getattr(0,ino,out);if(!rc){staged=*out;present=1;}return rc;}
static int efs_client_mtime_is_pinned(efs_ino_t ino){(void)ino;return 0;}
static __attribute__((unused)) unsigned data_chunk_size(void){return 131072;}
static __attribute__((unused)) void efs_client_published_round(void){}
static __attribute__((unused)) void unit_gate_cut(uint64_t f){(void)f;}
static __attribute__((unused)) uint64_t efs_client_lost_byte(efs_ino_t i){(void)i;return UINT64_MAX;}
static __attribute__((unused)) uint64_t efs_client_published(efs_ino_t i,uint64_t *lost){(void)i;*lost=UINT64_MAX;return 0;}
struct report_held;
static __attribute__((unused)) void report_cut_units(struct efs_chunk_rec *c,uint64_t *s,uint32_t *n,const struct efs_ino_size_rec *ir,uint32_t in,struct report_held **h,uint32_t *nh)
{(void)c;(void)s;(void)n;(void)ir;(void)in;(void)h;(void)nh;} /* no publication unit here */
struct cut_carried;
static __attribute__((unused)) uint64_t dcache_unpublished_from(efs_ino_t i,uint64_t from,uint64_t upto,
 const struct cut_carried *car,uint32_t n){(void)i;(void)from;(void)upto;(void)car;(void)n;return UINT64_MAX;}
static __attribute__((unused)) uint64_t dcache_written_end(efs_ino_t ino,uint32_t ci){assert(ino==42&&ci==64);return own_end;}
''' + claim + r'''
#define NONE UINT64_MAX
/* The claimed size, or NONE when the file's records do not ship (no size record, or held back). */
static uint64_t attempt(void) {
struct efs_chunk_rec crecs[1]={{.ino=42,.chunk_index=64}};
struct efs_ino_size_rec irecs[1]={{0}};
uint64_t caps[1]={0},*icap=caps;(void)icap;
efs_ino_t repair[1]={42};uint32_t n_repair=1,cn=1,in=0;efs_ino_t gone[1];uint32_t n_gone=0;
uint64_t cseq[1]={0};struct unit_sent *usent=NULL;struct report_held *uheld=NULL;uint32_t nusent=0,nuheld=0;
/* Ordinary retry snapshot runs before repair. */
uint64_t keys[1]={42};struct {uint64_t ino_mask,*ino_keys;} ds={0,keys};efs_ino_t only_ino=42;
'''+snapshot+r'''
if(in)n_repair=0;
'''+repair+r'''
if(rpc_error==EFS_ERR_NOT_FOUND)assert(cn==1&&!in&&!nuheld); /* K231: the server has no such file: the record ships, the member skips it */
else if(rpc_error)assert(!cn&&!in&&nuheld==1&&uheld[0].ino==42&&uheld[0].ci==64); /* K231: no size record, no chunk record: held, never shipped */
else if(!cn)assert(nuheld==1&&uheld[0].ino==42&&uheld[0].ci==64&&in==1&&!irecs[0].size);
free(uheld);
return in && cn ? irecs[0].size : NONE;
}
int main(void){
 own_end=8388609;
 /* A missing row: the claim is the written end whatever the server's EOF, and nothing is adopted. */
 server_eof=0;assert(attempt()==8388609);assert(attempt()==8388609);assert(!present);
 server_eof=8519680;assert(attempt()==8388609);assert(!present);
 /* Transient RPC failure: no size record, so the records are held (K231), none ships. */
 rpc_error=EFS_ERR_BUSY;assert(attempt()==NONE);assert(!present);rpc_error=0;
 /* NOT_FOUND: the file is gone; its record ships without a size and the member skips it. */
 rpc_error=EFS_ERR_NOT_FOUND;assert(attempt()==NONE);rpc_error=0;
 /* No written end known: the file's records are held back; never the server's EOF. */
 own_end=0;assert(attempt()==NONE);assert(attempt()==NONE);assert(!present);
 /* Nor with a local row. */
 staged=(struct efs_inode){.ino=42,.size=16777216};present=1;assert(attempt()==NONE);own_end=8388609;
 /* A local row only caps the claim: larger cached (before another client's truncate) is not claimed. */
 assert(attempt()==8388609);
 staged.size=4096;assert(attempt()==4096);
 puts("REPORT EOF: written end claimed, stale server and cached sizes ignored, unknown end held, RPC failure ships none PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-report-retry-') as d:
 p=Path(d)/'test.c';p.write_text(code)
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-pthread','-I'+str(root/'include'),str(p),'-o',str(p.with_suffix(''))],check=True)
 subprocess.run([str(p.with_suffix(''))],check=True)
