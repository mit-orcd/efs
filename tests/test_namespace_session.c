#include "efs/meta_apply.h"
#include "efs/dir_layout.h"
#include "efs/raft.h"
#include "efs/session.h"
#include "efs/txn.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include <stdlib.h>
#include <unistd.h>
#include <sys/wait.h>
#include <dirent.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include "test_tmpdir.h"
static void namespace_effects(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);
 struct efs_meta_attrs at={.now=1};assert(!efs_meta_apply_init(kv,1));
 struct efs_opid_req q={.id={.session_epoch=1,.seq=1}};q.id.client_uuid[15]=127;
 assert(!efs_session_create(kv,q.id.client_uuid,1));assert(!efs_session_register(kv,q.id.client_uuid,1,1));
 assert(!efs_session_establish(kv,1,q.id.client_uuid,1));
 efs_ino_t ino=0,again=0,dir=0;struct efs_meta_dentry dent;struct efs_opid_reply rep;
 assert(!efs_meta_apply_create_file_log_op(kv,&at,1,S_IFREG|0600,"before",0,-1,&q,&ino));
 assert(!efs_meta_apply_create_file_log_op(kv,&at,1,S_IFREG|0600,"before",0,-1,&q,&again) && again==ino);
 assert(!efs_meta_apply_mkdir(kv,&at,1,S_IFDIR|0700,"dir",&dir));
 assert(!efs_session_begin_fence(kv,q.id.client_uuid));assert(!efs_session_fence_local(kv,1,q.id.client_uuid,2));
 assert(efs_meta_apply_opid_probe(kv,1,&q.id,&rep)==EFS_ERR_FENCED);
 assert(efs_meta_apply_create_file_log_op(kv,&at,1,S_IFREG|0600,"before",0,-1,&q,&again)==EFS_ERR_FENCED);
 q.id.seq=2;q.ack=1;
 assert(efs_meta_apply_create_file_log_op(kv,&at,1,S_IFREG|0600,"late",0,-1,&q,&again)==EFS_ERR_FENCED);
 assert(efs_meta_apply_lookup(kv,1,"late",&dent)==EFS_ERR_NOT_FOUND);
 assert(efs_meta_apply_mkdir_log_op(kv,&at,1,S_IFDIR|0700,"late-dir",0,-1,&q,&again)==EFS_ERR_FENCED);
 assert(efs_meta_apply_unlink_op(kv,1,"before",2,&q)==EFS_ERR_FENCED);
 assert(!efs_meta_apply_lookup(kv,1,"before",&dent) && dent.ino==ino);
 assert(efs_meta_apply_rmdir_op(kv,1,"dir",2,&q)==EFS_ERR_FENCED);
 assert(!efs_meta_apply_lookup(kv,1,"dir",&dent) && dent.ino==dir);
 /* K5: an identity never registered here is refused; no legacy effect. */
 q.id.client_uuid[15]=128;q.id.seq=1;q.ack=0;
 assert(efs_meta_apply_create_file_log_op(kv,&at,1,S_IFREG|0600,"legacy",0,-1,&q,&again)==EFS_ERR_UNREGISTERED);
 assert(efs_meta_apply_lookup(kv,1,"legacy",&dent)==EFS_ERR_NOT_FOUND);
 efs_kv_mem_free(kv);
}
static void shared_guards(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);
 struct efs_opid_req q={.id={.session_epoch=1,.seq=1}};q.id.client_uuid[15]=113;
 assert(!efs_session_create(kv,q.id.client_uuid,1));assert(!efs_session_register(kv,q.id.client_uuid,1,7));
 assert(!efs_session_establish(kv,7,q.id.client_uuid,1));
 struct efs_txid first={{1}},second={{2}},late={{3}};
 struct efs_txn_parts parts={.n=1,.shard={7}},wrong={.n=1,.shard={8}};
 uint8_t key[EFS_KV_KEY_MAX];uint32_t bytes=0;struct efs_opid_reply reply={.rc=EFS_OK,.ino=123};
 assert(!efs_kv_key_opid(7,q.id.client_uuid,1,key,&bytes));
 assert(efs_txn_prepare_opid(kv,&first,&parts,NULL,bytes,&q,&reply)==EFS_ERR_INVAL);
 assert(efs_txn_prepare_opid(kv,&first,&wrong,key,bytes,&q,&reply)==EFS_ERR_INVAL);
 assert(!efs_txn_prepare_opid(kv,&first,&parts,key,bytes,&q,&reply));
 q.id.seq=2;assert(!efs_txn_prepare_opid(kv,&second,&parts,key,bytes,&q,&reply));
 assert(!efs_session_begin_fence(kv,q.id.client_uuid));
 assert(efs_session_fence_local(kv,7,q.id.client_uuid,2)==EFS_ERR_BUSY);
 assert(!efs_txn_resolve(kv,&first,7,EFS_TXN_COMMIT));
 assert(efs_session_fence_local(kv,7,q.id.client_uuid,2)==EFS_ERR_BUSY);
 assert(!efs_txn_resolve(kv,&second,7,EFS_TXN_ABORT));
 assert(!efs_session_fence_local(kv,7,q.id.client_uuid,2));
 assert(efs_txn_prepare_opid(kv,&late,&parts,key,bytes,&q,&reply)==EFS_ERR_FENCED);
 assert(!efs_txn_resolve(kv,&first,7,EFS_TXN_COMMIT));
 assert(efs_session_accept(kv,7,q.id.client_uuid,1)==EFS_ERR_FENCED);
 struct efs_opid_req foreign=q;foreign.id.client_uuid[0]=1;
 assert(efs_txn_prepare_opid(kv,&late,&parts,key,bytes,&foreign,&reply)==EFS_ERR_INVAL);
 efs_kv_mem_free(kv);
}
/* Exit without closing the LSM: each acknowledged guard/floor must recover
 * from its WAL, including the interval with one committed and one pending. */
