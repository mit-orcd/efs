#!/usr/bin/env python3
"""K589: the reply of a request whose forward this member's stop cut (handler.c stop_cut_reply and the per-request flag
of raft_host.c, both sliced from the source).

With an identity, ERROR becomes NOT_PRIMARY without a hint. The next request on the same thread keeps its ERROR, and a
later forward of the same request does not lose the cut. APPEND, HOLD, a request without an identity (a blocking lock,
a report without a publication id) and every status other than ERROR are left as they are. A forwarding member
(the real host_inode_forward, four members) keeps a peer's cut mark over a later plain NOT_PRIMARY or lost reply."""
from pathlib import Path
import os, shlex, subprocess, sys, tempfile
root = Path(__file__).resolve().parents[1]
h = (root / 'src/server/raft_host.c').read_text()
p = (root / 'src/server/handler.c').read_text()
flags = h[h.index('static __thread int host_submit_stopped;'):]
flags = flags[:flags.index('return host_request_cut;\n}\n') + len('return host_request_cut;\n}\n')]
a = p.index('static void stop_cut_reply(')
reply = p[a:p.index('\n}\n', a) + 3]
# the four places a reply that may be repeated is sent (the retained create of open(O_CREAT) included)
assert p.count('stop_cut_reply(type,') == 4 and 'server_raft_host_request_begin();\n        switch (type) {' in p
assert 'host_submit_stopped = 1;\n                host_request_cut = 1;' in h

