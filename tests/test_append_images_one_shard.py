#!/usr/bin/env python3
"""K199: an append transaction has no per-shard image bound, only the bound on its whole capture.

Compiles the production finish_execute (src/meta/append_plan.c) with recording
ops: 13 captured images on one shard are each prepared, then committed and
resolved; one image more than the whole capture may hold is refused before any
PREPARE. No public completion captures 13 images of one shard, so the capture
is built by hand.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile

root = Path(__file__).resolve().parents[1]
s = (root / 'src/meta/append_plan.c').read_text()


def cut(head, end):
    a = s.index(head)
    return s[a:s.index(end, a) + len(end)] + '\n'


code = r'''
#include "efs/meta_apply.h"
#include "efs/session.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int efs_lease_any(struct efs_kv *kv,efs_ino_t ino,uint64_t gen){(void)kv;(void)ino;(void)gen;abort();}
int efs_meta_pub_staged_past(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t off)
{(void)kv;(void)ino;(void)gen;(void)off;abort();}
int efs_meta_pub_claimed_past(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t epoch,uint64_t off)
{(void)kv;(void)ino;(void)gen;(void)epoch;(void)off;abort();}
''' + cut('struct finish_image {', '\n};') + cut('struct finish_capture {', '\n};') + \
    cut('static int finish_execute(', '\n}') + r'''
static unsigned prepared,decided,resolved,participants;
static int prepare(void *c,const struct efs_txid *t,const struct efs_txn_parts *p,const struct efs_meta_append_image *im){
    (void)c;(void)t;(void)p;assert(im->klen==11);prepared++;return EFS_OK;}
static int decide(void *c,const struct efs_txid *t,const struct efs_txn_parts *p,int d){
    (void)c;(void)t;assert(d==EFS_TXN_COMMIT);participants=p->n;decided++;return EFS_OK;}
static int resolve(void *c,const struct efs_txid *t,const struct efs_txn_parts *p,int d){
    (void)c;(void)t;(void)p;assert(d==EFS_TXN_COMMIT);resolved++;return EFS_OK;}
/* n images of one file on shard 1, the inode row first. */
static int run(uint32_t n){
    struct finish_capture c={.count=n};
    c.images=calloc(n,sizeof(*c.images));assert(c.images);
    for(uint32_t i=0;i<n;i++){
        struct finish_image *im=&c.images[i];
        im->key[1]=1;im->key[2]=i?EFS_KV_KIND_APPEND_RSV:EFS_KV_KIND_INODE;im->key[10]=42;
        im->klen=11;im->expected_len=EFS_TXN_ABSENT;im->op=EFS_TXN_DEL;
    }
    const struct efs_meta_append_ops ops={prepare,decide,resolve};
    struct efs_txid t={{1}};prepared=decided=resolved=participants=0;
    int rc=finish_execute(&c,&t,&ops,NULL);free(c.images);return rc;
}
int main(void){
    assert(run(13)==EFS_OK && prepared==13 && decided==1 && resolved==1 && participants==1);
    uint32_t most=EFS_META_LANES+4+EFS_META_APPEND_COMPLETE_MAX;
    assert(run(most)==EFS_OK && prepared==most);
    assert(run(most+1)==EFS_ERR_INVAL && !prepared && !decided && !resolved);
    printf("append images on one shard: 13 and %u prepared, committed and resolved; %u refused PASS\n",most,most+1);
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-images-') as d:
    d = Path(d)
    cc = shlex.split(os.environ.get('CC', 'cc'))
    flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-D_GNU_SOURCE', '-I' + str(root / 'include')]
    (d / 't.c').write_text(code)
    subprocess.run(cc + flags + [str(d / 't.c'), '-o', str(d / 't')], check=True)
    subprocess.run([str(d / 't')], check=True, timeout=30)
