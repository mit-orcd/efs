#!/usr/bin/env python3
"""A refused coordinator ReadIndex keeps its meaning for the reader's caller.

A lookup or getattr that meets a row held by a pending transaction asks that
transaction's coordinator group for its decision (host_txn_coord ->
host_read_index). NOT_PRIMARY there (a follower that cannot apply the leader's
index in time, or a moved leader) is a redirect the client retries; mapping it
to IO made the application see EIO for a name that exists. What the call can
end with besides OK, BUSY and NOT_PRIMARY (a stopping peer answers NOT_PRIMARY itself, with no hint,
tests/test_not_running_answer.py): INVAL, UNFORMED, IO, NOMEM, NO_QUORUM, NET and PROTO stay IO (I9);
INVAL is a bad payload and is never retried. An unhosted
coordinator stays NOT_PRIMARY. The coordinator's leader, when it is not this
member, reaches host_txn_read_coord's context (and from there the LOOKUP reply,
tests/test_lookup_replacement.py) and never outlives one call. The diagnostic
lines have one window per kind. Each rule has a mutant the harness must refuse.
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
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <pthread.h>
#include <stdarg.h>
#include <string.h>
#include <stdio.h>
struct efs_kv;
struct efs_raft_host {struct efs_kv *kv;int raft_id;};
static int ri_rc,ri_hint=1,hosted=1,decision_rc;static uint64_t now;static unsigned lines_a,lines_b;
static uint64_t now_us_(void){return now;}
void efs_telemetry_log(int critical,const char*f,...){(void)critical;(void)f;va_list ap;va_start(ap,f);const char*what=va_arg(ap,const char*);va_end(ap);
 if(!strcmp(what,"kind-a"))lines_a++;else if(!strcmp(what,"kind-b"))lines_b++;}
static int host_hosts(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return hosted;}
static int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;*hint=ri_hint;return ri_rc;}
int efs_txn_decision_get(struct efs_kv*kv,uint32_t s,const struct efs_txid*t,int*d){(void)kv;(void)s;(void)t;*d=EFS_TXN_COMMIT;return decision_rc;}
'''+s[a:b]+r'''
int main(void){
 struct efs_kv *kv=(struct efs_kv*)&ri_rc;struct efs_raft_host h={.kv=kv};struct efs_txid t={{1}};int dec=0;
 static const struct {int in,out;} m[]={{EFS_ERR_BUSY,EFS_ERR_BUSY},{EFS_ERR_NOT_PRIMARY,EFS_ERR_NOT_PRIMARY},
  {EFS_ERR_INVAL,EFS_ERR_IO},{EFS_ERR_UNFORMED,EFS_ERR_IO},{EFS_ERR_IO,EFS_ERR_IO},
  {EFS_ERR_NOMEM,EFS_ERR_IO},{EFS_ERR_NO_QUORUM,EFS_ERR_IO},{EFS_ERR_NET,EFS_ERR_IO},{EFS_ERR_PROTO,EFS_ERR_IO}};
 ri_rc=0;assert(host_txn_coord(&h,&t,0,&dec)==0 && dec==EFS_TXN_COMMIT);
 for(unsigned i=0;i<sizeof m/sizeof *m;i++){ri_rc=m[i].in;assert(host_txn_coord(&h,&t,0,&dec)==m[i].out);}
 hosted=0;ri_rc=0;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_NOT_PRIMARY);hosted=1;
 /* the leader hint goes to the read context, never ourselves, never past one call */
 struct host_txn_read_context ctx={.host=&h};
 ri_rc=EFS_ERR_NOT_PRIMARY;ri_hint=2;assert(host_txn_read_coord(&ctx,&t,0,&dec)==EFS_ERR_NOT_PRIMARY && !ctx.covered && ctx.coord_leader==3);
 struct host_txn_read_context own={.host=&h};h.raft_id=2;
 assert(host_txn_read_coord(&own,&t,0,&dec)==EFS_ERR_NOT_PRIMARY && own.coord_leader==0);h.raft_id=0;
 ri_hint=2;(void)host_txn_coord(&h,&t,0,&dec); /* leaves a hint behind, as any direct caller does */
 struct host_txn_read_context later={.host=&h};ri_rc=EFS_ERR_NOT_PRIMARY;ri_hint=-1;
 assert(host_txn_read_coord(&later,&t,0,&dec)==EFS_ERR_NOT_PRIMARY && later.coord_leader==0);ri_hint=2;
 /* one window per kind of line: a storm of one cannot starve the other */
 now=5000000;for(int i=0;i<50;i++)host_error_note("kind-a",1,-1,0);
 host_error_note("kind-b",1,-1,0);assert(lines_a==20 && lines_b==1);
 now=6000000;host_error_note("kind-a",1,-1,0);assert(lines_a==21);
 puts("txn coordinator read index: NOT_PRIMARY, BUSY retry, hard failures stay IO, hint per call, one window per kind PASS");return 0;}
'''


def run(src, d, name):
    p = Path(d) / (name + '.c'); p.write_text(src)
    flags = ['-fsanitize=address,undefined'] if os.getenv('EFS_TEST_SANITIZE') == '1' else []
    subprocess.run(['cc', *flags, '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-misleading-indentation', '-Wno-unused-function',
                    '-pthread', '-I' + str(root / 'include'), str(p), '-o', str(p.with_suffix(''))], check=True)
    return subprocess.run([str(p.with_suffix(''))], capture_output=True, text=True)


# each (old, new) breaks one rule of the fix; the harness must fail on every one
MUTANTS = {
    'old mapping: only BUSY passes': ('if (rc == EFS_ERR_BUSY || rc == EFS_ERR_NOT_PRIMARY) {', 'if (rc == EFS_ERR_BUSY) {'),
    'INVAL retried as NOT_PRIMARY': ('if (rc == EFS_ERR_BUSY || rc == EFS_ERR_NOT_PRIMARY) {', 'if (rc == EFS_ERR_BUSY || rc == EFS_ERR_NOT_PRIMARY || rc == EFS_ERR_INVAL) {'),
    'hint not recorded': ('g_coord_hint = hint;', '(void)hint;'),
    'own id carried as hint': ('hint >= 0 && hint != h->raft_id', 'hint >= 0'),
    'hint not cleared before the call': ('g_coord_hint=-1;\n    int rc=host_txn_coord(', 'int rc=host_txn_coord('),
    'context never takes the hint': ('ctx->coord_leader=g_coord_hint+1;', '(void)ctx;'),
    'one shared window for every kind': ('strcmp(w[i].what, what)', '0'),
}
with tempfile.TemporaryDirectory(prefix='efs-txn-coord-') as d:
    good = run(code, d, 't')
    assert good.returncode == 0, good.stdout + good.stderr
    print(good.stdout.strip())
    for n, (old, new) in MUTANTS.items():
        assert code.count(old) == 1, ('mutant anchor missing', n)
        bad = run(code.replace(old, new), d, 'm')
        assert bad.returncode != 0, ('mutant not refused', n)
    print('txn coordinator read index: %d mutants refused PASS' % len(MUTANTS))
