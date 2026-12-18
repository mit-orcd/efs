#!/usr/bin/env python3
"""W140: a proposal whose tag this build cannot apply is refused before the log.

The applied-command table in include/efs/meta_cmd.h (EFS_MD_CMD_APPLIED /
efs_md_cmd_applicable) is the one source of truth. By source shape:
host_apply_dispatch compares cmd[0] against exactly the tags in that table
and checks the predicate first; host_tag_refused is called at the top of
host_propose_impl, the only function that appends to a Raft log, and
host_bg_propose / server_raft_host_pack_propose end there too. Compiled:
the predicate over all 256 tag values, then the production gate in front
of a real single-voter Raft log: an unknown tag answers EFS_ERR_PROTO,
the log and the applied count do not move, a following CREATE commits at
the next index, and the refusal line is rate-limited to one per second.
A TXN_BATCH (88) carries its commands' tags inside the frame: the gate
runs the apply's own frame check (txn_batch_frame_check), so a batch with
an inner tag other than PREPARE/RESOLVE or a malformed frame is refused
like an unknown tag, and a well-formed one passes.
Not covered here: the submit RPC's branches and forwarding, which all end
in host_propose_impl (source shape only); a cluster run is W140's
remaining gate.
"""
from sanitize_env import libefs  # K416: the libefs.a this harness links
from pathlib import Path
import os, re, shlex, subprocess, tempfile
import csrc
root = Path(__file__).resolve().parents[1]
header = (root/'include/efs/meta_cmd.h').read_text()
s = csrc.module('raft_host')

def function(head):
    a = s.index(head)
    while s.find(';', a) < s.find('{', a):
        a = s.index(head, a + 1)
    return s[a:s.index('\n}', a) + 2]

# The table: every entry is a defined log command, none reserved or retired.
defined = {n: int(v) for n, v in re.findall(r'^#define EFS_MD_(CMD_\w+|REQ_\w+)\s+(\d+)', header, re.M)}
table = re.search(r'#define EFS_MD_CMD_APPLIED\(X\) \\\n((?:.*\\\n)*.*)\n', header).group(1)
applied = re.findall(r'X\((\w+)\)', table)
assert applied and len(applied) == len(set(applied)), applied
values = {}
for name in applied:
    assert 'CMD_' + name in defined, ('table names an undefined command', name)
    v = defined['CMD_' + name]
    assert not (45 <= v <= 51 or 55 <= v <= 57 or v in (16, 17, 20, 21, 22, 32, 33, 34)), ('reserved tag in table', name, v)
    values[v] = name

# The dispatcher decides on exactly the table's tags, predicate first, halt last.
dispatch = function('static int host_apply_dispatch(')
assert dispatch.split('{', 1)[1].lstrip().startswith(
    '/* W140'), 'dispatcher must check efs_md_cmd_applicable before any handler'
assert 'if (!efs_md_cmd_applicable(cmd[0]) || efs_md_cmd_retired(cmd,clen))\n        return EFS_ERR_UNSUPPORTED;' in dispatch
assert dispatch.rstrip().endswith('return EFS_ERR_UNSUPPORTED;\n}'), dispatch[-200:]
handled = set(re.findall(r'cmd\[0\]\s*==\s*EFS_MD_CMD_(\w+)', dispatch))
assert handled == set(applied), ('dispatcher and EFS_MD_CMD_APPLIED differ',
                                 sorted(handled - set(applied)), sorted(set(applied) - handled))

# Every log append sits behind the gate.
propose = function('static int host_propose_impl(')
assert 'if (host_tag_refused(group, cmd, clen))\n        return EFS_ERR_PROTO;' in propose
assert propose.index('host_tag_refused(') < propose.index('pthread_mutex_lock('), 'gate before any state'
for call in ('efs_raft_propose(', 'efs_raft_propose_local('):
    assert s.count(call) == propose.count(call), ('log append outside host_propose_impl', call)
