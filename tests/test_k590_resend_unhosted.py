#!/usr/bin/env python3
"""K590: a resend served by a member outside the coordinator group of the first copy's transaction.

Six members: group 0 on members 1,2,3, group 2 on 2,3,4. Members 1 and 4 hold one group each, 5 and 6 none. unlink() or
rename() left its receipt pending (RESOLVE not applied) and its coordinator in the other group; the resend needs only
the asked member's group, reads the pending receipt and cannot ask the coordinator. Wanted: the stored verdict, from a
member of both groups, never EIO and never NOT_PRIMARY back to the mount.

The real host_txn_read_coord, host_opid_replay, host_inode_forward and host_pick_peer run (sliced from raft_host.c), and
handler.c's reply step; the receipt reader and the exchange with the other member are scripted."""
from pathlib import Path
import os, re, shlex, subprocess, sys, tempfile
root = Path(__file__).resolve().parents[1]
h = (root / 'src/server/raft_host.c').read_text()
p = (root / 'src/server/handler.c').read_text()

def cut(src, start):
    a = src.index(start)
    return src[a:src.index('\n}\n', a) + 3]

def function(name):
    a = [m.start() for m in re.finditer(r'^static [a-z0-9_ ]*\*?%s\(' % name, h, re.M)][-1]
    return h[a:h.index('\n}\n', a) + 3]

fixed = 'static void unhosted_reply(' in p
context = h[h.index('struct host_txn_read_context {'):h.index('static int host_txn_read_coord(')]
extra = ''
if fixed:
    flags = 'static __thread int host_submit_stopped, host_request_cut, host_request_unhosted;\n'
    flags += 'static __thread uint64_t host_request_stamp; static __thread int host_request_stamped, host_request_proposed; static __thread unsigned host_request_read_groups;\n'
    extra = cut(h, 'void server_raft_host_request_begin(') + cut(h, 'void server_raft_host_forward_dual(') + cut(h, 'int server_raft_host_request_unhosted(') + cut(p, 'static void unhosted_reply(')
    assert p.count('unhosted_reply(type,') == 1
    assert 'host_request_unhosted = 0;' in cut(h, 'void server_raft_host_request_begin(')
else:
    flags = ''
# host_utimens' row read after its receipt answered (its own lines, between the receipt's verdict and the collect)
u = cut(h, 'static void host_utimens(')
a = u.index('struct host_txn_read_context txn={.host=h,.covered')
utimens_read = u[a:u.index('goto collect;', a)]

