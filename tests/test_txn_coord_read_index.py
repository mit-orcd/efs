#!/usr/bin/env python3
"""A refused coordinator ReadIndex keeps its meaning for the reader's caller.

A lookup or getattr that meets a row held by a pending transaction asks that
transaction's coordinator group for its decision (host_txn_coord ->
host_read_index). NOT_PRIMARY there (a follower that cannot apply the leader's
index in time, or a moved leader) is a redirect the client retries; mapping it
to IO made the application see EIO for a name that exists. BUSY stays BUSY, an
unhosted coordinator stays NOT_PRIMARY, and a hard failure stays IO (I9).
"""
from pathlib import Path
import os, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]; s = csrc.module('raft_host')
a = s.index('/* A status with no inode-RPC code reaches the client'); b = s.index('static void stat_to_inode(', a)
code = r'''
#include "efs/raft.h"
#include "efs/txn.h"
#include "efs/telemetry.h"
#include <assert.h>
#include <pthread.h>
#include <stdarg.h>
#include <string.h>
#include <stdio.h>
struct efs_kv;
struct efs_raft_host {struct efs_kv *kv;};
static int ri_rc,hosted=1,decision_rc;static unsigned ri_calls;
static uint64_t now_us_(void){return 1000000ull*(++ri_calls);}
void efs_telemetry_log(int critical,const char*f,...){(void)critical;(void)f;}
static int host_hosts(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return hosted;}
static int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;*hint=1;return ri_rc;}
int efs_txn_decision_get(struct efs_kv*kv,uint32_t s,const struct efs_txid*t,int*d){(void)kv;(void)s;(void)t;*d=EFS_TXN_COMMIT;return decision_rc;}
'''+s[a:b]+r'''
int main(void){
 struct efs_kv *kv=(struct efs_kv*)&ri_rc;struct efs_raft_host h={.kv=kv};struct efs_txid t={{1}};int dec=0;
 struct host_txn_read_context ctx={.host=&h};
 ri_rc=0;assert(host_txn_coord(&h,&t,0,&dec)==0 && dec==EFS_TXN_COMMIT);
 ri_rc=EFS_ERR_BUSY;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_BUSY);
 ri_rc=EFS_ERR_NOT_PRIMARY;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_NOT_PRIMARY);
 assert(host_txn_read_coord(&ctx,&t,0,&dec)==EFS_ERR_NOT_PRIMARY && !ctx.covered);
 ri_rc=EFS_ERR_IO;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_IO);
 ri_rc=EFS_ERR_NO_QUORUM;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_IO);
 hosted=0;ri_rc=0;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_NOT_PRIMARY);
 puts("txn coordinator read index: NOT_PRIMARY and BUSY pass through, hard failures stay IO PASS");return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-txn-coord-') as d:
    p = Path(d) / 't.c'; p.write_text(code)
    flags = ['-fsanitize=address,undefined'] if os.getenv('EFS_TEST_SANITIZE') == '1' else []
    subprocess.run(['cc', *flags, '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation', '-Wno-unused-function',
                    '-pthread', '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    subprocess.run([str(p.with_suffix(''))], check=True)
