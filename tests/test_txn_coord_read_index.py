#!/usr/bin/env python3
"""A refused coordinator ReadIndex keeps its meaning for the reader's caller.

A lookup or getattr that meets a row held by a pending transaction asks that
transaction's coordinator group for its decision (host_txn_coord ->
host_read_index). NOT_PRIMARY there (a follower that cannot apply the leader's
index in time, or a moved leader) is a redirect the client retries; mapping it
to IO made the application see EIO for a name that exists. BUSY stays BUSY, an
unhosted coordinator stays NOT_PRIMARY, an unreachable quorum (NET, NO_QUORUM)
is retryable BUSY, and a hard failure (IO, PROTO) stays IO (I9). A coordinator
NOT_PRIMARY hands its leader to set_inode_rc as the reply hint (never the host
itself). Each rule has a mutant that the harness must refuse.
"""
from pathlib import Path
import os, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]; s = csrc.module('raft_host')
a = s.index('/* A status with no inode-RPC code reaches the client'); b = s.index('static void stat_to_inode(', a)
c = s.index('/* K126: set by host_victim_check', b); d_ = s.index('\n}\n', s.index('static void set_inode_rc(', c)) + 3
code = r'''
#include "efs/raft.h"
#include "efs/protocol.h"
#include "efs/txn.h"
#include "efs/telemetry.h"
#include <assert.h>
#include <pthread.h>
#include <stdarg.h>
#include <string.h>
#include <stdio.h>
struct efs_kv;
struct efs_raft_host {struct efs_kv *kv;int raft_id;};
static struct efs_raft_host *g_host;
static int ri_rc,ri_hint=1,hosted=1,decision_rc;static unsigned ri_calls;
static uint64_t now_us_(void){return 1000000ull*(++ri_calls);}
void efs_telemetry_log(int critical,const char*f,...){(void)critical;(void)f;}
static int host_hosts(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return hosted;}
static int host_read_index(struct efs_raft_host*h,uint8_t g,int*hint){(void)h;(void)g;*hint=ri_hint;return ri_rc;}
int efs_txn_decision_get(struct efs_kv*kv,uint32_t s,const struct efs_txid*t,int*d){(void)kv;(void)s;(void)t;*d=EFS_TXN_COMMIT;return decision_rc;}
'''+s[a:b]+s[c:d_]+r'''
int main(void){
 struct efs_kv *kv=(struct efs_kv*)&ri_rc;struct efs_raft_host h={.kv=kv};struct efs_txid t={{1}};int dec=0;
 struct host_txn_read_context ctx={.host=&h};
 ri_rc=0;assert(host_txn_coord(&h,&t,0,&dec)==0 && dec==EFS_TXN_COMMIT);
 ri_rc=EFS_ERR_BUSY;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_BUSY);
 ri_rc=EFS_ERR_NOT_PRIMARY;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_NOT_PRIMARY);
 assert(host_txn_read_coord(&ctx,&t,0,&dec)==EFS_ERR_NOT_PRIMARY && !ctx.covered);
 ri_rc=EFS_ERR_IO;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_IO);
 ri_rc=EFS_ERR_PROTO;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_IO);
 ri_rc=EFS_ERR_NO_QUORUM;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_BUSY);
 ri_rc=EFS_ERR_NET;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_BUSY);
 ri_rc=EFS_ERR_NO_QUORUM;assert(host_read_refusal(ri_rc)==EFS_ERR_BUSY && host_read_refusal(EFS_ERR_IO)==EFS_ERR_IO && host_read_refusal(EFS_ERR_NOT_PRIMARY)==EFS_ERR_NOT_PRIMARY);
 struct efs_msg_inode_reply out;
 ri_rc=EFS_ERR_NOT_PRIMARY;ri_hint=2;memset(&out,0,sizeof out);
 assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_NOT_PRIMARY);set_inode_rc(&out,EFS_ERR_NOT_PRIMARY,-1);
 assert(out.status==EFS_INODE_RPC_NOT_PRIMARY && out.primary_id==3);
 memset(&out,0,sizeof out);set_inode_rc(&out,EFS_ERR_NOT_PRIMARY,-1);assert(out.primary_id==0);/* consumed once */
 h.raft_id=2;memset(&out,0,sizeof out);
 assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_NOT_PRIMARY);set_inode_rc(&out,EFS_ERR_NOT_PRIMARY,-1);assert(out.primary_id==0);/* never ourselves */
 h.raft_id=0;ri_hint=1;
 hosted=0;ri_rc=0;assert(host_txn_coord(&h,&t,0,&dec)==EFS_ERR_NOT_PRIMARY);
 puts("txn coordinator read index: NOT_PRIMARY, BUSY and unreachable-quorum retry, hint carried, hard failures stay IO PASS");return 0;}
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
    'NET and NO_QUORUM become IO': ('return rc == EFS_ERR_NET || rc == EFS_ERR_NO_QUORUM ? EFS_ERR_BUSY : rc;', 'return rc;'),
    'hint not carried': ('g_coord_hint = hint;', '(void)hint;'),
    'own id carried as hint': ('hint >= 0 && hint != h->raft_id', 'hint >= 0'),
    'hint kept for the next reply': ('    g_coord_hint = -1;\n    if (out->status', '    if (out->status'),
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

# The same rule one layer up: efs_txn's ask_coord (every coordinator callback, not only the host's)
# and the LOOKUP's own ReadIndex pair.
t = (root / 'src/meta/txn.c').read_text()
ask = t[t.index('static int ask_coord('):t.index('static int decide_visible')]
ask_code = r'''
#include "efs/txn.h"
#include <assert.h>
#include <stdio.h>
static int next_rc;
uint32_t efs_txn_coordinator(const struct efs_txid *t, const struct efs_txn_parts *p){(void)t;(void)p;return 0;}
static int coord(void *c, const struct efs_txid *t, uint32_t sh, int *d){(void)c;(void)t;(void)sh;(void)d;return next_rc;}
''' + ask + r'''
int main(void){struct efs_txid t={{1}};struct efs_txn_parts p={0};int d=0;
 static const struct {int in, out;} m[]={{EFS_OK,EFS_OK},{EFS_ERR_BUSY,EFS_ERR_BUSY},{EFS_ERR_NOT_PRIMARY,EFS_ERR_NOT_PRIMARY},
   {EFS_ERR_NET,EFS_ERR_BUSY},{EFS_ERR_NO_QUORUM,EFS_ERR_BUSY},{EFS_ERR_STALE,EFS_ERR_BUSY},{EFS_ERR_IO,EFS_ERR_IO},{EFS_ERR_PROTO,EFS_ERR_IO}};
 for(unsigned i=0;i<sizeof m/sizeof *m;i++){next_rc=m[i].in;assert(ask_coord(coord,NULL,&t,&p,&d)==m[i].out);}
 puts("ask_coord: NET and NO_QUORUM retry, IO and PROTO stay IO PASS");return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-ask-coord-') as d:
    good = run(ask_code, d, 'a')
    assert good.returncode == 0, good.stdout + good.stderr
    print(good.stdout.strip())
    old = 'if (rc == EFS_ERR_NET || rc == EFS_ERR_NO_QUORUM)\n        return EFS_ERR_BUSY;'
    assert ask_code.count(old) == 1
    assert run(ask_code.replace(old, 'if (0) return EFS_ERR_BUSY;'), d, 'am').returncode != 0, 'ask_coord mutant not refused'
lk = s[s.index('void server_raft_host_lookup('):]
lk = lk[:lk.index('\n}\n')]
assert 'rc = host_read_refusal(host_read_index_pair(h,pg,planned,&hint));' in lk, 'LOOKUP pair read not mapped'
print('LOOKUP ReadIndex pair goes through host_read_refusal PASS')