code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include "efs/opid.h"
#include "efs/meta_apply.h"
#include "efs/raft.h"
#include "efs/kv_key.h"
#include <assert.h>
#define host_read_mark(h,s) ((void)0)
#define host_read_mark_group(h,g) ((void)0)
#define host_read_mark_all() ((void)0)
#include <stdio.h>
#include <string.h>
#define HOST_NGROUPS 2
struct efs_raft;
struct host_group;
struct efs_raft_host{int n,raft_id,gv;struct efs_kv*kv;void*telemetry;uint64_t obs_opid_replay;};
static struct efs_raft_host host,*g_host=&host;
static __thread int g_coord_hint;
static int g_fwd_leader[2]={-1,-1};
static void efs_telemetry_log(int level,const char*fmt,...){(void)level;(void)fmt;}
static void efs_telemetry_printf(void*t,const char*fmt,...){(void)t;(void)fmt;}
static uint32_t efs_md_group_voters_(uint8_t group,int n){assert(n==6);return group==EFS_RAFT_GROUP_SHARD?0x7u:0xeu;}
#define efs_md_group_voters efs_md_group_voters_
static struct host_group*group_slot(struct efs_raft_host*x,uint8_t g){(void)x;(void)g;return NULL;}
static struct efs_raft*host_slot_raft(struct host_group*s){(void)s;return NULL;}
static int host_group_retired(struct efs_raft_host*x,uint8_t g){(void)x;(void)g;return 0;}
static uint32_t voters_of(struct efs_raft*r){(void)r;return 0;}
#define efs_raft_voters voters_of
static void host_peers_get(int*v,uint32_t*missed,uint32_t*marked){(void)v;*missed=*marked=0;}
static int host_fwd_leader_pick(struct efs_raft_host*x,uint8_t g,int skip){(void)x;(void)g;(void)skip;return -1;}
static void host_fwd_leader_note(uint8_t g,int rid){(void)g;(void)rid;}
''' + function('group_voters') + function('hosts_group') + r'''
static int host_hosts(struct efs_raft_host*x,uint8_t g){return hosts_group(x->raft_id,group_voters(g,x->n));}
static int host_txn_coord(void*u,const struct efs_txid*t,uint32_t shard,int*d){(void)u;(void)t;(void)shard;*d=1;return EFS_OK;}
#define efs_txn_decision_get(kv,shard,t,d) EFS_OK
#define efs_meta_apply_opid_probe(kv,shard,id,rep) 0
#define efs_opid_req_valid(q) 1
#define efs_kv_key_opid(shard,uuid,epoch,key,len) (*(len)=1,EFS_OK)
static uint32_t coordinator;
static int efs_txn_opid_replay_(struct efs_kv*kv,const uint8_t*key,uint32_t len,uint64_t seq,efs_txn_coord_fn read,
                                void*ctx,struct efs_opid_reply*rep){
 (void)kv;(void)key;(void)len;(void)seq;struct efs_txid t={{0}};int decision=0;
 int rc=read(ctx,&t,coordinator,&decision);
 if(rc!=EFS_OK)return rc;
 memset(rep,0,sizeof(*rep));return 1;
}
#define efs_txn_opid_replay efs_txn_opid_replay_
''' + flags + context + function('host_txn_read_coord') + function('host_opid_replay') + function('host_peer_hosts') + function('host_pick_peer_from') + function('host_pick_peer') + r'''
static int asked=-1,forwards;
static int host_inode_rpc_peer(struct efs_raft_host*x,int rid,uint8_t type,const void*req,uint32_t n,uint8_t expect,
                               void*out,uint32_t outlen){
 (void)x;(void)type;(void)req;(void)n;(void)expect;assert(outlen==sizeof(struct efs_msg_inode_reply));
 asked=rid;forwards++;assert(rid==1||rid==2); /* a member of both groups */
 ((struct efs_msg_inode_reply*)out)->status=EFS_INODE_RPC_OK;return 0;
}
''' + 'static int host_from_member;\n' + function('host_no_second_hop') + function('host_inode_forward') + '''
static void host_need_both(uint8_t*need){need[0]=EFS_RAFT_GROUP_SHARD;need[1]=EFS_RAFT_GROUP_SHARD2;}
''' + extra + r'''
static void begin(void){ BEGIN }
static int reply_step(uint8_t type){
 struct efs_msg_inode_reply r;char payload[8]={0};memset(&r,0,sizeof(r));r.status=EFS_INODE_RPC_ERROR;
 STEP
 return r.status;
}
/* one served request: the handler's receipt read, then its reply step */
static int serve(uint8_t type,int identified,int receipt){
 struct efs_msg_inode_reply r;struct efs_opid_req q;struct efs_opid_reply rep;char payload[8]={0};
 memset(&r,0,sizeof(r));memset(&q,0,sizeof(q));q.id.session_epoch=1;
''' + (' server_raft_host_request_begin();' if fixed else '') + r'''
 int rc=receipt?host_opid_replay(&host,0,&q,&rep):-1;
 r.status=rc>0?EFS_INODE_RPC_OK:EFS_INODE_RPC_ERROR;
''' + (' unhosted_reply(type,identified,payload,sizeof(payload),(uint8_t)(type+1),&r);' if fixed else ' (void)type;(void)identified;(void)payload;') + r'''
 return r.status;
}
#define efs_meta_apply_get_inode_tx(kv,ino,read,ctx,row) utimens_row_(read,ctx,row)
static int utimens_row_(efs_txn_coord_fn read,void*ctx,struct efs_meta_row*row){(void)row;struct efs_txid t={{0}};int d=0;
 return read(ctx,&t,coordinator,&d);}
