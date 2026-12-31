#!/usr/bin/env python3
"""Exercise production metadata read-entry selection without a cluster."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
s = (root/'src/client/inode_rpc.c').read_text()

def fn(signature):
    a = s.index(signature)
    return s[a:s.index('\n}', a)+2]

code = r'''
#include "efs/common.h"
#include "efs/protocol.h"
#include "metadata_read_route.h"
#include "efs/raft.h"
#include "efs/kv_key.h"
#include <sys/stat.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
struct efs_conn { unsigned id; };
static struct { unsigned node_count; } g_client={4};
static struct efs_conn conns[5]={{0},{1},{2},{3},{4}};
static unsigned down,unavailable,calls[5];
static efs_node_id_t leaders[2];
#define g_group_leader leaders
static efs_node_id_t g_last_ok[2] __attribute__((unused)); static void __attribute__((unused)) rpc_note_ok(uint8_t g, efs_node_id_t n){(void)g;(void)n;} enum { RPC_BUSY_MOVE_N = 3 };

static void (*efs_client_leader_moved)(void);
static struct efs_meta_read_routes g_read_routes={.mu=PTHREAD_MUTEX_INITIALIZER};
static efs_node_id_t rpc_leader_of(uint8_t g){return leaders[g>>1];}
static int efs_client_node_is_down(efs_node_id_t id){return !!(down&(1u<<id));}
#define efs_client_node_avoid efs_client_node_is_down
static struct efs_conn *efs_client_conn_get(efs_node_id_t id){assert(id>0&&id<=g_client.node_count);calls[id]++;return unavailable&(1u<<id)?NULL:&conns[id];}
static struct efs_conn *rpc_primary_conn(efs_node_id_t *out){(void)out;return NULL;}
''' + fn('static uint32_t raft_group_voters(') + fn('static struct efs_conn *raft_voter_conn_skip(') + fn('static struct efs_conn *raft_voter_conn(') + fn('static struct efs_conn *raft_dual_voter_conn(') + fn('static void rpc_note_leader(') + fn('static void rpc_learn_create_leader(') + r'''
static void reset(void){down=unavailable=0;memset(calls,0,sizeof(calls));leaders[0]=leaders[1]=0;g_client.node_count=4;}
int main(void){efs_node_id_t id=0;
 reset();
 struct efs_msg_inode_reply file={0};
 file.inode.parent=2;file.inode.ino=6;file.inode.mode=0100644;
 file.primary_id=1;rpc_learn_create_leader(2,&file);assert(!leaders[1]); /* nonvoter */
 file.primary_id=3;down=1u<<3;rpc_learn_create_leader(2,&file);assert(!leaders[1]);
 down=0;file.inode.ino=7;rpc_learn_create_leader(2,&file);assert(!leaders[1]);
 file.inode.ino=6;file.status=EFS_INODE_RPC_BUSY;rpc_learn_create_leader(2,&file);assert(!leaders[1]);
 file.status=EFS_INODE_RPC_OK;rpc_learn_create_leader(2,&file);
 assert(!leaders[0] && leaders[1]==3 && raft_voter_conn_skip(2,&id,0)==&conns[3]);
 file.primary_id=4;rpc_learn_create_leader(2,&file);
 assert(leaders[1]==4 && raft_voter_conn_skip(2,&id,0)==&conns[4]);
 assert(raft_voter_conn_skip(2,&id,4)!=&conns[4]); /* refusal */
 reset();
 assert(offsetof(struct efs_msg_inode_reply,read_node_id)==1);
 assert(offsetof(struct efs_msg_inode_reply,primary_id)==4);
 assert(offsetof(struct efs_msg_inode_reply,inode)==8);
 assert(sizeof(struct efs_msg_inode_reply)==8+sizeof(struct efs_inode));
 struct efs_meta_read_routes routes={.mu=PTHREAD_MUTEX_INITIALIZER};
 unsigned char request[16]={1};
 uint64_t key=efs_meta_read_route_key(EFS_MSG_INODE_GETATTR,request,sizeof(request));
 assert(!efs_meta_read_route_get(&routes,key));efs_meta_read_route_note(&routes,key,4);
 assert(efs_meta_read_route_get(&routes,key)==4);
 request[0]=2;assert(efs_meta_read_route_key(EFS_MSG_INODE_GETATTR,request,sizeof(request))!=key);
 assert(efs_meta_read_route_key(EFS_MSG_INODE_LOOKUP,request,sizeof(request))!=key);
 efs_meta_read_route_note(&routes,key+EFS_META_READ_ROUTES,2);
 assert(!efs_meta_read_route_get(&routes,key));
 pthread_mutex_destroy(&routes.mu);
 efs_meta_read_route_note(&g_read_routes,key,4);rpc_note_leader(2,4);
 assert(!efs_meta_read_route_get(&g_read_routes,key));
 efs_meta_read_route_note(&g_read_routes,key,4);rpc_note_leader(2,4);
 assert(efs_meta_read_route_get(&g_read_routes,key)==4);
 rpc_note_leader(2,3);assert(!efs_meta_read_route_get(&g_read_routes,key));
 reset();leaders[0]=1;leaders[1]=4;
 assert(raft_voter_conn_skip(1,&id,0)==&conns[1]&&id==1);
 assert(raft_voter_conn_skip(2,&id,0)==&conns[4]&&id==4);
 reset();leaders[0]=3;assert(raft_voter_conn_skip(1,&id,0)==&conns[3]&&id==3);
 reset();leaders[0]=3;assert(raft_voter_conn_skip(1,&id,3)==&conns[1]&&id==1&&!calls[3]);
 reset();assert(raft_dual_voter_conn(&id,2)==&conns[3]&&id==3&&!calls[2]);
 reset();down=1u<<2;assert(raft_voter_conn_skip(2,&id,0)==&conns[3]&&id==3&&!calls[2]);
 reset();unavailable=1u<<1;assert(raft_voter_conn_skip(1,&id,0)==&conns[2]&&id==2&&calls[1]==1);
 for(unsigned n=1;n<=3;n++){reset();g_client.node_count=n;leaders[0]=leaders[1]=n;assert(raft_voter_conn_skip(2,&id,0)==&conns[n]&&id==n);}
 puts("metadata read routes: reply ABI, keyed cache/eviction, leader-change invalidation, original cold leader choice and skip/down/pool fallback PASS");
}
'''
with tempfile.TemporaryDirectory(prefix='efs-meta-read-route-') as d:
    p=Path(d)/'test.c'
    p.write_text(code)
    subprocess.run(['cc','-std=c99','-Wall','-Wextra','-Werror','-I'+str(root/'include'),'-I'+str(root/'src/client'),str(p),'-o',str(p.with_suffix(''))],check=True)
    subprocess.run([str(p.with_suffix(''))],check=True)