static void cold_shared_guards(void)
{
 char root[EFS_TEST_PATH];efs_test_path(root,sizeof(root),"efs-namespace-guards-XXXXXX");assert(efs_test_mkdtemp(root));
 struct efs_kv_lsm_cfg cfg={0};
 struct efs_opid_req q={.id={.session_epoch=1,.seq=1}};q.id.client_uuid[15]=114;
 struct efs_txid first={{31}},second={{32}},late={{33}};
 struct efs_txn_parts parts={.n=1,.shard={7}};
 for(unsigned phase=0;phase<4;phase++){
  pid_t pid=fork();assert(pid>=0);
  if(!pid){
   struct efs_kv *kv=efs_kv_lsm_open(root,&cfg);assert(kv);
   uint8_t key[EFS_KV_KEY_MAX];uint32_t bytes=0;struct efs_opid_reply reply={.rc=EFS_OK,.ino=123};
   assert(!efs_kv_key_opid(7,q.id.client_uuid,1,key,&bytes));
   if(!phase){
    assert(!efs_session_create(kv,q.id.client_uuid,1));assert(!efs_session_register(kv,q.id.client_uuid,1,7));
    assert(!efs_session_establish(kv,7,q.id.client_uuid,1));
    assert(!efs_txn_prepare_opid(kv,&first,&parts,key,bytes,&q,&reply));
    q.id.seq=2;assert(!efs_txn_prepare_opid(kv,&second,&parts,key,bytes,&q,&reply));
    assert(!efs_session_begin_fence(kv,q.id.client_uuid));
   }else if(phase==1){
    assert(efs_session_fence_local(kv,7,q.id.client_uuid,2)==EFS_ERR_BUSY);
    assert(!efs_txn_resolve(kv,&first,7,EFS_TXN_COMMIT));
    assert(efs_session_fence_local(kv,7,q.id.client_uuid,2)==EFS_ERR_BUSY);
   }else if(phase==2){
    assert(efs_session_fence_local(kv,7,q.id.client_uuid,2)==EFS_ERR_BUSY);
    assert(!efs_txn_resolve(kv,&second,7,EFS_TXN_ABORT));
    assert(!efs_session_fence_local(kv,7,q.id.client_uuid,2));
    assert(!efs_session_ack_fence(kv,q.id.client_uuid,7));assert(!efs_session_finish_fence(kv,q.id.client_uuid));
   }else{
    assert(efs_session_accept(kv,7,q.id.client_uuid,1)==EFS_ERR_FENCED);
    assert(!efs_txn_resolve(kv,&first,7,EFS_TXN_COMMIT));
    assert(!efs_txn_resolve(kv,&second,7,EFS_TXN_ABORT));
    assert(efs_txn_prepare_opid(kv,&late,&parts,key,bytes,&q,&reply)==EFS_ERR_FENCED);
    assert(efs_session_accept(kv,7,q.id.client_uuid,1)==EFS_ERR_FENCED);
   }
   _exit(0);
  }
  int status;assert(waitpid(pid,&status,0)==pid && WIFEXITED(status) && !WEXITSTATUS(status));
 }
 DIR *dir=opendir(root);assert(dir);struct dirent *entry;
 while((entry=readdir(dir))){if(!strcmp(entry->d_name,".") || !strcmp(entry->d_name,".."))continue;
  char path[1024];assert(snprintf(path,sizeof(path),"%s/%s",root,entry->d_name)<(int)sizeof(path));assert(!unlink(path));}
 assert(!closedir(dir) && !rmdir(root));
}
/* K138 (review of Nov 15): the first attempt of a remove is admitted while the directory is LOCAL (window on the parent's
 * shard); a split begins; the client resends the same identity and the gate admits it on the new dentry shard. The retry
 * must find the first attempt's receipt (it answers OK, applies nothing), and must never apply a second time: with the
 * name re-created in between, the retry used to remove the new file (data loss). */