#define set_inode_rc(out,rc,hint) ((out)->status=(rc)==EFS_OK?EFS_INODE_RPC_OK:EFS_INODE_RPC_ERROR,(void)(hint))
static void utimens_read_step(struct efs_msg_inode_reply*out){
 struct efs_raft_host*h=&host;const uint8_t g=EFS_RAFT_GROUP_SHARD;const efs_ino_t ino=1;struct efs_meta_row row;int hint=-1;
''' + utimens_read + r'''
}
int main(void){
 host.n=6;
 const int one_group[]={0,3};const uint8_t ops[]={EFS_MSG_INODE_UNLINK,EFS_MSG_INODE_RENAME_AT,EFS_MSG_INODE_CREATE,EFS_MSG_INODE_LINK,
  EFS_MSG_INODE_SETATTR};
 for(int m=0;m<2;m++)for(int o=0;o<5;o++){
  host.raft_id=one_group[m];coordinator=m?1:4;  /* a shard of the group this member does not hold */
  int status=serve(ops[o],1,1);
  if(status!=EFS_INODE_RPC_OK){printf("K590 RED: member %d, coordinator shard %u unhosted: resend answered status=%d\n",
   host.raft_id+1,coordinator,status);return 1;}
  printf("member %d asked, coordinator unhosted: stored verdict from member %d\n",host.raft_id+1,asked+1);
 }
 int before=forwards;
 host.raft_id=0;coordinator=4;
 assert(serve(EFS_MSG_INODE_APPEND,1,1)==EFS_INODE_RPC_ERROR);
 assert(serve(EFS_MSG_INODE_UNLINK,0,1)==EFS_INODE_RPC_ERROR);
 assert(serve(EFS_MSG_INODE_UNLINK,1,0)==EFS_INODE_RPC_ERROR);  /* an honest EIO, the request after an unhosted one */
 assert(forwards==before);
 /* 1: the unhosted read was not the receipt's (a precondition of a create): the handler's own forward or its error
  * stands, nothing is sent again here */
 begin();
 host.raft_id=0;
 {struct host_txn_read_context other={.host=&host};struct efs_txid t={{0}};int d=0;
  assert(host_txn_read_coord(&other,&t,4,&d)==EFS_ERR_IO && other.unhosted_coordinator);}
 assert(reply_step(EFS_MSG_INODE_CREATE)==EFS_INODE_RPC_ERROR && forwards==before);
 /* 2: the receipt read was unhosted and the request has been forwarded since: not a second time */
 begin();
 {struct efs_opid_req q;struct efs_opid_reply rep;struct efs_msg_inode_reply r;uint8_t need[2];
  memset(&q,0,sizeof(q));q.id.session_epoch=1;coordinator=4;
  assert(host_opid_replay(&host,0,&q,&rep)==EFS_ERR_IO);
  host_need_both(need);host_inode_forward(&host,EFS_MSG_INODE_CREATE,"",1,EFS_MSG_INODE_CREATE_REPLY,&r,need,2);}
 before=forwards;
 assert(reply_step(EFS_MSG_INODE_CREATE)==EFS_INODE_RPC_ERROR);
 if(forwards!=before){printf("K590 RED: the request was forwarded a second time\n");return 1;}
 /* 3: the receipt is there and materialized; the row's intent has the unhosted coordinator: utimens was carried out,
  * the request is sent on, once */
 begin();
 {struct efs_msg_inode_reply r;char payload[8]={0};memset(&r,0,sizeof(r));coordinator=4;before=forwards;
  utimens_read_step(&r);assert(r.status==EFS_INODE_RPC_ERROR);
  ''' + ('unhosted_reply(EFS_MSG_INODE_SETATTR,1,payload,sizeof(payload),EFS_MSG_INODE_SETATTR_REPLY,&r);' if fixed else '(void)payload;') + r'''
  if(r.status!=EFS_INODE_RPC_OK || forwards!=before+1){
   printf("K590 RED: utimens row read after the receipt, coordinator unhosted: status=%d sent=%d\n",r.status,forwards-before);return 1;}}
 puts("ok: K590");
 return 0;
}
'''
code = code.replace(' BEGIN ', 'server_raft_host_request_begin();' if fixed else '').replace(
    ' STEP\n', ' unhosted_reply(type,1,payload,sizeof(payload),(uint8_t)(type+1),&r);\n' if fixed else ' (void)type;(void)payload;\n')
with tempfile.TemporaryDirectory(prefix='efs-k590-') as tmp:
    (Path(tmp) / 't.c').write_text(code)
    exe = Path(tmp) / 't'
    cc = shlex.split(os.environ.get('CC', 'cc'))
    subprocess.run(cc + ['-std=gnu11', '-Wno-unused-function', f'-I{root / "include"}', str(Path(tmp) / 't.c'),
                         '-o', str(exe)], check=True)
    sys.exit(subprocess.run([str(exe)], timeout=20).returncode)
