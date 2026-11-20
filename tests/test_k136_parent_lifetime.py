#!/usr/bin/env python3
"""Production lane retirement and inode-reduce lifetime guard over memory KV.
Transaction record publication is a controlled collaborator, not a cluster proof.
"""
from pathlib import Path
import contextlib,hashlib,json,os,shlex,subprocess,tempfile
import csrc
root=Path(__file__).resolve().parents[1]
rows=csrc.module('meta_apply');host=csrc.module('raft_host');txn=Path(os.environ.get('EFS_TXN_SOURCE',root/'src/meta/txn.c')).read_text()
def fn(text,head):
    a=text.index(head);return text[a:text.index('\n}',a)+2]
code=r'''
#include "rows.h"
#include <assert.h>
#include <stdio.h>
#define KEY_MAX EFS_KV_KEY_MAX
#define VAL_MAX EFS_TXN_RECORD_MAX
static unsigned prepared;static int live,busy;
static int prepare_reduce_rec(struct efs_kv *kv,const struct efs_txid *tx,
 const struct efs_txn_parts *p,const uint8_t *key,uint32_t n,const uint8_t *pay,uint32_t len) {
 (void)kv;(void)tx;(void)p;(void)key;(void)n;(void)pay;(void)len;
 assert((live||busy) && "absent parent cannot acquire a reduce");prepared++;return busy?EFS_ERR_BUSY:EFS_OK;
}
'''
for head in ('void pack_lane(','int unpack_lane(','int dir_lane_stamp(',
             'int efs_meta_capture_dir_retire_lane(','void pack_inode(','int unpack_inode('):
    code+=fn(rows,head)+'\n'
code+=fn(rows,'int efs_meta_unpack_inode(')+'\n'
for head in ('static int key_kind(','void efs_txn_encode_ino_delta(','int efs_txn_prepare_ino_delta('):
    code+=fn(txn,head)+'\n'
