#!/usr/bin/env python3
"""U1 N1/N2: a refused cache patch is a per-inode error, a refused steal is not.

Execute the production chunk_put_worker with the production per-inode
writeback error registry (open/sync/close descriptions). Two inodes are
refused by the cache at the same time on two threads: both inodes' own
descriptions must return the error at their next sync (the single sticky
writeback error of the FUSE pool can name only one inode), a description
opened later must not, and each error is reported once per description.
A steal refused after the patch was accepted (BUSY, NOMEM) leaves the bytes
dirty for the normal flush and records nothing. U1_REFUSAL_SOURCE substitutes
write.c for mutants.
"""
import dcache_own
from pathlib import Path
from put_worker_slice import inline_upload
import os
import re
import shlex
import subprocess
import tempfile
from sanitize_env import cflags, wrap

root = Path(__file__).resolve().parents[1]
text = Path(os.environ.get('U1_REFUSAL_SOURCE', root / 'src/client/write.c')).read_text()


def fn(name):
    m = re.search(r'^(?:static )?[^\n;(]*\b' + name + r'\([^;]*?\)\n\{', text, re.M)
    assert m, name
    return text[m.start():text.index('\n}', m.end()) + 2]


def block(name):
    a = text.index(name + ' {')
    a = text.rfind('\n', 0, a) + 1
    return text[a:text.index('\n};', a) + 3]


code = dcache_own.CREDIT + r'''
#include "client_internal.h"
__thread int efs_put_background; /* K531: put_ticket_owner.c's */
#include "efs/wb_recovery.h"
#include "efs/put_ticket.h"
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define WB_ERROR_BUCKETS 256
''' + block('struct wb_inode_error') + '\n' + block('struct efs_wb_description') + '\n' + block('struct chunk_put_job') + r'''
static pthread_mutex_t g_wb_error_mu = PTHREAD_MUTEX_INITIALIZER;
static struct wb_inode_error *g_wb_errors[WB_ERROR_BUCKETS];
static int steal_rc, steal_calls, put_calls;
static uint32_t data_chunk_size(void){return 128*1024;}
static int dcache_try_patch_run(efs_ino_t i,uint64_t off,uint32_t n,const uint8_t *p){(void)i;(void)off;(void)n;(void)p;return i==7||i==9?-1:0;}
static int dcache_steal_dirty(efs_ino_t i,uint32_t c,uint8_t **b,uint32_t *n,uint64_t *g,uint64_t *q,uint32_t *e,uint32_t *o,uint32_t *l,struct efs_chunk_entry *obs,int *h){
 (void)e;(void)i;(void)c;(void)b;(void)n;(void)g;(void)q;(void)o;(void)l;(void)obs;(void)h;steal_calls++;return steal_rc;}
static int dcache_put_now(efs_ino_t i,uint32_t c,const uint8_t *p,uint32_t n,uint64_t bg,uint64_t q,uint32_t end,uint32_t off,uint32_t len,const struct efs_chunk_entry *obs){
 (void)end;(void)i;(void)c;(void)p;(void)n;(void)bg;(void)q;(void)off;(void)len;(void)obs;put_calls++;return 0;}
static int dcache_flush_complete(struct chunk_put_job *j,uint8_t **c,uint32_t n){(void)j;(void)c;(void)n;put_calls++;return 0;}
''' + 'static __thread efs_ino_t t_give_back_drop;\n' + fn('wb_error_get') + '\n' + fn('wb_error_retire') + '\n' + fn('efs_wb_description_open') + '\n' + fn('efs_wb_description_close') + '\n' + fn('efs_wb_description_sync') + '\n' + fn('wb_error_record_lost') + '\n' + inline_upload(text) + fn('steal_and_put') + '\n' + fn('chunk_put_worker') + r'''
static void *refuse(void *arg){
 struct chunk_put_job *j=arg;static char buf[128*1024];
 j->buf=buf;j->offset=0;j->end=sizeof(buf);j->ci=0;chunk_put_worker(j);return NULL;
}
int main(void){
 struct efs_wb_description *a7=efs_wb_description_open(7),*b7=efs_wb_description_open(7),*a9=efs_wb_description_open(9),*a5=efs_wb_description_open(5);
 assert(a7&&b7&&a9&&a5);
 /* two inodes refused at once */
 struct chunk_put_job j7={.ino=7},j9={.ino=9};pthread_t t7,t9;
 assert(!pthread_create(&t7,NULL,refuse,&j7)&&!pthread_create(&t9,NULL,refuse,&j9));
 assert(!pthread_join(t7,NULL)&&!pthread_join(t9,NULL));
 assert(j7.rc==EFS_ERR_IO&&j9.rc==EFS_ERR_IO&&!steal_calls&&!put_calls);
 assert(efs_wb_description_sync(a7,0)!=0);   /* each inode's own fsync/close fails */
 assert(efs_wb_description_sync(a9,0)!=0);
 assert(efs_wb_description_sync(b7,0)!=0);   /* every description that never saw it */
 assert(efs_wb_description_sync(a7,0)==0);   /* reported once per description */
 assert(efs_wb_description_sync(a5,0)==0);   /* another inode is untouched */
 struct efs_wb_description *late=efs_wb_description_open(7);assert(late&&!efs_wb_description_sync(late,0));
 /* patch accepted, steal refused: the bytes stay dirty, nothing is recorded */
 struct chunk_put_job j5={.ino=5};
 steal_rc=EFS_ERR_BUSY;refuse(&j5);assert(j5.rc==EFS_OK&&steal_calls==1);
 steal_rc=EFS_ERR_NOMEM;refuse(&j5);assert(j5.rc==EFS_OK&&steal_calls==2);
 steal_rc=0;refuse(&j5);assert(j5.rc==EFS_OK&&steal_calls==3);
 assert(!efs_wb_description_sync(a5,0)&&!put_calls);
 efs_wb_description_close(a7);efs_wb_description_close(b7);efs_wb_description_close(a9);efs_wb_description_close(a5);efs_wb_description_close(late);
 puts("U1 refusal: two inodes refused at once each fail their own fsync; refused steal keeps bytes without an error PASS");
 return 0;
}
'''


def main():
    with tempfile.TemporaryDirectory(prefix='efs-u1-refusal-') as d:
        c = Path(d) / 'test.c'
        c.write_text(code)
        exe = Path(d) / 'test'
        cc = shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
            '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', '-I' + str(root / 'include'),
            '-I' + str(root / 'src/client'), str(c), '-o', str(exe)]
        subprocess.run(cc, check=True)
        subprocess.run(wrap() + [str(exe)], check=True)


if __name__ == '__main__':
    main()