assert 'host_propose_hinted(' in function('static int host_bg_propose(')
assert 'host_bg_propose(' in function('int server_raft_host_pack_propose(')
bad = function('static int host_tag_bad(')
gate = bad + '\n' + function('static int host_tag_refused(')
assert 'efs_md_cmd_applicable(cmd[0])' in bad
assert 'txn_batch_frame_check(cmd, clen, group, &foreign) != EFS_OK' in bad
# N4: the hinted path asks the pure predicate (no log line, no counter); the refusal itself is counted once, in host_propose_impl.
hinted = function('static int host_propose_hinted(')
assert 'host_tag_bad(group, cmd, clen)' in hinted and 'host_tag_refused(' not in hinted
frame = function('static uint32_t txn_batch_shard(') + '\n' + function('static int txn_batch_frame_check(') + '\n'
assert 'rc = txn_batch_frame_check(cmd, clen, group, &foreign);' in function('static int apply_txn_batch_cmd(')

predicate = r'''
#include "efs/meta_cmd.h"
#include <assert.h>
#include <stdio.h>
#include <stdarg.h>
__attribute__((weak)) void efs_telemetry_log(int critical, const char *format, ...) {
    (void)critical; va_list ap; va_start(ap, format); vfprintf(stderr, format, ap); va_end(ap);
}
int main(void){
    static const int applied[256]={%s};
    for(int t=0;t<256;t++)assert(efs_md_cmd_applicable((uint8_t)t)==applied[t]);
    assert(!efs_md_cmd_applicable(0) && !efs_md_cmd_applicable(200) && !efs_md_cmd_applicable(255));
    assert(!efs_md_cmd_applicable(EFS_MD_CMD_CFG)); /* host-only, never logged */
    for(int t=45;t<=51;t++)assert(!efs_md_cmd_applicable((uint8_t)t));
    for(int t=55;t<=57;t++)assert(!efs_md_cmd_applicable((uint8_t)t));
    static const int retired[]={16,17,20,21,22,32,33,34,80,81};
    for(unsigned i=0;i<10;i++)assert(!efs_md_cmd_applicable((uint8_t)retired[i]));
    %s
    puts("applicable predicate: exactly the applied table, every request/reserved/retired/unknown tag refused PASS");
    return 0;
}
''' % (','.join('[%d]=1' % v for v in sorted(values)),
       '\n    '.join('assert(!efs_md_cmd_applicable(EFS_MD_%s));' % n for n in sorted(defined) if n.startswith('REQ_')))