static void split_retry_windows(void)
{
 for(int rev=0;rev<2;rev++) for(int isdir=0;isdir<2;isdir++) for(int recreate=1;recreate>=0;recreate--) {
  if(isdir==0 && recreate==1) fprintf(stderr,"K138 order: %s\n",rev?"retry applies first":"original applies first");
  struct efs_kv *kv=efs_kv_mem_create();assert(kv);assert(!efs_meta_apply_init(kv,1));
  uint32_t old=efs_kv_inode_shard(1);char name[32];uint32_t current=old;
  for(unsigned i=0;current==old || efs_raft_shard_group(current)!=efs_raft_shard_group(old);i++) {
   assert(i<1000);snprintf(name,sizeof(name),"k138r-%u",i);
   current=efs_kv_dentry_shard(1,name,EFS_META_LAYOUT_HASHED);
  }
  struct efs_meta_attrs at={.now=1};efs_ino_t ino=0,ino2=0;struct efs_meta_row row;struct efs_meta_dentry dent;
  assert(!(isdir?efs_meta_apply_mkdir(kv,&at,1,S_IFDIR|0700,name,&ino):
                efs_meta_apply_create_file(kv,&at,1,S_IFREG|0600,name,&ino)));
  struct efs_opid_req q={.id={.session_epoch=1,.seq=1}};q.id.client_uuid[15]=120;
  assert(!efs_session_create(kv,q.id.client_uuid,1));
  assert(!efs_session_register(kv,q.id.client_uuid,1,old));
  assert(!efs_session_establish(kv,old,q.id.client_uuid,1));
  uint8_t group=efs_raft_shard_group(old);
  #define REMOVE(adm) (isdir?efs_meta_apply_rmdir_group_admitted(kv,1,name,2,&q,group,adm): \
                             efs_meta_apply_unlink_admitted(kv,1,name,2,&q,adm))
  #define RECREATE() assert(!(isdir?efs_meta_apply_mkdir(kv,&at,1,S_IFDIR|0700,name,&ino2):\
                  efs_meta_apply_create_file(kv,&at,1,S_IFREG|0600,name,&ino2)) && ino2!=ino)
  /* rev=0: the original applies (admitted on `old` while LOCAL), then the split, then the retry (admitted on `current`).
   * rev=1: the split, then the retry applies first, then the original, whose probe must find the retry's receipt. */
  if(!rev) {
   assert(REMOVE(old)==EFS_OK);
   if(recreate) RECREATE();
  }
  assert(!efs_meta_dir_begin_split(kv,1));
  assert(!efs_meta_apply_get_inode(kv,1,&row) && row.layout==EFS_META_LAYOUT_SPLITTING);
  assert(efs_kv_dentry_shard(1,name,row.layout)==current);
  assert(!efs_session_register(kv,q.id.client_uuid,1,current));
  assert(!efs_session_establish(kv,current,q.id.client_uuid,1));
  if(!rev) assert(REMOVE(current)==EFS_OK);                 /* the retry: the receipt on the parent's shard */
  else {
   assert(REMOVE(current)==EFS_OK);                         /* the retry removes for real, receipt on `current` */
   if(recreate) RECREATE();
   assert(REMOVE(old)==EFS_OK);                             /* the original: the receipt on `current`, applies nothing */
  }
  if(recreate)
   assert(!efs_meta_apply_lookup(kv,1,name,&dent) && dent.ino==ino2);   /* the re-created name survives */
  else
   assert(efs_meta_apply_lookup(kv,1,name,&dent)==EFS_ERR_NOT_FOUND);
  /* fencing stays an error: the session fenced on the parent's shard, the retry's fallback probe reports it
   * (reverse order: the receipt on `current` is found first and answers OK, so there is nothing to fence-check) */
  assert(!efs_session_fence_local(kv,old,q.id.client_uuid,2));
  assert(REMOVE(current)==(rev?EFS_OK:EFS_ERR_FENCED));
  /* a session unregistered on a fallback shard is a miss, not an error: a new identity admitted on `current` only */
  q.id.client_uuid[15]=121;q.id.seq=1;
  assert(!efs_session_create(kv,q.id.client_uuid,1));
  assert(!efs_session_register(kv,q.id.client_uuid,1,current));
  assert(!efs_session_establish(kv,current,q.id.client_uuid,1));
  struct efs_opid_reply reply;
  assert(efs_meta_apply_remove_probe(kv,1,current,current,&q.id,&reply)==0);
  #undef REMOVE
  #undef RECREATE
  efs_kv_mem_free(kv);
 }
 puts("K138 retry admitted on the post-split shard finds the first attempt's receipt and never removes a re-created name PASS");
}

