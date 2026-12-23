#!/usr/bin/env python3
"""K114: repeat a lost READDIR page without publishing a partial cursor.

Compile the actual client function with deterministic transport seams. Retain
source, executable and command/exit records with EFS_U4_RAW_DIR (outside Git).
EFS_U4_SOURCE selects an explicit alternate inode_rpc.c for baseline/mutants.
"""
from pathlib import Path
import hashlib, json, os, shlex, subprocess, tempfile
from sanitize_env import cflags, wrap
root = Path(__file__).resolve().parents[1]
source = Path(os.environ.get('EFS_U4_SOURCE', root/'src/client/inode_rpc.c'))
s = source.read_text(); a = s.index('int efs_client_rpc_readdir_cur('); b = s.index('\n}', a)+2
code = r'''
#include "efs/protocol.h"
#include "efs/kv_key.h"
#include "efs/raft.h"
#define rpc_paced_conn(s,t,k,n) ((void)(t),(k)?raft_voter_conn_skip((s),(n),(k)):rpc_owner_conn_shard((s),(n))) /* K387: the pacing is test_k387_oneshot.py's */
#define efs_wait_now_ms() 0ull /* K387: a NULL conn here was not paced */
#include <assert.h>
#include <stdlib.h>
#include <string.h>
struct efs_conn { int id; }; static struct efs_conn conns[]={{1},{2}};
static int scenario, expired, sends, recvs, hooks, drops, releases, pauses;
static struct efs_msg_inode_readdir original;
static struct efs_inode *output; static uint32_t *out_n,*out_src,*out_done; static char *out_name;
static void unpublished(void){assert(*out_n==2&&*out_src==3&&*out_done==77&&!strcmp(out_name,"middle")&&output[0].ino==999);}
int efs_client_rpc_past_deadline(void){return expired;}
static struct efs_conn *rpc_owner_conn_shard(uint32_t sh,efs_node_id_t*n){(void)sh;*n=1;return &conns[0];}
static struct efs_conn *raft_voter_conn_skip(uint32_t sh,efs_node_id_t*n,efs_node_id_t skip){(void)sh;assert(skip==1||scenario==3);*n=2;return &conns[1];}
static void rpc_retry_peer(uint32_t sh,efs_node_id_t n,efs_node_id_t*t,efs_node_id_t*skip,int failed){(void)sh;(void)failed;*t=0;*skip=n;}
static void efs_client_conn_drop(efs_node_id_t n,struct efs_conn*c){assert(n==(unsigned)c->id);drops++;}
static void efs_client_conn_release(efs_node_id_t n,struct efs_conn*c){assert(n==(unsigned)c->id);releases++;}
static void efs_client_conn_await_reply(efs_node_id_t n,struct efs_conn*c){assert(n==(unsigned)c->id);assert(sends>hooks);hooks++;unpublished();}
static int rpc_prof_enabled(void){return 0;} static unsigned long long rpc_prof_now_us(void){return 0;}
static void rpc_prof_add(int t,unsigned long long a,unsigned long long b,unsigned long long c,unsigned long long d){(void)t;(void)a;(void)b;(void)c;(void)d;}
static int rpc_writer_retry_pause(unsigned a){(void)a;pauses++;return 0;}
static uint32_t raft_group_voters(uint8_t g,int n){(void)g;(void)n;return 7;}
static struct {uint32_t node_count;} g_client={3};static void rpc_forget_leader(uint8_t g,efs_node_id_t n,efs_node_id_t h){(void)g;(void)n;(void)h;}

static int rpc_status_to_efs(uint8_t s){return s==EFS_INODE_RPC_BUSY?EFS_ERR_BUSY:EFS_ERR_IO;}
void efs_readdir_trace(const char*w,uint32_t pe,uint64_t pa,uint32_t m,uint32_t as,const char*an,int rc,const struct efs_msg_inode_readdir_reply*r){(void)w;(void)pe;(void)pa;(void)m;(void)as;(void)an;(void)rc;(void)r;}
int efs_conn_send_msg(struct efs_conn*c,uint8_t t,const void*p,uint32_t n){
 assert(t==EFS_MSG_INODE_READDIR&&n==sizeof(original));unpublished();
 if(!sends){original=*(const struct efs_msg_inode_readdir*)p;assert(c->id==1);}
 else {assert(c->id==2);assert(!memcmp(&original,p,n));}
 sends++;return scenario==2&&sends==1?-1:0;
}
int efs_conn_recv_msg(struct efs_conn*c,uint8_t*t,void**p,uint32_t*n){
 (void)c;unpublished();recvs++;assert(hooks==recvs);
 struct efs_msg_inode_readdir_reply*r=calloc(1,sizeof(*r));assert(r);
 r->format=EFS_READDIR_FORMAT;r->status=EFS_INODE_RPC_OK;r->count=1;
 r->next_src=4;r->next_done=0;strcpy(r->next_name,"new-page");
 r->ents[0].ino=123;r->ents[0].mode=0100644;strcpy(r->ents[0].name,"entry");
 *p=r;*t=EFS_MSG_INODE_READDIR_REPLY;*n=efs_readdir_reply_len(r);
 if(scenario==3||((scenario==0||scenario==1||scenario==4)&&recvs==1)){
  /* Even a partially received frame must not become the resume point. */
  r->next_src=60;strcpy(r->next_name,"discarded");
  if(scenario==4)expired=1;
  return -1;
 }
 if(scenario==1)r->format++; /* malformed reply on the replacement member */
 return 0;
}
''' + s[s.index('static int rpc_hintless_refused('):s.index('\n}', s.index('static int rpc_hintless_refused('))+2] + s[a:b] + r'''
int main(void){
 for(scenario=0;scenario<5;scenario++){
  expired=sends=recvs=hooks=drops=releases=pauses=0;
  struct efs_inode entries[2]={{0}};entries[0].ino=999;
  uint32_t n=2,src=3,done=77;char name[EFS_MAX_NAME]="middle";
  output=entries;out_n=&n;out_src=&src;out_done=&done;out_name=name;
  int rc=efs_client_rpc_readdir_cur(1,42,entries,&n,&src,name,&done);
  if(scenario==0||scenario==2){assert(rc==EFS_OK&&sends==2&&drops==1&&releases==1&&!pauses);assert(n==1&&src==4&&!done&&!strcmp(name,"new-page")&&entries[0].ino==123);}
  if(scenario==1){assert(rc==EFS_ERR_PROTO&&sends==2&&drops==1&&releases==1);unpublished();}
  if(scenario==3){assert(rc==EFS_ERR_NET&&sends==3&&drops==3&&!releases&&!pauses);unpublished();}
  if(scenario==4){assert(rc==EFS_ERR_BUSY&&sends==1&&drops==1&&!releases);unpublished();}
 }
 return 0;
}
'''
def run(directory):
    p=directory/'readdir.c';p.write_text(code); exe=directory/'readdir'
    cc=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-Wno-unused-function']+cflags()+['-I'+str(root/'include'),str(p),'-o',str(exe)]
    record={'source':str(source),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'compile':cc,'run':wrap()+[str(exe)]}
    build=subprocess.run(cc,capture_output=True,text=True);record['build_exit']=build.returncode
    (directory/'build.log').write_text(build.stdout+build.stderr)
    if build.returncode==0:
        result=subprocess.run(record['run'],capture_output=True,text=True,timeout=5)
        record['run_exit']=result.returncode;(directory/'run.log').write_text(result.stdout+result.stderr)
        record['binary_sha256']=hashlib.sha256(exe.read_bytes()).hexdigest()
    record['harness_sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
    (directory/'record.json').write_text(json.dumps(record,indent=2)+'\n')
    assert build.returncode==0,build.stderr
    assert record['run_exit']==0,(record,(directory/'run.log').read_text())
if os.environ.get('EFS_U4_RAW_DIR'):
    directory=Path(os.environ['EFS_U4_RAW_DIR']);directory.mkdir(parents=True,exist_ok=False);run(directory)
else:
    with tempfile.TemporaryDirectory(prefix='efs-u4-readdir-') as d:run(Path(d))
print('K114 READDIR: lost reply/send, same cursor/bytes, alternate voter, malformed replacement, bounded exhaustion/deadline PASS')
