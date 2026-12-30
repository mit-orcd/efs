#!/usr/bin/env python3
"""Actual REPORT/append envelope, real ticket/metadata apply and cold recovery."""
from sanitize_env import libefs  # K416: the libefs.a this harness links
from sanitize_env import cflags  # a sanitized libefs.a needs the flags here too
from pathlib import Path
import re,subprocess,tempfile,os,shlex
root=Path(__file__).resolve().parents[1]
s=(root/'src/server/raft_host.c').read_text()
def fn(n):
 m=re.search(r'^static (?:int|void) '+n+r'\(',s,re.M);assert m,n
 return s[m.start():s.index('\n}',m.end())+2]
macros=[]
lines=iter(s.splitlines())
for line in lines:
 if re.match(r'^#define HOST_(PUBLISH_LEN|REPORT_PREFIX_LEN|REPORT_REC_LEN|REPORT_TICKET_LEN|PUBLICATION_LEN|PUB_F_\w+|REPORT_APPEND_\w+)\s',line):
  block=line
  while line.endswith('\\'):
   line=next(lines);block+='\n'+line
  macros.append(block)
code=r'''
#define main append_existing_test_main
#include "test_append_transaction.c"
#undef main
#include "efs/protocol.h"
#include "efs/meta_cmd.h"
#include "efs/put_ticket.h"
#include "efs/raft.h"
#include "efs/delegation.h"
struct efs_raft_host {struct efs_kv *kv;};
#if EFS_FAULTS
static int held_completion;
static int host_fault_append_hold(efs_ino_t ino,uint32_t shard){(void)ino;(void)shard;return held_completion;}
#endif
static uint64_t rd64be(const uint8_t*p){return efs_load_be64(p);}
static uint32_t rd32be(const uint8_t*p){return efs_load_be32(p);}
static void wr64be(uint8_t*p,uint64_t n){efs_store_be64(p,n);}
static void wr32be(uint8_t*p,uint32_t n){efs_store_be32(p,n);}
'''+ '\n'.join(macros)+'\n'+ '\n'.join(fn(n) for n in ['unpack_publication','unpack_report_ticket','pack_publish_cmd','pack_report_rec','apply_report_publish_cmd','host_report_append_decode','apply_report_append_cmd','host_report_append_pack'])+r'''
static void check(int cold,int fenced) {
 char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-report-append-XXXXXX");if(cold)assert(efs_test_mkdtemp(dir));
 struct efs_kv *kv=cold?efs_kv_lsm_open(dir,NULL):efs_kv_mem_create();assert(kv);
 efs_ino_t ino;uint64_t gen;fixture(kv,&ino,&gen);
 struct efs_meta_row row;assert(!efs_meta_apply_get_inode(kv,ino,&row));row.active_lanes=1;row.base_size=200;
 uint32_t shard=efs_kv_inode_shard(ino);uint8_t ik[EFS_KV_KEY_MAX],iv[EFS_META_INO_BYTES];uint32_t kl;
 assert(!efs_kv_key_inode(shard,ino,ik,&kl));assert(!efs_meta_pack_inode(&row,iv,sizeof(iv)));assert(!efs_kv_put(kv,ik,kl,iv,sizeof(iv)));
 struct efs_opid_req q=identity(1,0);assert(!efs_session_create(kv,q.id.client_uuid,1));assert(!efs_session_register(kv,q.id.client_uuid,1,shard));
 struct efs_meta_append_plan *plan=malloc(sizeof(*plan));assert(plan);
 assert(!efs_meta_capture_append(kv,ino,1,&q,decision,kv,plan));assert(plan->offset==200);assert(!efs_meta_apply_append_atomic(kv,plan,&q));
 struct efs_meta_pub pub=publication(ino,gen,0,201,0);pub.content_epoch=row.content_epoch;
 pub.expected_gen=10;pub.fresh_object=1;pub.ticketed=1;pub.put_id=q.id;pub.publication_id=q.id;
 pub.candidate_gen=efs_meta_candidate_gen(q.id.client_uuid,1,q.id.seq,0,0);
 pub.delta_off=200;pub.delta_len=1;pub.put_fragment_len=65536;pub.put_member_mask=15;
 struct efs_put_ticket ticket;assert(!efs_put_ticket_from_pub(&pub,&ticket));{int rc=efs_put_ticket_admit(kv,&ticket);fprintf(stderr,"ticket admit rc=%d shard=%u lane=%u\n",rc,shard,efs_kv_lane_shard(ino,0));assert(!rc);}
 uint8_t entry[HOST_REPORT_APPEND_PUB_LEN],joined[HOST_REPORT_APPEND_LEN],bad[HOST_REPORT_APPEND_LEN];uint32_t len=0;
 entry[0]=EFS_MD_CMD_REPORT_PUBLISH;efs_report_session_pack(entry+1,&q.id);
 assert(!pack_report_rec(entry+HOST_REPORT_PREFIX_LEN,&len,&pub,0));assert(len==HOST_REPORT_REC_LEN);
 struct efs_raft_host h={kv};uint8_t group=efs_raft_shard_group(shard);
 if(fenced==3) {
  struct efs_opid_req next=identity(2,0);
  assert(!efs_meta_capture_append(kv,ino,1,&next,decision,kv,plan));
  assert(!efs_meta_apply_append_atomic(kv,plan,&next));
  uint32_t total=0;assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&total)&&total==2);
  assert(!host_report_append_pack(&h,entry,sizeof(entry),group,joined));
  if(cold)efs_kv_lsm_close(kv);else efs_kv_mem_free(kv);free(plan);return;
 }
 assert(host_report_append_pack(&h,entry,sizeof(entry),group,joined));
#if EFS_FAULTS
 held_completion=1;assert(!host_report_append_pack(&h,entry,sizeof(entry),group,joined));held_completion=0;
#endif
 struct efs_meta_pub decoded;struct efs_opid owner;
 assert(!host_report_append_decode(joined,sizeof(joined),group,&decoded,&owner));
 if(fenced) {
  if(fenced==1)assert(!efs_session_fence_local(kv,shard,q.id.client_uuid,2));
  else assert(!efs_put_ticket_reject(kv,&ticket));
  assert(apply_report_append_cmd(&h,joined,sizeof(joined),group)!=EFS_OK);
  uint32_t open;assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open)&&open==1);
  if(cold)efs_kv_lsm_close(kv);else efs_kv_mem_free(kv);free(plan);return;
 }
 const unsigned c=1+HOST_REPORT_APPEND_PUB_LEN;
 unsigned fields[]={0,1,1+HOST_REPORT_PREFIX_LEN,c,c+1,c+9,c+17,c+25,c+41,c+45,c+53,c+61,c+69,c+85,c+97,c+98};
 for(unsigned i=0;i<sizeof(fields)/sizeof(fields[0]);i++) {
  memcpy(bad,joined,sizeof(bad));bad[fields[i]]^=1;
  assert(apply_report_append_cmd(&h,bad,sizeof(bad),group)!=EFS_OK);
  uint32_t open=0;assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open)&&open==1);
  uint32_t state;assert(!efs_put_ticket_state(kv,&ticket,&state)&&state==EFS_PUT_TICKET_ADMITTED);
 }
 assert(apply_report_append_cmd(&h,joined,sizeof(joined)-1,group)!=EFS_OK);
 assert(apply_report_append_cmd(&h,joined,sizeof(joined),group^2)!=EFS_OK);
 if(cold) {
  assert(!efs_kv_lsm_apply_begin(kv));assert(!apply_report_append_cmd(&h,joined,sizeof(joined),group));
  assert(!efs_kv_lsm_apply_end(kv,NULL)); /* failed outer apply: discard BOTH changes */
  efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);h.kv=kv;
  uint32_t open,state;assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open)&&open==1);
  assert(!efs_put_ticket_state(kv,&ticket,&state)&&state==EFS_PUT_TICKET_ADMITTED);
 }
 /* An exact reservation sequence mismatch must leave OPEN, even when the
  * publication itself is valid. This is the late/reused-offset safety join. */
 memcpy(bad,joined,sizeof(bad));bad[c+96]^=1;
 assert(apply_report_append_cmd(&h,bad,sizeof(bad),group)==EFS_ERR_STALE);
 uint32_t open;assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open)&&open==1);
 if(cold)assert(!efs_kv_lsm_apply_begin(kv));
 assert(!apply_report_append_cmd(&h,joined,sizeof(joined),group));
 if(cold){uint8_t k[1]={250},v[1]={1};struct efs_kv_item cursor={EFS_KV_PUT,k,1,v,1};assert(!efs_kv_lsm_apply_end(kv,&cursor));efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(dir,NULL);assert(kv);h.kv=kv;}
 assert(!efs_meta_apply_append_state(kv,ino,NULL,NULL,&open)&&!open);
 uint32_t state;assert(!efs_put_ticket_state(kv,&ticket,&state)&&state==EFS_PUT_TICKET_PUBLISHED);
 assert(!apply_report_append_cmd(&h,joined,sizeof(joined),group)); /* exact replay */
 if(cold)efs_kv_lsm_close(kv);else efs_kv_mem_free(kv);free(plan);
}
int main(void){check(0,0);check(1,0);check(0,1);check(1,1);check(0,2);check(1,2);check(0,3);check(1,3);puts("report append join: exact reservation, envelope refusals, publication-first, replay, multi-open fallback and cold recovery PASS");return 0;}
'''
with tempfile.TemporaryDirectory(prefix='efs-report-append-') as d:
 p=Path(d)/'test.c';p.write_text('#define host_read_mark(h,s) ((void)0)\n#define host_read_mark_group(h,g) ((void)0)\n#define host_read_mark_all() ((void)0)\n' + code)
 for faults in (0,1):
  subprocess.run(shlex.split(os.environ.get('CC','cc'))+cflags()+['-D_GNU_SOURCE',f'-DEFS_FAULTS={faults}','-std=gnu11','-O1','-g','-I'+str(root/'include'),'-I'+str(root/'tests'),str(p),libefs(),'-pthread','-lm','-o',str(p.with_suffix(''))],check=True)
  subprocess.run([str(p.with_suffix(''))],check=True,timeout=90)
