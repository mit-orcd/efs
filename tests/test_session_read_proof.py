#!/usr/bin/env python3
"""Actual session reader: same-request group reuse, errors and fresh defaults."""
from pathlib import Path
import os,subprocess,tempfile,shlex
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('raft_host','EFS_SESSION_READ_SOURCE')
a=s.index('static int host_session_get_covered(');b=s.index('/* ESTABLISH must follow',a)
view_start=s.index('static int host_delegation_view(')
view=s[view_start:s.index('\n}',view_start)+2]
c=r'''
#include "efs/session.h"
#include "efs/protocol.h"
#include "efs/raft.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
#define HOST_SESS_REG_LEN 26
#define HOST_SESS_HDR_LEN 18
struct efs_raft_host {struct efs_kv *kv;};
static int reads,session_gets,read_error,get_error;
static struct efs_session_rec current;
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static int host_read_index(struct efs_raft_host *h,uint8_t group,int *hint)
{(void)h;assert(group==0||group==2);reads++;*hint=7;return read_error;}
int efs_session_get(struct efs_kv *kv,const uint8_t uuid[EFS_OPID_UUID_LEN],struct efs_session_rec *out)
{(void)kv;assert(uuid[0]==11);session_gets++;if(get_error)return get_error;*out=current;return EFS_OK;}
int efs_session_bit_get(const uint8_t *bits,uint32_t shard){return !!(bits[shard/8]&(1u<<(shard%8)));}
#include "efs/delegation.h"
static int view_gets, sync_rc, view_error[2];
static struct efs_delegation initial, after;
int efs_delegation_get(struct efs_kv *kv, efs_ino_t file, uint64_t gen, struct efs_delegation *state)
{
    (void)kv;
    assert(file == 4200 && gen == 19 && view_gets < 2);
    int index = view_gets++;
    if (view_error[index])
        return view_error[index];
    *state = index ? after : initial;
    return EFS_OK;
}
static int host_delegation_sync(struct efs_raft_host *h, uint8_t group, efs_ino_t file,
                                uint64_t gen, const struct efs_delegation *state)
{
    (void)h;
    assert(group == 2 && file == 4200 && gen == 19 && state->mirror_pending);
    assert(state->revision == initial.revision && !reads && view_gets == 1);
    return sync_rc;
}
'''+view+r'''
static void check_view(struct efs_raft_host *h, int expected, int fresh_proofs, int gets)
{
    struct efs_delegation state;
    int hint = -1;
    reads = view_gets = 0;
    int actual = host_delegation_view(h, 2, 4200, 19, &hint, &state);
    if (actual != expected)
        fprintf(stderr, "query rc=%d expected=%d sync=%d revision=%llu next=%llu\n",
                actual, expected, sync_rc, (unsigned long long)initial.revision,
                (unsigned long long)after.revision);
    assert(actual == expected);
    assert(reads == fresh_proofs && view_gets == gets);
    assert(hint == (fresh_proofs ? 7 : -1));
    if (expected == EFS_OK)
        assert(state.revision == (gets == 1 ? initial.revision : after.revision) && !state.mirror_pending);
}
static void check_mirror_reobservation(struct efs_raft_host *h)
{
    view_error[0] = EFS_ERR_IO;
    check_view(h, EFS_ERR_IO, 0, 1);
    view_error[0] = EFS_OK;
    initial.revision = after.revision = 10;
    check_view(h, EFS_OK, 0, 1);
    initial.mirror_pending = 1;
    check_view(h, EFS_OK, 0, 2);
    sync_rc = EFS_ERR_STALE;
    after.revision = 11;
    check_view(h, EFS_OK, 1, 2);
    view_error[1] = EFS_ERR_IO;
    check_view(h, EFS_ERR_IO, 1, 2);
    view_error[1] = EFS_OK;
    after.mirror_pending = 1;
    check_view(h, EFS_ERR_BUSY, 1, 2);
    after.mirror_pending = 0;
    after.revision = 10;
    check_view(h, EFS_ERR_STALE, 1, 2);
    after.revision = 9;
    check_view(h, EFS_ERR_STALE, 1, 2);
    read_error = EFS_ERR_NOT_PRIMARY;
    check_view(h, EFS_ERR_NOT_PRIMARY, 1, 1);
    read_error = EFS_OK;
    sync_rc = EFS_ERR_DELEGATION;
    check_view(h, EFS_ERR_DELEGATION, 0, 1);
}
'''+s[a:b]+r'''
int main(void) {
 struct efs_raft_host h={0};uint8_t query[22]={0};query[2]=11;query[21]=1;
 current.epoch=5;current.state=EFS_SESSION_ACTIVE;current.touched[0]=2;
 uint64_t salt=0;int hint=-1;
 assert(!host_session_get(&h,query,sizeof(query),2,&hint,&salt));
 assert(reads==1&&session_gets==1&&salt==((uint64_t)5|((uint64_t)EFS_SESSION_ACTIVE<<32)|(1ull<<40)));
 reads=session_gets=0;assert(!host_session_get_covered(&h,query,sizeof(query),2,&hint,&salt,1u<<2));assert(!reads&&session_gets==1);
 reads=session_gets=0;assert(!host_session_get_covered(&h,query,sizeof(query),2,&hint,&salt,1u<<0));assert(reads==1&&session_gets==1);
 reads=session_gets=0;
 /* The proof is request-local: every ordinary next request reads again. */
 assert(!host_session_get(&h,query,sizeof(query),2,&hint,&salt));assert(reads==1&&session_gets==1);
 reads=session_gets=0;read_error=EFS_ERR_BUSY;salt=99;
 assert(host_session_get_covered(&h,query,sizeof(query),2,&hint,&salt,0)==EFS_ERR_BUSY);
 assert(reads==1&&!session_gets&&salt==99);
 read_error=0;get_error=EFS_ERR_IO;reads=session_gets=0;
 assert(host_session_get_covered(&h,query,sizeof(query),2,&hint,&salt,1u<<2)==EFS_ERR_IO);assert(!reads&&session_gets==1&&salt==99);
 get_error=0;current.epoch=6;current.state=EFS_SESSION_FENCING;
 assert(!host_session_get_covered(&h,query,sizeof(query),2,&hint,&salt,1u<<2));
 assert((uint32_t)salt==6&&(uint8_t)(salt>>32)==EFS_SESSION_FENCING);
 /* Bitmap queries retain their original decoding and bounds. */
 query[18]=0;query[19]=0;query[20]=16;query[21]=0;
 current.touched[0]=0xa5;assert(!host_session_get(&h,query,sizeof(query),0,&hint,&salt));assert(salt==0xa5);
 query[18]=0xff;assert(host_session_get(&h,query,sizeof(query),0,&hint,&salt)==EFS_ERR_INVAL);
 check_mirror_reobservation(&h);
 puts("session reader: matching request proof only, ordinary/foreign fresh reads, live epoch/state/bitmap and hard refusal PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-session-read-proof-') as td:
 p=Path(td)/'test.c';p.write_text(c);binary=p.with_suffix('')
 subprocess.run(shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),str(p),'-o',str(binary)],check=True)
 subprocess.run([str(binary)],check=True,timeout=30)
