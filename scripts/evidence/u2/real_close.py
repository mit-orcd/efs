#!/usr/bin/env python3
"""Real metadata/KV regression for the original host close drain.

Only the host container and waiter notification are fixtures. Lease, lock,
transaction, append and metadata functions are linked from production sources.
Output (including failures) must be fresh and outside Git. No daemon claim.
"""
from pathlib import Path
import hashlib,json,subprocess,sys
root=Path(__file__).resolve().parents[3]
out=Path(sys.argv[1]).resolve()
if out.is_relative_to(root):raise SystemExit('evidence must be outside Git')
out.mkdir(parents=True,exist_ok=False)
base='00d306feaf35400913ce9c24749470b11b858164'
current=(root/'src/server/raft_host.c').read_text()
baseline=subprocess.check_output(['git','show',base+':src/server/raft_host.c'],cwd=root,text=True)
prefix=r'''
#include "efs/meta_apply.h"
#include "efs/session.h"
#include "efs/raft.h"
#include "efs/lock.h"
#include "efs/txn.h"
#include "efs/meta_cmd.h"
#include "efs/kv_key.h"
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
struct efs_raft_host {struct efs_kv *kv;pthread_mutex_t wait_mu;};
static unsigned group,foreign_reads,accesses,signals;
static uint64_t rd64be(const uint8_t *p){uint64_t n=0;for(unsigned i=0;i<8;i++)n=n<<8|p[i];return n;}
static uint32_t rd32be(const uint8_t *p){return (uint32_t)p[0]<<24|(uint32_t)p[1]<<16|(uint32_t)p[2]<<8|p[3];}
static void wr64be(uint8_t *p,uint64_t n){for(unsigned i=0;i<8;i++)p[i]=n>>(56-8*i);}
static int is_own(const uint8_t *k,uint32_t n){return n>=2 && efs_raft_shard_group((uint32_t)k[0]<<8|k[1])==group;}
static void own(const uint8_t *k,uint32_t n){accesses++;if(!is_own(k,n)){
 fprintf(stderr,"foreign-group KV access shard=%u kind=%u own-group=%u\n",n>=2?((unsigned)k[0]<<8|k[1]):~0u,n>=3?k[2]:~0u,group);
 foreign_reads++;assert(0 && "real close touched foreign-group KV");}}
static void lock_wait_signal_locked(struct efs_raft_host *h,efs_ino_t ino){(void)h;(void)ino;signals++;}
static int checked_put(void *ctx,const uint8_t *k,uint32_t n,const uint8_t *v,uint32_t vn){own(k,n);return efs_kv_put(ctx,k,n,v,vn);}
static int checked_get(void *ctx,const uint8_t *k,uint32_t n,uint8_t *v,uint32_t *vn){own(k,n);return efs_kv_get(ctx,k,n,v,vn);}
static int checked_del(void *ctx,const uint8_t *k,uint32_t n){own(k,n);return efs_kv_del(ctx,k,n);}
typedef int (*visit)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t);
struct scan_ctx {visit cb;void *user;};
static int checked_cb(void *p,const uint8_t *k,uint32_t n,const uint8_t *v,uint32_t vn){struct scan_ctx *s=p;own(k,n);return s->cb(s->user,k,n,v,vn);}
static int checked_prefix(void *ctx,const uint8_t *k,uint32_t n,visit cb,void *user){own(k,n);struct scan_ctx s={cb,user};return efs_kv_scan_prefix(ctx,k,n,checked_cb,&s);}
static int checked_from(void *ctx,const uint8_t *k,uint32_t n,const uint8_t *start,uint32_t sn,visit cb,void *user){own(k,n);own(start,sn);struct scan_ctx s={cb,user};return efs_kv_scan_from(ctx,k,n,start,sn,checked_cb,&s);}
static int checked_scan(void *ctx,visit cb,void *user){(void)ctx;(void)cb;(void)user;assert(0 && "unscoped close scan");return EFS_ERR_INVAL;}
static int checked_batch(void *ctx,const struct efs_kv_item *items,uint32_t n){for(unsigned i=0;i<n;i++)own(items[i].key,items[i].klen);return efs_kv_batch(ctx,items,n);}
static const struct efs_kv_ops ops={.get=checked_get,.put=checked_put,.del=checked_del,.scan=checked_scan,.scan_prefix=checked_prefix,.scan_from=checked_from,.batch=checked_batch};
static int coord(void *ctx,const struct efs_txid *t,uint32_t shard,int *decision){return efs_txn_decision_get(ctx,shard,t,decision);}
static unsigned foreign_rows;
static int copy_own(void *ctx,const uint8_t *k,uint32_t n,const uint8_t *v,uint32_t vn){if(!is_own(k,n)){foreign_rows++;return 0;}return efs_kv_put(ctx,k,n,v,vn);}
static int compare_own(void *ctx,const uint8_t *k,uint32_t n,const uint8_t *v,uint32_t vn){if(!is_own(k,n))return 0;uint8_t b[65536];uint32_t bn=sizeof(b);assert(vn<=sizeof(b));assert(!efs_kv_get(ctx,k,n,b,&bn) && bn==vn && !memcmp(v,b,vn));return 0;}
'''
suffix=r'''
int main(void){
 struct efs_kv *a=efs_kv_mem_create(),*b=efs_kv_mem_create();assert(a&&b);
 struct efs_meta_attrs attrs={1000,1000,1000000000000000000ull};efs_ino_t ino=0;
 assert(!efs_meta_apply_init(a,attrs.now));
 assert(!efs_meta_apply_create_file(a,&attrs,EFS_ROOT_INO,S_IFREG|0644,"real-close",&ino));
 struct efs_meta_row row;assert(!efs_meta_apply_get_inode(a,ino,&row));
 group=efs_raft_shard_group(efs_kv_inode_shard(ino));
 unsigned lane;for(lane=0;lane<64;lane++)if(efs_raft_shard_group(efs_kv_lane_shard(ino,lane))!=group)break;
 assert(lane<64);assert(!efs_meta_apply_activate_lane(a,ino,lane));
 uint8_t uuid[16]={0};uuid[15]=7;
 for(unsigned shard=0;shard<EFS_SESSION_BITS;shard++)assert(!efs_session_establish(a,shard,uuid,1));
 assert(!efs_lease_open(a,ino,row.generation,uuid,1));
 struct efs_opid op={0};memcpy(op.client_uuid,uuid,16);op.session_epoch=1;op.seq=1;
 uint64_t off=~0ull;assert(!efs_meta_apply_append_reserve(a,ino,64,&op,coord,a,&off)&&off==0);
 uint8_t key[EFS_KV_KEY_MAX],cursor[24];uint32_t kn=0,vn=sizeof(cursor);
 assert(!efs_kv_key_append_cur(efs_kv_inode_shard(ino),ino,row.generation,key,&kn));
 assert(!efs_kv_get(a,key,kn,cursor,&vn)&&vn==24&&rd32be(cursor+16)==1);
 assert(!efs_kv_scan(a,copy_own,b)&&foreign_rows>0);
 /* A contains all foreign state, B none. Own-group bytes are identical. */
 assert(!efs_kv_scan(a,compare_own,b)&&!efs_kv_scan(b,compare_own,a));
 uint8_t cmd[38]={EFS_MD_CMD_SESSION,EFS_MD_SESS_LEASE_CLOSE};memcpy(cmd+2,uuid,16);cmd[21]=1;wr64be(cmd+22,ino);wr64be(cmd+30,row.generation);
 struct efs_kv *stores[2]={a,b};
 for(unsigned i=0;i<2;i++){
  struct efs_kv audited={.ops=&ops,.ctx=stores[i]};struct efs_raft_host h={.kv=&audited};assert(!pthread_mutex_init(&h.wait_mu,NULL));
  assert(!apply_close(&h,cmd,sizeof(cmd),41));
  assert(!efs_lease_any(&audited,ino,row.generation));
  assert(!efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(ino)),ino,key,&kn));key[2]=EFS_KV_KIND_CLOSE_STEP;
  uint8_t identity[EFS_CLOSE_STEP_VALUE];vn=sizeof(identity);assert(!efs_kv_get(&audited,key,kn,identity,&vn)&&vn==sizeof(identity));
  assert(rd64be(identity)==row.generation&&rd64be(identity+28)==41&&efs_close_step_identity_valid(identity));
  for(unsigned j=8;j<28;j++)assert(!identity[j]);
  assert(!efs_kv_key_append_cur(efs_kv_inode_shard(ino),ino,row.generation,key,&kn));vn=sizeof(cursor);
  assert(!efs_kv_get(&audited,key,kn,cursor,&vn)&&rd32be(cursor+16)==1);
  assert(!pthread_mutex_destroy(&h.wait_mu));
 }
 assert(!foreign_reads&&accesses&&signals==2);
 assert(!efs_kv_scan(a,compare_own,b)&&!efs_kv_scan(b,compare_own,a));
 printf("real close PASS: %u audited own-group accesses; identical own-state with %u foreign rows present/absent; deferred OPEN retained\n",accesses,foreign_rows);
 efs_kv_mem_free(a);efs_kv_mem_free(b);return 0;
}
'''
for name,source in [('baseline',baseline),('candidate',current)]:
 (out/(name+'-raft_host.c')).write_text(source)
 def function(head):
  start=source.index(head);return source[start:source.index('\n}',start)+2]+'\n'
 fixture=prefix
 if name=='baseline':fixture+='#define EFS_MD_CMD_CLOSE_CLEANUP 32\n'
 else:fixture+=function('static int host_lease_close_guard(')
 fixture+=function('static int host_lease_close_effects(')
 start=source.index('    case EFS_MD_SESS_LEASE_CLOSE:',source.index('static int apply_session_cmd('))
 end=source.index('    case EFS_MD_SESS_LEASE_EDGE_DEFERRED:',start)
 fixture+='''
#define HOST_SESS_LEASE_LEN 38
static int apply_close(struct efs_raft_host *h,const uint8_t *cmd,uint32_t clen,uint64_t index){
 uint32_t epoch=0;efs_ino_t ino=0;uint64_t gen=0;uint8_t uuid[16];memcpy(uuid,cmd+2,16);
 int rc=EFS_ERR_UNSUPPORTED,required_failure=0;(void)index;
 switch(cmd[1]){
'''+source[start:end]+'''default:return EFS_ERR_UNSUPPORTED;} (void)required_failure;return rc;}
'''+suffix
 program=out/(name+'.c');program.write_text(fixture)
 command=[sys.executable,str(root/'scripts/evidence/u2/portable_units.py'),str(out/(name+'-build')),'--test','test_session','--program',str(program)]
 result=subprocess.run(command,cwd=root,text=True,capture_output=True)
 (out/(name+'.json')).write_text(json.dumps(dict(command=command,exit=result.returncode,stdout=result.stdout,stderr=result.stderr),indent=2))
 run=out/(name+'-build/test_session-run.json')
 if not run.exists():raise SystemExit(name+' SETUP FAIL (retained)')
 run=json.loads(run.read_text());print(name,run,flush=True)
 if name=='baseline':
  if run['exit'] not in (-6,134) or 'real close touched foreign-group KV' not in run['stderr']:raise SystemExit('baseline did not reach semantic foreign-access assertion')
 elif result.returncode or run['exit']:raise SystemExit('candidate failed')
(out/'SHA256SUMS').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+str(p.relative_to(out))+'\n' for p in sorted(out.rglob('*')) if p.is_file()))
print('baseline real foreign-group access reproduced; candidate PASS; Linux/live NOTRUN')
