#!/usr/bin/env python3
"""Atomic memory-KV batch work scales with items, not unrelated store bytes.

Compile the actual backend with allocation shims; no production fault hook.
Every possible staging allocation is failed in turn, checking full-store
rollback and no leaked allocations. Duplicate-key ordering is exercised too.
"""
import os
from pathlib import Path
import subprocess
import tempfile
from sanitize_env import cflags, wrap

ROOT = Path(__file__).resolve().parents[1]
CODE = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static size_t calls, live;
static long fail_at = -1;
static void *work_malloc(size_t n) {
    if ((long)calls++ == fail_at) return NULL;
    void *p = malloc(n); if (p) live++; return p;
}
static void *work_calloc(size_t n, size_t z) {
    if ((long)calls++ == fail_at) return NULL;
    void *p = calloc(n,z); if (p) live++; return p;
}
static void work_free(void *p) { if (p) { assert(live); live--; } free(p); }
#define malloc work_malloc
#define calloc work_calloc
#define free work_free
#include "@SOURCE@"
#undef malloc
#undef calloc
#undef free

struct digest { uint64_t hash; size_t n; };
static int digest_cb(void *u, const uint8_t *k,uint32_t kl,const uint8_t *v,uint32_t vl) {
    struct digest *d=u; d->n++;
    d->hash=(d->hash^kl)*1099511628211ull;
    for(uint32_t i=0;i<kl;i++) d->hash=(d->hash^k[i])*1099511628211ull;
    d->hash=(d->hash^vl)*1099511628211ull;
    for(uint32_t i=0;i<vl;i++) d->hash=(d->hash^v[i])*1099511628211ull;
    return 0;
}
static struct digest snapshot(struct efs_kv *kv) {
    struct digest d={1469598103934665603ull,0};
    assert(efs_kv_scan(kv,digest_cb,&d)==EFS_OK); return d;
}
static void unchanged(struct efs_kv *kv,struct digest d,size_t allocations) {
    struct digest got=snapshot(kv);
    assert(d.n==got.n && d.hash==got.hash && allocations==live);
}
static int unrelated_cb(void *u,const uint8_t *k,uint32_t kl,const uint8_t *v,uint32_t vl) {
    size_t *n=u;
    if(k[0]==128) {
        assert(kl==3 && k[1]<8 && vl==9 && !memcmp(v,"unrelated",9));
        (*n)++;
    }
    return 0;
}
static struct efs_kv *fixture(void) {
    struct efs_kv *kv=efs_kv_mem_create(); assert(kv);
    for(unsigned i=0;i<2048;i++) {
        uint8_t k[3]={128,(uint8_t)(i>>8),(uint8_t)i};
        assert(efs_kv_put(kv,k,sizeof(k),(const uint8_t *)"unrelated",9)==EFS_OK);
    }
    assert(efs_kv_put(kv,(const uint8_t *)"a",1,(const uint8_t *)"old",3)==EFS_OK);
    assert(efs_kv_put(kv,(const uint8_t *)"c",1,(const uint8_t *)"keep",4)==EFS_OK);
    return kv;
}
static void expect(struct efs_kv *kv,const char *key,const char *want) {
    uint8_t v[32]; uint32_t n=sizeof(v);
    int rc=efs_kv_get(kv,(const uint8_t *)key,strlen(key),v,&n);
    if(!want) assert(rc==EFS_ERR_NOT_FOUND);
    else assert(rc==EFS_OK && n==strlen(want) && !memcmp(v,want,n));
}
int main(void) {
    struct efs_kv_item it[]={
        {EFS_KV_PUT,(const uint8_t *)"a",1,(const uint8_t *)"first",5},
        {EFS_KV_DEL,(const uint8_t *)"a",1,NULL,0},
        {EFS_KV_DEL,(const uint8_t *)"absent",6,NULL,0},
        {EFS_KV_PUT,(const uint8_t *)"a",1,(const uint8_t *)"last",4},
        {EFS_KV_PUT,(const uint8_t *)"b",1,(const uint8_t *)"new",3},
        {EFS_KV_DEL,(const uint8_t *)"b",1,NULL,0},
        {EFS_KV_PUT,(const uint8_t *)"empty",5,NULL,0},
    };
    const uint32_t n=sizeof(it)/sizeof(it[0]);
    struct efs_kv *kv=fixture(); size_t staged;
    uint64_t batches=efs_kv_mem_batches(kv);
    calls=0;
    assert(efs_kv_batch(kv,it,n)==EFS_OK);
    staged=calls;
    fprintf(stderr,"batch staging allocations=%zu, items=%u, unrelated=2048\n",staged,n);
    assert(staged<=1+3*n); /* No unrelated record may be copied. */
    expect(kv,"a","last"); expect(kv,"b",NULL); expect(kv,"c","keep");
    expect(kv,"empty",""); expect(kv,"absent",NULL);
    assert(efs_kv_mem_batches(kv)==batches+1);
    size_t unrelated=0;
    assert(efs_kv_scan(kv,unrelated_cb,&unrelated)==EFS_OK && unrelated==2048);
    efs_kv_mem_free(kv); assert(!live);
    for(size_t f=0;f<staged;f++) {
        kv=fixture(); struct digest before=snapshot(kv); size_t l=live;
        calls=0; fail_at=f;
        assert(efs_kv_batch(kv,it,n)==EFS_ERR_NOMEM);
        fail_at=-1; unchanged(kv,before,l);
        efs_kv_mem_free(kv); assert(!live);
    }
    kv=fixture(); struct digest before=snapshot(kv); size_t l=live;
    uint8_t old_op=it[n-1].op; it[n-1].op=255;
    assert(efs_kv_batch(kv,it,n)==EFS_ERR_INVAL);
    unchanged(kv,before,l); it[n-1].op=old_op;
    assert(efs_kv_mem_fail_next_batch(kv)==EFS_OK);
    assert(efs_kv_batch(kv,it,n)==EFS_ERR_IO); unchanged(kv,before,l);
    assert(efs_kv_batch(kv,it,n)==EFS_OK);
    efs_kv_mem_free(kv); assert(!live);
    puts("memory KV batch: bounded allocation work, ordered duplicates, atomic rollback PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-kv-batch-work-') as tmp:
    source = Path(tmp) / 'test.c'
    source.write_text(CODE.replace('@SOURCE@', str(ROOT / 'src/kv/kv_mem.c')))
    binary = source.with_suffix('')
    subprocess.run([os.environ.get('CC', 'cc')] + cflags() + ['-std=c99', '-Wall', '-Wextra',
                    '-Werror', '-I' + str(ROOT / 'include'), str(source),
                    '-o', str(binary)], check=True)
    subprocess.run(wrap() + [str(binary)], check=True, timeout=10)