log = r'''
#include "efs/raft.h"
#include "efs/common.h"
#include "efs/meta_cmd.h"
#include "efs/kv_key.h"
#include "efs/delegation.h"
#include "efs/txn.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
#include <stdlib.h>
__attribute__((weak)) void efs_telemetry_log(int critical, const char *format, ...) {
    (void)critical; va_list ap; va_start(ap, format); vfprintf(stderr, format, ap); va_end(ap);
}
#include <string.h>
static uint64_t clock_us=5000000;
static uint64_t now_us_(void){return clock_us;}
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
#define HOST_RETIRE_LEN 29u
''' + frame + gate + r'''
static int applied_n;static uint8_t last_tag;
static int apply_cmd(void *app,uint64_t index,uint64_t term,const uint8_t *cmd,uint32_t clen){
    (void)app;(void)index;(void)term;if(clen)last_tag=cmd[0];applied_n++;return EFS_OK;}
static int discard_send(void *net,const struct efs_raft_msg *m){(void)net;(void)m;return EFS_OK;}
/* host_propose_impl's order: the gate, then the only log append. */
static int propose(struct efs_raft *r,const uint8_t *cmd,uint32_t clen,uint64_t *idx){
    if(host_tag_refused(0,cmd,clen))return EFS_ERR_PROTO;
    return efs_raft_propose(r,cmd,clen,idx);
}
static uint64_t last_index(struct efs_raft_store *st){uint64_t i=0,t=0;assert(st->last(st,&i,&t)==EFS_OK);return i;}
/* [PREPARE][kind][txid:16][n:1][shard:4]*n[klen:2][key][payload]: txid bytes 1..16, shard i is i+1, the key opens with
 * `ks` and `kk`. Returns the length; f is zeroed past it. */
static uint8_t f[2048];
static uint32_t mk(int kind,unsigned n,uint32_t klen,unsigned ks,int kk,uint32_t plen){
    uint32_t at=19+4*n;
    memset(f,0,sizeof f);f[0]=EFS_MD_CMD_PREPARE;f[1]=(uint8_t)kind;f[18]=(uint8_t)n;
    for(unsigned i=0;i<16;i++)f[2+i]=(uint8_t)(i+1);
    for(unsigned i=0;i<n;i++)f[19+4*i+3]=(uint8_t)(i+1);
    f[at]=(uint8_t)(klen>>8);f[at+1]=(uint8_t)klen;at+=2;
    if(klen>=2){f[at]=(uint8_t)(ks>>8);f[at+1]=(uint8_t)ks;}
    if(klen>=3)f[at+2]=(uint8_t)kk;
    return at+klen+plen;
}
/* What the gate lets through, the real apply never answers with the code that stops a group. */
static void passes(uint32_t len){
    struct efs_txn_prepare_cmd c;struct efs_kv *kv=efs_kv_mem_create();assert(kv);
    assert(!host_tag_refused(0,f,len) && efs_txn_prepare_decode(f,len,&c)==EFS_OK);
    assert(efs_txn_apply_prepare(kv,c.kind,&c.t,&c.p,c.key,c.klen,c.pay,c.plen)!=EFS_ERR_UNSUPPORTED);
    efs_kv_mem_free(kv);
}
int main(void){
    struct efs_raft_store *st=efs_raft_mem_create();assert(st);
    struct efs_raft_cfg cfg={0};
    cfg.id=0;cfg.n=1;cfg.voters=1;cfg.store=st;cfg.store_ctx=st;cfg.send=discard_send;
    cfg.apply=apply_cmd;cfg.election_ticks=2;cfg.heartbeat_ticks=1;
    struct efs_raft *r=efs_raft_new(&cfg);assert(r);
    for(int i=0;i<8;i++)efs_raft_tick(r);
    assert(efs_raft_role(r)==EFS_RAFT_LEADER);
    uint8_t create[40]={EFS_MD_CMD_CREATE},unknown[6]={200,1,2,3,4,5};
    uint64_t idx=0;
    assert(propose(r,create,sizeof create,&idx)==EFS_OK && idx);
    uint64_t before=last_index(st);int applied_before=applied_n;
    assert(efs_raft_commit(r)==before && efs_raft_applied(r)==before);
    /* The W140 vehicle (tag 200), a reserved, the retired APPEND_RSV (16, K136) and APPEND_RES (17), an RPC-only and
     * the host-only CFG tag: refused, nothing appended, nothing applied. */
    const uint8_t tags[]={200,45,17,16,32,EFS_MD_REQ_QUERY_POLICY,EFS_MD_CMD_CFG};
    for(unsigned i=0;i<sizeof tags;i++){
        unknown[0]=tags[i];uint64_t got=77;
        assert(propose(r,unknown,sizeof unknown,&got)==EFS_ERR_PROTO);
        assert(got==77 && last_index(st)==before && efs_raft_commit(r)==before &&
               efs_raft_applied(r)==before && applied_n==applied_before);
    }
    /* A Raft no-op (no bytes) is never refused by the gate. */
    assert(!host_tag_refused(0,NULL,0));
    /* The next valid proposal commits at the very next index. */
    assert(propose(r,create,sizeof create,&idx)==EFS_OK && idx==before+1);
    assert(efs_raft_applied(r)>=idx && applied_n==applied_before+1 && last_tag==EFS_MD_CMD_CREATE);
    /* Rate limit: one line per second, the count of suppressed refusals follows. */
    unknown[0]=200;uint64_t got=0;
    clock_us+=1000000;assert(propose(r,unknown,sizeof unknown,&got)==EFS_ERR_PROTO);
    clock_us+=999999;assert(propose(r,unknown,sizeof unknown,&got)==EFS_ERR_PROTO);
    assert(last_index(st)==before+1);
    uint8_t oldclose[38]={EFS_MD_CMD_SESSION,EFS_MD_SESS_LEASE_DROP};
    const uint8_t oldkinds[]={EFS_MD_SESS_LEASE_DROP,EFS_MD_SESS_LEASE_EDGE,EFS_MD_SESS_LEASE_PROBE};
    for(unsigned i=0;i<sizeof(oldkinds);i++) {
        oldclose[1]=oldkinds[i];uint64_t untouched=91;
        assert(propose(r,oldclose,sizeof(oldclose),&untouched)==EFS_ERR_PROTO);
        assert(untouched==91 && last_index(st)==before+1 && applied_n==applied_before+1);
    }
    /* TXN_BATCH: two RESOLVEs pass (a foreign shard is an apply verdict);
     * an inner tag 200, an inner PUBLISH, mixed inner tags, a count of 1,
     * a short, cut or trailing frame, a too-short RESOLVE and an
     * out-of-range shard are refused. */
    uint8_t tb[4+2*(2+22)]={EFS_MD_CMD_TXN_BATCH,EFS_MD_CMD_RESOLVE,0,2};
    for(unsigned i=0;i<2;i++){uint8_t *c=tb+4+i*24;c[0]=0;c[1]=22;c[2]=EFS_MD_CMD_RESOLVE;c[2+20]=(uint8_t)i;}
    assert(!host_tag_refused(0,tb,sizeof tb) && !host_tag_refused(2,tb,sizeof tb));
    tb[1]=200;tb[6]=200;tb[30]=200;assert(host_tag_refused(0,tb,sizeof tb));
    tb[1]=tb[6]=tb[30]=EFS_MD_CMD_PUBLISH;assert(host_tag_refused(0,tb,sizeof tb));
    tb[1]=tb[6]=tb[30]=EFS_MD_CMD_RESOLVE;assert(!host_tag_refused(0,tb,sizeof tb));
    tb[30]=EFS_MD_CMD_PREPARE;assert(host_tag_refused(0,tb,sizeof tb));tb[30]=EFS_MD_CMD_RESOLVE;
    tb[3]=1;assert(host_tag_refused(0,tb,sizeof tb));tb[3]=2;
    assert(host_tag_refused(0,tb,3) && host_tag_refused(0,tb,sizeof tb-1));
    uint8_t tb2[sizeof tb+1];memcpy(tb2,tb,sizeof tb);tb2[sizeof tb]=0;assert(host_tag_refused(0,tb2,sizeof tb2));
    tb[29]=21;assert(host_tag_refused(0,tb,sizeof tb-1));tb[29]=22;
    tb[2+4+17]=0xff;assert(host_tag_refused(0,tb,sizeof tb));tb[2+4+17]=0;
    assert(!host_tag_refused(0,tb,sizeof tb));
    /* K204: two TXN_RETIREs pass, as a forwarded batch meets this gate on the leader; a RESOLVE among them, a retire
     * among RESOLVEs and a retire of 28 or 30 bytes are refused. */
    uint8_t rb[4+2*(2+29)+1]={EFS_MD_CMD_TXN_BATCH,EFS_MD_CMD_TXN_RETIRE,0,2};
    for(unsigned i=0;i<2;i++){uint8_t *c=rb+4+i*31;c[0]=0;c[1]=29;c[2]=EFS_MD_CMD_TXN_RETIRE;c[2+20]=(uint8_t)i;}
    const uint32_t rn=4+2*31;
    assert(!host_tag_refused(0,rb,rn) && !host_tag_refused(2,rb,rn));
    rb[37]=EFS_MD_CMD_RESOLVE;assert(host_tag_refused(0,rb,rn));rb[37]=EFS_MD_CMD_TXN_RETIRE;
    tb[30]=EFS_MD_CMD_TXN_RETIRE;assert(host_tag_refused(0,tb,sizeof tb));tb[30]=EFS_MD_CMD_RESOLVE;
    rb[36]=28;assert(host_tag_refused(0,rb,rn-1));
    rb[36]=30;assert(host_tag_refused(0,rb,rn+1));rb[36]=29;
    assert(!host_tag_refused(0,rb,rn));
    /* K190: DECIDEs (23 bytes with one participant) pass as a batch; a DECIDE among RESOLVEs, a short one and an
     * out-of-range coordinator shard are refused. */
    uint8_t db[4+2*(2+27)]={EFS_MD_CMD_TXN_BATCH,EFS_MD_CMD_DECIDE,0,2};
    for(unsigned i=0;i<2;i++){uint8_t *c=db+4+i*29;c[0]=0;c[1]=27;c[2]=EFS_MD_CMD_DECIDE;c[2+20]=(uint8_t)i;c[2+21]=EFS_TXN_COMMIT;c[2+22]=1;}
    assert(!host_tag_refused(0,db,sizeof db) && !host_tag_refused(2,db,sizeof db));
    db[4+29+2]=EFS_MD_CMD_RESOLVE;assert(host_tag_refused(0,db,sizeof db));db[4+29+2]=EFS_MD_CMD_DECIDE;
    db[4+1]=22;assert(host_tag_refused(0,db,sizeof db-5));db[4+1]=27;
    db[4+2+17]=0xff;assert(host_tag_refused(0,db,sizeof db));db[4+2+17]=0;
    assert(!host_tag_refused(0,db,sizeof db));

    /* K205: a PREPARE the apply cannot decode would halt the group too: refused alike, nothing appended. Every known
     * kind in a well-formed frame passes (the frame names an allocator row and carries no payload, so kind 12 too). */
    uint64_t last=last_index(st),none=91;
    uint32_t len;
#define REFUSED(L) assert(host_tag_refused(0,f,(L)) && propose(r,f,(L),&none)==EFS_ERR_PROTO && none==91 && last_index(st)==last)
    for(int kind=0;kind<256;kind++){
        len=mk(kind,1,3,5,EFS_KV_KIND_ALLOC,0);
        if(kind>=1 && kind<=16) passes(len); else REFUSED(len);
    }
    /* header: every cut up to the end of the key is refused, a cut payload is the kind's own verdict */
    len=mk(EFS_TXN_EXCL,2,5,1,EFS_KV_KIND_INODE,7);
    for(uint32_t cut=1;cut<len;cut++){
        uint8_t *x=malloc(cut);assert(x);memcpy(x,f,cut); /* exact size: a sanitizer sees a read past the frame */
        assert(host_tag_refused(0,x,cut)==(cut<len-7));free(x);
        if(cut<len-7) REFUSED(cut); else passes(cut);
    }
    struct efs_txn_prepare_cmd c;
    assert(efs_txn_prepare_decode(f,len,&c)==EFS_OK && c.kind==EFS_TXN_EXCL && !memcmp(c.t.bytes,f+2,16) &&
           c.p.n==2 && c.p.shard[0]==1 && c.p.shard[1]==2 && c.klen==5 && c.key==f+29 && c.plen==7 && c.pay==f+34);
    REFUSED(mk(EFS_TXN_EXCL,0,3,1,EFS_KV_KIND_INODE,40));
    passes(mk(EFS_TXN_EXCL,EFS_TXN_MAX_PART,3,1,EFS_KV_KIND_INODE,0));
    REFUSED(mk(EFS_TXN_EXCL,EFS_TXN_MAX_PART+1,3,1,EFS_KV_KIND_INODE,0));
    passes(mk(EFS_TXN_EXCL,1,EFS_KV_KEY_MAX,1,EFS_KV_KIND_INODE,0));
    REFUSED(mk(EFS_TXN_EXCL,1,EFS_KV_KEY_MAX+1,1,EFS_KV_KIND_INODE,0));
    /* the allocator PREPARE: no payload, and only a shard's allocator row */
    passes(mk(EFS_TXN_ALLOC_INODE,1,3,EFS_KV_SHARD_MASK,EFS_KV_KIND_ALLOC,0));
    const struct{uint32_t klen;unsigned ks;int kk;uint32_t plen;}alloc_bad[]={
        {3,1,EFS_KV_KIND_ALLOC,1},{2,1,0,0},{4,1,EFS_KV_KIND_ALLOC,0},{3,1,EFS_KV_KIND_INODE,0},
        {3,EFS_KV_SHARD_MASK+1,EFS_KV_KIND_ALLOC,0}};
    for(unsigned i=0;i<sizeof alloc_bad/sizeof alloc_bad[0];i++)
        REFUSED(mk(EFS_TXN_ALLOC_INODE,1,alloc_bad[i].klen,alloc_bad[i].ks,alloc_bad[i].kk,alloc_bad[i].plen));
    /* inside a batch too: two allocator PREPAREs pass, one with a payload byte does not */
    uint8_t ab[4+2*(2+28)+1]={EFS_MD_CMD_TXN_BATCH,EFS_MD_CMD_PREPARE,0,2};
    len=mk(EFS_TXN_ALLOC_INODE,1,3,2,EFS_KV_KIND_ALLOC,0);assert(len==28);
    for(unsigned i=0;i<2;i++){ab[4+i*30+1]=28;memcpy(ab+4+i*30+2,f,28);}
    assert(!host_tag_refused(0,ab,sizeof ab-1));
    ab[4+30+1]=29;
    assert(host_tag_refused(0,ab,sizeof ab) && propose(r,ab,sizeof ab,&none)==EFS_ERR_PROTO && last_index(st)==last);
    /* two well-formed PREPAREs: tag, kind, txid, one part, a two-byte key */
    uint8_t pb[4+2*(2+27)]={EFS_MD_CMD_TXN_BATCH,EFS_MD_CMD_PREPARE,0,2};
    for(unsigned i=0;i<2;i++){uint8_t *c=pb+4+i*29;c[1]=27;c[2]=EFS_MD_CMD_PREPARE;c[3]=EFS_TXN_EXCL_VALUE_ONCE;c[20]=1;c[26]=2;}
    assert(!host_tag_refused(0,pb,sizeof pb));
    pb[7]=17;assert(host_tag_refused(0,pb,sizeof pb));pb[7]=EFS_TXN_EXCL;
    pb[36]=0;assert(host_tag_refused(0,pb,sizeof pb) && propose(r,pb,sizeof pb,&none)==EFS_ERR_PROTO);
    assert(none==91 && last_index(st)==last);
    uint8_t one[4+2*(2+1)]={EFS_MD_CMD_TXN_BATCH,EFS_MD_CMD_PREPARE,0,2,0,1,EFS_MD_CMD_PREPARE,0,1,EFS_MD_CMD_PREPARE};
    assert(host_tag_refused(0,one,sizeof one));
    efs_raft_free(r);efs_raft_mem_free(st);
    puts("submit unknown tag: refused with PROTO before the log, log and applied unchanged, next CREATE commits, TXN_BATCH frame gated PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-submit-unknown-tag-') as d:
    d = Path(d); cc = shlex.split(os.environ.get('CC', 'cc'))
    flags = ['-std=gnu11', '-Wall', '-Wextra', '-Werror', '-D_GNU_SOURCE', '-I'+str(root/'include'), '-I'+str(root/'src/common')]
    (d/'predicate.c').write_text(predicate)
    subprocess.run(cc+flags+[str(d/'predicate.c'), '-o', str(d/'predicate')], check=True)
    subprocess.run([str(d/'predicate')], check=True, timeout=30)
    (d/'log.c').write_text(log)
    subprocess.run(cc+flags+[str(d/'log.c'), libefs(), '-pthread', '-lm', '-ldl', '-o', str(d/'log')], check=True)
    run = subprocess.run([str(d/'log')], check=True, timeout=60, capture_output=True, text=True)
    print(run.stdout, end='')
    lines = [l for l in run.stderr.splitlines() if 'refused proposal tag=' in l]
    assert len(lines) == 2, run.stderr
    assert 'group=0 refused proposal tag=200 len=6' in lines[0] and lines[0].endswith('(suppressed=0)'), lines
    assert 'tag=200' in lines[1] and lines[1].endswith('(suppressed=6)'), lines
print('submit unknown tag: dispatcher and EFS_MD_CMD_APPLIED agree on %d tags, every log append behind host_tag_refused, refusal logged once per second PASS' % len(applied))