code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include <assert.h>
#include <stdio.h>
static void efs_telemetry_log(int level, const char *fmt, ...){(void)level;(void)fmt;}
static unsigned host_request_read_groups __attribute__((unused)); /* K664 */
static int host_request_stamped __attribute__((unused));
''' + flags + reply + r'''
static void cut(void){host_submit_stopped=1;host_request_cut=1;} /* what host_reply_wait sets */
static int answer(uint8_t type,int identified,uint8_t status){
 efs_node_id_t primary=7;uint8_t cutb=0;stop_cut_reply(type,identified,&status,&primary,&cutb);
 assert(cutb==(status==EFS_INODE_RPC_NOT_PRIMARY)); /* the mount is told the change may have been made */
 if(status==EFS_INODE_RPC_NOT_PRIMARY)assert(primary==0);else assert(primary==7);
 return status;
}
int main(void){
 const uint8_t may[]={EFS_MSG_INODE_CREATE,EFS_MSG_INODE_UNLINK,EFS_MSG_INODE_LINK,EFS_MSG_INODE_RENAME_AT,
  EFS_MSG_INODE_SETATTR,EFS_MSG_INODE_FLOCK,EFS_MSG_XATTR,EFS_MSG_REPORT_CHUNKS,EFS_MSG_CREATE_RETAINED};
 for(unsigned i=0;i<sizeof(may);i++){
  server_raft_host_request_begin();
  assert(answer(may[i],1,EFS_INODE_RPC_ERROR)==EFS_INODE_RPC_ERROR); /* nothing was cut */
  cut();
  host_submit_stopped=0;                                             /* a later forward of this request */
  assert(answer(may[i],1,EFS_INODE_RPC_ERROR)==EFS_INODE_RPC_NOT_PRIMARY);
  assert(answer(may[i],0,EFS_INODE_RPC_ERROR)==EFS_INODE_RPC_ERROR); /* no identity */
  assert(answer(may[i],1,EFS_INODE_RPC_OK)==EFS_INODE_RPC_OK);
  assert(answer(may[i],1,EFS_INODE_RPC_BUSY)==EFS_INODE_RPC_BUSY);
  server_raft_host_request_begin();                                  /* request 2, same thread */
  assert(answer(may[i],1,EFS_INODE_RPC_ERROR)==EFS_INODE_RPC_ERROR);
 }
 server_raft_host_request_begin();cut();
 assert(answer(EFS_MSG_INODE_APPEND,1,EFS_INODE_RPC_ERROR)==EFS_INODE_RPC_ERROR);
 assert(answer(EFS_MSG_INODE_HOLD,1,EFS_INODE_RPC_ERROR)==EFS_INODE_RPC_ERROR);
 /* K589: a forwarding member's own stop: the forward loop already ends NOT_PRIMARY, the mark is still owed. */
 for(unsigned i=0;i<sizeof(may);i++){
  server_raft_host_request_begin();cut();
  uint8_t st=EFS_INODE_RPC_NOT_PRIMARY,cb=0;efs_node_id_t pr=7;
  stop_cut_reply(may[i],1,&st,&pr,&cb);assert(st==EFS_INODE_RPC_NOT_PRIMARY && pr==7 && cb==1);
  cb=0;stop_cut_reply(may[i],0,&st,&pr,&cb);assert(!cb);               /* no identity */
  st=EFS_INODE_RPC_OK;stop_cut_reply(may[i],1,&st,&pr,&cb);assert(!cb); /* a verdict */
  server_raft_host_request_begin();
  st=EFS_INODE_RPC_NOT_PRIMARY;stop_cut_reply(may[i],1,&st,&pr,&cb);assert(!cb); /* nothing was cut */
 }
 {server_raft_host_request_begin();cut();uint8_t st=EFS_INODE_RPC_NOT_PRIMARY,cb=0;efs_node_id_t pr=7;
  stop_cut_reply(EFS_MSG_INODE_LOOKUP,0,&st,&pr,&cb);assert(!cb);       /* a read in the same place */
  stop_cut_reply(EFS_MSG_INODE_GETATTR,1,&st,&pr,&cb);assert(!cb);}
 puts("ok: a stop's cut is NOT_PRIMARY for a repeatable request with an identity, and only for that request");
 return 0;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-k589-reply-') as tmp:
    (Path(tmp) / 't.c').write_text(code)
    exe = Path(tmp) / 't'
    cc = shlex.split(os.environ.get('CC', 'cc'))
    subprocess.run(cc + ['-std=gnu11', '-Wall', '-Wno-unused-function', f'-I{root / "include"}', str(Path(tmp) / 't.c'),
                         '-o', str(exe)], check=True)
    subprocess.run([str(exe)], timeout=20, check=True)

# A forwarding member: host_inode_forward asks member after member.
f = h.index('static void host_inode_forward(struct efs_raft_host *h, uint8_t req_type,\n')
f = h.index('{\n', f)
g = h.rindex('static void host_inode_forward(', 0, f)
forward = h[g:h.index('\n}\n', f) + 3]
k = h.index('static int host_no_second_hop(')  # K583: the forward loop asks it first
# the forward unit is not a member's forwarded request
forward = 'static int host_from_member;\nstatic int host_hosts(struct efs_raft_host*h,uint8_t g){(void)h;(void)g;return 0;}\n#define EFS_RAFT_GROUP_SHARD 1\n#define EFS_RAFT_GROUP_SHARD2 2\n' + h[k:h.index('\n}\n', k) + 3] + forward
code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>
struct efs_raft_host{int n;};
static int host_request_unhosted, host_request_proposed; /* K664: not this unit's */
static int script[4],asked;          /* per member: 0 plain NOT_PRIMARY, 1 the cut mark, 2 no reply, 3 OK */
static int host_pick_peer(struct efs_raft_host*h,const uint8_t*g,int ng,int skip){(void)g;(void)ng;(void)skip;return asked<h->n?asked:-1;}
static void host_fwd_leader_note(uint8_t g,int r){(void)g;(void)r;}
static int host_inode_rpc_peer(struct efs_raft_host*h,int rid,uint8_t t,const void*q,uint32_t n,uint8_t rt,void*out,uint32_t len){
 (void)h;(void)t;(void)q;(void)n;(void)rt;struct efs_msg_inode_reply*r=out;asked++;
 if(script[rid]==2)return -1;
 memset(r,0,len);r->status=script[rid]==3?EFS_INODE_RPC_OK:EFS_INODE_RPC_NOT_PRIMARY;r->uncached=script[rid]==1;return 0;}
''' + forward + r'''
static struct efs_msg_inode_reply run(int n,int a,int b,int c,int d){
 struct efs_raft_host h={n};struct efs_msg_inode_reply r;uint8_t g=0;
 script[0]=a;script[1]=b;script[2]=c;script[3]=d;asked=0;
 host_inode_forward(&h,EFS_MSG_INODE_CREATE,"",0,EFS_MSG_INODE_CREATE_REPLY,&r,&g,1);return r;}
int main(void){struct efs_msg_inode_reply r;
 r=run(4,1,0,0,0);assert(r.status==EFS_INODE_RPC_NOT_PRIMARY && r.uncached); /* mark, then plain: kept */
 r=run(4,1,2,2,2);assert(r.status==EFS_INODE_RPC_NOT_PRIMARY && r.uncached); /* mark, then lost replies: kept */
 r=run(4,0,1,0,0);assert(r.uncached);                                        /* mark from a later member */
 r=run(2,1,0,0,0);assert(r.uncached);                                        /* the peers run out */
 r=run(4,1,3,0,0);assert(r.status==EFS_INODE_RPC_OK && !r.uncached);         /* a verdict clears it */
 r=run(4,0,0,0,0);assert(r.status==EFS_INODE_RPC_NOT_PRIMARY && !r.uncached);
 puts("ok: a forwarding member keeps a peer's cut mark until a verdict");return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-k589-fwd-') as tmp:
    (Path(tmp) / 't.c').write_text(code)
    exe = Path(tmp) / 't'
    subprocess.run(cc + ['-std=gnu11', '-Wall', f'-I{root / "include"}', str(Path(tmp) / 't.c'), '-o', str(exe)], check=True)
    sys.exit(subprocess.run([str(exe)], timeout=20).returncode)
