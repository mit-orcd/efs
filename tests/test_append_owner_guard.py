#!/usr/bin/env python3
"""K129 round 3: the append session-owner image is a shared guard, nothing else is.

host_append_image_payload (raft_host.c) must choose EFS_TXN_GUARD_VALUE for the
per-shard session row rewritten with its own bytes (the owner image every append
reservation and REPORT retire prepares first) and EFS_TXN_EXCL_VALUE for every
other image, including a session row that CHANGES (a real update stays exclusive).
As an exclusive intent the owner image made the session's own transactions on
different files answer each other BUSY, a REPORT for seconds on a healthy
cluster (docs/status/2026-11/k129-idle-appender-20261112.md, round 3).

K132 adds the utimens (mtime) owner image to the same routing; K128 batches it: host_mtime_prepare must
buffer in the per-group batch, sending an unchanged session row as EFS_TXN_GUARD_VALUE and every other image as EXCL_VALUE.
"""
from pathlib import Path
import re, subprocess, tempfile
import csrc
s = csrc.module('raft_host')
a = s.index('static int host_owner_row_unchanged(')
b = s.index('static int host_append_image_payload(')
own = s[a:s.index('\n}', a) + 2]
fn = own + s[b:s.index('\n}', b) + 2]
code = r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define EFS_OK 0
#define EFS_ERR_INVAL -1
#define EFS_TXN_EXCL_VALUE 7
#define EFS_TXN_GUARD_VALUE 13
#define EFS_TXN_EXCL_VALUE_ONCE 14
#define EFS_TXN_GUARD_VALUE_ONCE 15
#define EFS_TXN_PUT 0
#define EFS_TXN_DEL 1
#define EFS_TXN_ABSENT UINT32_MAX
#define EFS_KV_KIND_SESS_LOCAL 14
#define EFS_KV_KIND_INODE 2
struct efs_meta_append_image {uint8_t key[64];uint32_t klen,expected_len,new_len;int op;uint8_t expected[1024],value[1024];};
static void wr32be(uint8_t *p,uint32_t v){p[0]=(uint8_t)(v>>24);p[1]=(uint8_t)(v>>16);p[2]=(uint8_t)(v>>8);p[3]=(uint8_t)v;}
static int enc_calls;
static int efs_txn_encode_excl_value(uint8_t *out,uint32_t cap,uint32_t *len,const uint8_t *e,uint32_t en,int op,const uint8_t *v,uint32_t vn){
 (void)cap;(void)e;(void)en;(void)op;(void)v;(void)vn;enc_calls++;out[0]=0xEE;*len=1;return EFS_OK;}
'''+fn+r'''
int main(void){
 uint8_t pay[2048];uint32_t pn=0;int kind=0;
 struct efs_meta_append_image im={.klen=31,.op=EFS_TXN_PUT,.expected_len=16,.new_len=16};
 im.key[2]=EFS_KV_KIND_SESS_LOCAL;
 for(int i=0;i<16;i++)im.expected[i]=im.value[i]=(uint8_t)(i+1);
 assert(host_append_image_payload(&im,0,pay,sizeof(pay),&pn,&kind)==EFS_OK);
 assert(kind==EFS_TXN_GUARD_VALUE && pn==20 && pay[3]==16 && !memcmp(pay+4,im.expected,16) && !enc_calls); /* owner image: guard */
 im.value[5]^=1;kind=0;
 assert(host_append_image_payload(&im,0,pay,sizeof(pay),&pn,&kind)==EFS_OK && kind==EFS_TXN_EXCL_VALUE && enc_calls==1); /* a changing session row stays exclusive */
 im.value[5]^=1;im.key[2]=EFS_KV_KIND_INODE;kind=0;
 assert(host_append_image_payload(&im,0,pay,sizeof(pay),&pn,&kind)==EFS_OK && kind==EFS_TXN_EXCL_VALUE && enc_calls==2); /* other rows: exclusive */
 im.key[2]=EFS_KV_KIND_SESS_LOCAL;im.op=EFS_TXN_DEL;kind=0;
 assert(host_append_image_payload(&im,0,pay,sizeof(pay),&pn,&kind)==EFS_OK && kind==EFS_TXN_EXCL_VALUE && enc_calls==3); /* delete: exclusive */
 im.op=EFS_TXN_PUT;im.expected_len=EFS_TXN_ABSENT;kind=0;
 assert(host_append_image_payload(&im,0,pay,sizeof(pay),&pn,&kind)==EFS_OK && kind==EFS_TXN_EXCL_VALUE && enc_calls==4); /* absent expectation: exclusive */
  /* K205: the reservation's "once" forms follow the same routing. */
 im.expected_len=16;kind=0;
 assert(host_append_image_payload(&im,1,pay,sizeof(pay),&pn,&kind)==EFS_OK && kind==EFS_TXN_GUARD_VALUE_ONCE && pn==20);
 im.key[2]=EFS_KV_KIND_INODE;kind=0;
 assert(host_append_image_payload(&im,1,pay,sizeof(pay),&pn,&kind)==EFS_OK && kind==EFS_TXN_EXCL_VALUE_ONCE && enc_calls==5);
 return 0;}