/* K154: a LOCAL remove commits its receipt on the parent's shard P; a split moves the name to a shard H in ANOTHER group; the
 * retry is admitted on H. The gate (host_remove_replay) now also reads P under the ReadIndex it ran on P's group; the apply
 * probe stays group-local (a group-B apply cannot read group A). What keeps the gate the only guard safe:
 *  - receipt there: the gate's read of P hits;
 *  - a first copy that applies after the split: the K136 own-group check (efs_meta_apply_name_in_group, used by the unlink
 *    apply, and the guard inside rmdir_group) refuses it BUSY without touching the re-created name;
 *  - a session fenced on P: the gate's read of P is FENCED, not a miss. */
static void foreign_group_receipt(void)
{

 {
  struct efs_kv *kv=efs_kv_mem_create();assert(kv);assert(!efs_meta_apply_init(kv,1));
  uint32_t old=efs_kv_inode_shard(1);char name[32],dname[32];uint32_t current=old;
  for(unsigned i=0;efs_raft_shard_group(current)==efs_raft_shard_group(old);i++) {
   assert(i<1000);snprintf(name,sizeof(name),"k154-%u",i);current=efs_kv_dentry_shard(1,name,EFS_META_LAYOUT_HASHED);
  }
  uint8_t group=efs_raft_shard_group(old);
  struct efs_meta_attrs at={.now=1};efs_ino_t ino=0,ino2=0;struct efs_opid_reply reply;
  assert(!efs_meta_apply_create_file(kv,&at,1,S_IFREG|0600,name,&ino));
  struct efs_opid_req q={.id={.session_epoch=1,.seq=1}};q.id.client_uuid[15]=130;
  assert(!efs_session_create(kv,q.id.client_uuid,1));
  assert(!efs_session_register(kv,q.id.client_uuid,1,old));assert(!efs_session_establish(kv,old,q.id.client_uuid,1));
  assert(efs_meta_apply_unlink_admitted(kv,1,name,2,&q,old)==EFS_OK);
  assert(!efs_meta_dir_begin_split(kv,1));
  assert(!efs_meta_apply_create_file(kv,&at,1,S_IFREG|0600,name,&ino2));
  for(unsigned i=0;;i++) {   /* a directory whose name is also in the other group */
   assert(i<1000);snprintf(dname,sizeof(dname),"k154d-%u",i);
   if(efs_raft_shard_group(efs_kv_dentry_shard(1,dname,EFS_META_LAYOUT_HASHED))!=group) break;
  }
  efs_ino_t dino=0;assert(!efs_meta_apply_mkdir(kv,&at,1,S_IFDIR|0700,dname,&dino));
  assert(!efs_session_register(kv,q.id.client_uuid,1,current));assert(!efs_session_establish(kv,current,q.id.client_uuid,1));
  assert(efs_meta_apply_opid_probe(kv,old,&q.id,&reply)==1);                     /* the gate reads P: the receipt is there */
  assert(efs_meta_apply_remove_probe(kv,1,current,current,&q.id,&reply)==0);     /* the group-local apply probe cannot */
  /* the first copy, ordered after the split in group A's log: refused, the new name stays */
  q.id.seq=2;
  assert(!efs_meta_apply_name_in_group(kv,1,name,group));
  assert(efs_meta_apply_rmdir_group_admitted(kv,1,dname,3,&q,group,old)==EFS_ERR_BUSY);   /* the rmdir apply, same rule */
  struct efs_meta_dentry dd;assert(!efs_meta_apply_lookup(kv,1,dname,&dd) && dd.ino==dino);
  struct efs_meta_dentry dent;assert(!efs_meta_apply_lookup(kv,1,name,&dent) && dent.ino==ino2);
  /* the session fenced and finished on P: the gate's read of P is FENCED, never a first attempt */
  q.id.seq=1;
  uint8_t wkey[EFS_KV_KEY_MAX],wval[EFS_OPID_VAL_MAX];uint32_t wlen=0,wvlen=sizeof(wval);
  assert(!efs_kv_key_opid(old,q.id.client_uuid,1,wkey,&wlen) && !efs_kv_get(kv,wkey,wlen,wval,&wvlen));   /* the receipt is stored */
  assert(!efs_session_begin_fence(kv,q.id.client_uuid));assert(!efs_session_fence_local(kv,old,q.id.client_uuid,2));
  /* fence_local itself collects the fenced epoch's window on this shard: the receipt is gone, only the floor answers */
  wvlen=sizeof(wval);assert(efs_kv_get(kv,wkey,wlen,wval,&wvlen)==EFS_ERR_NOT_FOUND);
  assert(efs_meta_apply_opid_probe(kv,old,&q.id,&reply)==EFS_ERR_FENCED);
  assert(!efs_session_fence_local(kv,current,q.id.client_uuid,2));
  assert(!efs_session_ack_fence(kv,q.id.client_uuid,old));assert(!efs_session_ack_fence(kv,q.id.client_uuid,current));
  assert(!efs_session_finish_fence(kv,q.id.client_uuid));
  assert(efs_meta_apply_opid_probe(kv,old,&q.id,&reply)==EFS_ERR_FENCED);
  efs_kv_mem_free(kv);
 }
 puts("K154 retry in the other group: the gate reads the parent's receipt, a late first copy is refused, a fenced session is FENCED PASS");
}
/* K154, transaction first copy: its PREPARE leaves a pending receipt on the window of the parent's shard P, so the gate's
 * read of P (host_opid_replay: a raw miss, then efs_txn_opid_replay) is BUSY while the coordinator has not decided, a hit
 * once it has committed, and a plain hit after RESOLVE materializes it. The retry never reads "no first copy" in between. */
