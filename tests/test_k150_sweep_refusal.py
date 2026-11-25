#!/usr/bin/env python3
"""K150: one bitmap word whose COLLECT the servers refuse (a persistent apply refusal) must not starve the
words after it: efs_session_collect_sweep (src/common/session_revoke.c) goes on, collects every other word
and returns the first error. A word whose GET fails is skipped the same way."""
from pathlib import Path
import os, shlex, subprocess, tempfile
root = Path(__file__).resolve().parents[1]
code = r'''
#include "efs/common.h"
#include "efs/meta_cmd.h"
#include "efs/network.h"
#include "efs/session.h"
#include "efs/session_revoke.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static __thread uint64_t deadline;
void efs_net_set_deadline_ms(uint64_t d){deadline=d;}
uint64_t efs_net_deadline_ms(void){return deadline;}
int efs_net_remaining_ms(int cap){(void)cap;return 1000;}
uint32_t efs_kv_session_shard(const uint8_t *u){(void)u;return 3;}
static uint32_t rd32(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static unsigned collected[EFS_SESSION_BITMAP/8], refuse_word, get_fail_word, io_word=999;
static int submit(void *ctx,const uint8_t *p,uint32_t n,struct efs_msg_raft_mkfs_reply *r)
{
    (void)ctx;(void)n;memset(r,0,sizeof(*r));r->leader_hint=-1;
    if(p[2]==EFS_MD_SESS_COLLECT) {
        uint32_t w=rd32(p+3+EFS_OPID_UUID_LEN+4);
        if(w==refuse_word) return EFS_ERR_PROTO;
        if(w==io_word) return EFS_ERR_IO;
        collected[w]++;
        return EFS_OK;
    }
    uint32_t w=rd32(p+3+EFS_OPID_UUID_LEN)-EFS_SESSION_BITS;
    if(w==get_fail_word) return EFS_ERR_IO;
    r->salt=(w==1||w==2||w==5)?0x3:0; /* shards 0 and 1 of the word: both groups */
    return EFS_OK;
}
int main(void)
{
    const struct efs_session_rpc rpc={NULL,submit,0,NULL};
    uint8_t u[EFS_OPID_UUID_LEN]={1};
    struct efs_session_collect_result res;
    refuse_word=1; get_fail_word=999;
    int rc=efs_session_collect_sweep(&rpc,u,1,10,0,&res);
    assert(rc==EFS_ERR_PROTO);                 /* the first error reaches the caller */
    assert(collected[1]==0 && collected[2]>0 && collected[5]>0); /* the words after the refusal ran */
    assert(res.commands==4 && res.ntouch==6);
    memset(collected,0,sizeof(collected));
    refuse_word=999; get_fail_word=2;
    rc=efs_session_collect_sweep(&rpc,u,1,10,0,&res);
    assert(rc==EFS_ERR_IO && collected[1]>0 && collected[2]==0 && collected[5]>0);
    /* an answer and a transport failure on different words: the transport error wins, in either order */
    memset(collected,0,sizeof(collected));
    refuse_word=1; get_fail_word=5;
    rc=efs_session_collect_sweep(&rpc,u,1,10,0,&res);
    assert(rc==EFS_ERR_IO && collected[2]>0);
    refuse_word=5; get_fail_word=1;
    rc=efs_session_collect_sweep(&rpc,u,1,10,0,&res);
    assert(rc==EFS_ERR_IO);
    /* the same on the COLLECT RPCs: an answer on word 1, a transport failure on word 5 */
    refuse_word=1; get_fail_word=999; io_word=5;
    rc=efs_session_collect_sweep(&rpc,u,1,10,0,&res);
    assert(rc==EFS_ERR_IO);
    io_word=999; refuse_word=999;
    memset(collected,0,sizeof(collected));
    get_fail_word=999;
    assert(efs_session_collect_sweep(&rpc,u,1,10,0,&res)==EFS_OK && collected[1]>0 && collected[5]>0);
    puts("k150 sweep: a refused or unreadable word never starves the later words PASS");
    return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k150-sweep-') as d:
    p = Path(d)/'t.c'; p.write_text(code); exe = p.with_suffix('')
    subprocess.run(shlex.split(os.environ.get('CC', 'cc')) + ['-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                   '-I' + str(root/'include'), str(p), str(root/'src/common/session_revoke.c'), '-pthread', '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True, timeout=60)