'''
# K128: utimens prepares through the batched host_mtime_prepare (struct host_mtime_ctx, buffered in a TXN_BATCH);
# the kind chosen for each image is recorded where the PREPARE is packed.
ma = s.index('struct host_mtime_ctx {')
mb = s.index('static int host_regular_mtime(', ma)
mfn = s[ma:mb]
mcode = r'''
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define EFS_OK 0
#define EFS_ERR_INVAL -1
#define EFS_TXN_EXCL_VALUE 7
#define EFS_TXN_GUARD_VALUE 13
#define EFS_TXN_EXCL_VALUE_ONCE 14
#define EFS_TXN_GUARD_VALUE_ONCE 15
#define EFS_TXN_REDUCE_OPID_ONCE 16
#define EFS_TXN_PUT 0
#define EFS_TXN_DEL 1
#define EFS_TXN_ABSENT UINT32_MAX
#define EFS_KV_KIND_SESS_LOCAL 14
#define EFS_KV_KIND_INODE 2
#define EFS_OPID_VAL_MAX 512
#define EFS_META_INO_BYTES 64
#define EFS_META_LANES 64
#define EFS_TXN_PREPARE_MAX 4096
#define HOST_TXN_BATCH_BYTES 1024
struct efs_txid {int x;};struct efs_txn_parts {int n;};struct efs_raft_host {int x;};
struct host_idx_ref {int x;};
struct host_txn_batch {int cap;int n;};
struct efs_meta_mtime_image {uint8_t key[64];uint32_t klen,expected_len,new_len;uint8_t expected[64],value[64];;uint8_t reduce;};
struct host_resize_ctx {struct efs_raft_host *host;int *hint;};
static void wr32be(uint8_t *p,uint32_t v){p[0]=(uint8_t)(v>>24);p[1]=(uint8_t)(v>>16);p[2]=(uint8_t)(v>>8);p[3]=(uint8_t)v;}
static int last_kind,last_pn,enc_calls;static uint8_t last_pay[64];
static int host_prep_raw_pack(uint8_t *cmd,uint32_t *n,int kind,const struct efs_txid *t,const struct efs_txn_parts *p,
  const uint8_t *key,uint32_t kl,const uint8_t *pay,uint32_t pn){(void)cmd;(void)t;(void)p;(void)key;(void)kl;assert(pn<=sizeof(last_pay));memcpy(last_pay,pay,pn);last_kind=kind;last_pn=(int)pn;*n=1;return EFS_OK;}
static void host_txn_batch_init(struct host_txn_batch *b,int bytes,int x,struct host_idx_ref *r,int *nr,int cap){(void)bytes;(void)x;(void)r;(void)nr;(void)cap;b->cap=1;}
static int host_txn_batch_add(struct efs_raft_host *h,struct host_txn_batch *b,uint8_t g,const uint8_t *cmd,uint32_t n,int *hint){(void)h;(void)g;(void)cmd;(void)n;(void)hint;b->n++;return EFS_OK;}
static uint8_t efs_raft_shard_group(uint32_t shard){return (uint8_t)(shard&1);}
static int efs_txn_encode_excl_value(uint8_t *out,uint32_t cap,uint32_t *len,const uint8_t *e,uint32_t en,int op,const uint8_t *v,uint32_t vn){
 (void)out;(void)cap;(void)e;(void)en;(void)op;(void)v;(void)vn;enc_calls++;*len=1;return EFS_OK;}
''' + own + mfn[mfn.index('struct host_mtime_ctx {'):mfn.index('static int host_mtime_decide(')] + r'''
int main(void){
 struct efs_raft_host h={0};int hint=0;struct host_mtime_ctx ctx;memset(&ctx,0,sizeof(ctx));ctx.base.host=&h;ctx.base.hint=&hint;
 struct efs_txid t={0};struct efs_txn_parts p={0};
 struct efs_meta_mtime_image im={.klen=31,.expected_len=8,.new_len=8};im.key[2]=EFS_KV_KIND_SESS_LOCAL;
 for(int i=0;i<8;i++)im.expected[i]=im.value[i]=(uint8_t)(i+1);
 assert(host_mtime_prepare(&ctx,&t,&p,&im)==EFS_OK && last_kind==EFS_TXN_GUARD_VALUE && last_pn==12 && !enc_calls && ctx.images==1 && ctx.batch.n==1); /* utimens owner image: guard, in the batch */
 im.value[3]^=1;assert(host_mtime_prepare(&ctx,&t,&p,&im)==EFS_OK && last_kind==EFS_TXN_EXCL_VALUE && enc_calls==1 && ctx.batch.n==2);
 im.value[3]^=1;im.key[2]=EFS_KV_KIND_INODE;assert(host_mtime_prepare(&ctx,&t,&p,&im)==EFS_OK && last_kind==EFS_TXN_EXCL_VALUE && enc_calls==2 && ctx.batch.n==3);
 ctx.once=1; /* K205: the same choice, in the kinds that may be sent twice */
 assert(host_mtime_prepare(&ctx,&t,&p,&im)==EFS_OK && last_kind==EFS_TXN_EXCL_VALUE_ONCE);
 im.key[2]=EFS_KV_KIND_SESS_LOCAL;assert(host_mtime_prepare(&ctx,&t,&p,&im)==EFS_OK && last_kind==EFS_TXN_GUARD_VALUE_ONCE);
 /* K218: the receipt image goes as its own reduce record, the bytes as captured, whatever its key or op */
 struct efs_meta_mtime_image rec={.klen=23,.expected_len=EFS_TXN_ABSENT,.new_len=36,.reduce=1};for(int i=0;i<36;i++)rec.value[i]=(uint8_t)(i+3);
 enc_calls=0;assert(host_mtime_prepare(&ctx,&t,&p,&rec)==EFS_OK && last_kind==EFS_TXN_REDUCE_OPID_ONCE && last_pn==36 && !memcmp(last_pay,rec.value,36) && !enc_calls);
 return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-append-owner-guard-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True, timeout=5)
    q = Path(d) / 'm.c'; q.write_text(mcode)
    subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', str(q), '-o', str(q.with_suffix(''))], check=True)
    subprocess.run([str(q.with_suffix(''))], check=True, timeout=5)
print('append owner image: session row rewritten with its own bytes is a shared guard, every other image stays exclusive PASS')