static int coord_undecided(void *c,const struct efs_txid *t,uint32_t s,int *d){(void)c;(void)t;(void)s;*d=EFS_TXN_UNDECIDED;return EFS_OK;}
static int coord_commit(void *c,const struct efs_txid *t,uint32_t s,int *d){(void)c;(void)t;(void)s;*d=EFS_TXN_COMMIT;return EFS_OK;}
static void txn_first_copy_receipt(void)
{
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);
 uint32_t old=efs_kv_inode_shard(1);
 struct efs_opid_req q={.id={.session_epoch=1,.seq=1}};q.id.client_uuid[15]=131;
 assert(!efs_session_create(kv,q.id.client_uuid,1));assert(!efs_session_register(kv,q.id.client_uuid,1,old));
 assert(!efs_session_establish(kv,old,q.id.client_uuid,1));
 struct efs_txid t={{41}};struct efs_txn_parts parts={.n=1,.shard={(uint8_t)old}};
 uint8_t key[EFS_KV_KEY_MAX];uint32_t klen=0;struct efs_opid_reply reply={.rc=EFS_OK,.ino=77},got;
 assert(!efs_kv_key_opid(old,q.id.client_uuid,1,key,&klen));
 assert(!efs_txn_prepare_opid(kv,&t,&parts,key,klen,&q,&reply));                       /* PREPARE, not yet decided */
 assert(efs_meta_apply_opid_probe(kv,old,&q.id,&got)==0);                              /* the plain probe still misses... */
 assert(efs_txn_opid_replay(kv,key,klen,1,coord_undecided,NULL,&got)==EFS_ERR_BUSY);   /* ...the pending receipt answers BUSY */
 assert(efs_txn_opid_replay(kv,key,klen,1,coord_commit,NULL,&got)==1 && got.ino==77);  /* decided COMMIT, not resolved: a hit */
 assert(!efs_txn_resolve(kv,&t,old,EFS_TXN_COMMIT));
 assert(efs_meta_apply_opid_probe(kv,old,&q.id,&got)==1 && got.ino==77);               /* resolved: the window holds it */
 efs_kv_mem_free(kv);
 puts("K154 transaction first copy: pending receipt BUSY, committed receipt a hit, resolved receipt a hit PASS");
}
int main(void){split_retry_windows();foreign_group_receipt();txn_first_copy_receipt();namespace_effects();shared_guards();cold_shared_guards();puts("namespace session: fenced replay/effects refused; concurrent shared guards block revocation through commit/abort and delayed prepare; cold WAL guards/floors PASS");}