code+=fn(txn,'int efs_txn_encode_excl_value(')+'\n'
code+=r'''
struct efs_raft_host {int unused;};struct host_idx_ref {int unused;};
static uint8_t captured_victim[EFS_META_INO_BYTES];static int sent;
static int host_prep_raw(struct efs_raft_host *h,uint32_t shard,int kind,
 const struct efs_txid *tx,const struct efs_txn_parts *parts,const uint8_t *key,
 uint32_t kl,const uint8_t *pay,uint32_t pn,struct host_idx_ref *ref,int *hint) {
 (void)h;(void)shard;(void)tx;(void)parts;(void)key;(void)kl;(void)ref;(void)hint;
 assert(kind==EFS_TXN_EXCL_VALUE && "victim deletion must compare captured bytes");
 assert(pn==9+EFS_META_INO_BYTES && pay[0]==EFS_TXN_DEL);
 assert(efs_load_be32(pay+1)==EFS_META_INO_BYTES && !efs_load_be32(pay+5));
 assert(!memcmp(pay+9,captured_victim,EFS_META_INO_BYTES) && "victim bitmap and generation are captured");
 sent++;return EFS_OK;
}
'''
code+=fn(host,'static int host_rmdir_victim_prepare(')+'\n'
code+=r'''
int main(void) {
 struct efs_kv *kv=efs_kv_mem_create();assert(kv);
 uint8_t key[EFS_KV_KEY_MAX],before[EFS_META_LANE_BYTES],after[EFS_META_LANE_BYTES];uint32_t kn=0,bn=0;
 struct efs_meta_row dir={.ino=3,.generation=1,.mode=S_IFDIR|0755,.layout=EFS_META_LAYOUT_HASHED,.used_shards=2};
 assert(!efs_meta_capture_dir_retire_lane(kv,&dir,1,key,&kn,before,&bn,after) && bn==EFS_TXN_ABSENT);
 struct lane_rec ln;assert(!unpack_lane(after,sizeof(after),&ln) && ln.fenced_epoch==UINT64_MAX && ln.seq==1);
 assert(!efs_kv_put(kv,key,kn,after,sizeof(after)));
 uint8_t saved[EFS_META_LANE_BYTES];memcpy(saved,after,sizeof(saved));
 assert(efs_meta_capture_dir_retire_lane(kv,&dir,1,key,&kn,before,&bn,after)==EFS_ERR_STALE);
 uint32_t n=sizeof(before);assert(!efs_kv_get(kv,key,kn,before,&n) && !memcmp(before,saved,n));
 struct efs_txid tx={{1}};struct efs_txn_parts p={.n=1,.shard={3}};
 struct efs_txn_ino_delta delta={.d_nents=1};
 assert(!efs_kv_key_inode(3,3,key,&kn));
 assert(efs_txn_prepare_ino_delta(kv,&tx,&p,key,kn,&delta)==EFS_ERR_NOT_FOUND && !prepared);
 uint8_t image[EFS_META_INO_BYTES];pack_inode(image,&dir);
 assert(!efs_kv_put(kv,key,kn,image,sizeof(image)));live=1;
 assert(!efs_txn_prepare_ino_delta(kv,&tx,&p,key,kn,&delta) && prepared==1);
 assert(!efs_kv_del(kv,key,kn));live=0;
 assert(efs_txn_prepare_ino_delta(kv,&tx,&p,key,kn,&delta)==EFS_ERR_NOT_FOUND && prepared==1);
 /* a pending creator intent on the absent row is retryable BUSY, never a definite NOT_FOUND */
 uint8_t ik[EFS_KV_KEY_MAX],iv[8]={1};uint32_t il=0;
 assert(!efs_kv_key_intent(key,kn,ik,&il) && !efs_kv_put(kv,ik,il,iv,sizeof(iv)));busy=1;
 assert(efs_txn_prepare_ino_delta(kv,&tx,&p,key,kn,&delta)==EFS_ERR_BUSY && prepared==2);
 assert(!efs_kv_del(kv,ik,il));busy=0;
 assert(efs_txn_prepare_ino_delta(kv,&tx,&p,key,kn,&delta)==EFS_ERR_NOT_FOUND && prepared==2);
 memset(captured_victim,0xa5,sizeof(captured_victim));
 struct efs_raft_host h={0};struct host_idx_ref ref={0};int hint=0;
 assert(!host_rmdir_victim_prepare(&h,3,&tx,&p,key,kn,captured_victim,&ref,&hint) && sent==1);
 efs_kv_mem_free(kv);puts("K136 parent lifetime: retained generation tombstone, no resurrection or absent-parent reduce PASS");
}
'''
artifact=os.environ.get('EFS_PARENT_ARTIFACT_DIR')
if artifact:Path(artifact).mkdir(parents=True,exist_ok=False)
with (contextlib.nullcontext(artifact) if artifact else tempfile.TemporaryDirectory(prefix='efs-parent-lifetime-')) as d:
 p=Path(d)/'test.c';p.write_text(code);binary=p.with_suffix('')
 command=shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror','-I'+str(root/'include'),
    '-I'+str(root/'src/meta/meta_apply'),str(p),str(root/'src/kv/kv_mem.c'),str(root/'src/kv/kv_key.c'),'-o',str(binary)]
 def run(command,label):
  result=subprocess.run(command,text=True,capture_output=True)
  print(result.stdout,end='');print(result.stderr,end='',file=__import__('sys').stderr)
  if artifact:(Path(d)/(label+'.json')).write_text(json.dumps({'command':command,'exit':result.returncode,'stdout':result.stdout,'stderr':result.stderr},indent=2))
  return result.returncode
 if run(command,'compile'):raise SystemExit(2)
 if artifact:(Path(d)/'SHA256SUMS').write_text(''.join(hashlib.sha256(f.read_bytes()).hexdigest()+'  '+f.name+'\n' for f in (p,binary)))
 raise SystemExit(1 if run([str(binary)],'run') else 0)
