#!/usr/bin/env python3
"""K136: compile real captured CREATE batch/codec over the memory KV.
Any foreign read or write aborts. Allocator/session/receipt/expiry collaborators
are controlled stand-ins; their own algorithms are tested by test_meta_apply.
This unit guards actual batch routing, not Linux daemon transport/snapshots.
"""
from pathlib import Path
import os, shlex, subprocess, tempfile, contextlib, json, hashlib
import csrc
root=Path(__file__).resolve().parents[1]
s=csrc.module('meta_apply')
def fn(head):
    a=s.index(head);return s[a:s.index('\n}',a)+2]
code=r'''
#include <assert.h>
#include <stdio.h>
#include "rows.h"
#include "init.h"
#include "lookup.h"
static uint8_t group;static int missing_parent;static int replay;static efs_ino_t saved;
static void own(const uint8_t *key,uint32_t n) {
 assert(n>=3 && efs_raft_shard_group(((uint32_t)key[0]<<8)|key[1])==group);
}
static int checked_get(struct efs_kv *kv,const uint8_t *key,uint32_t n,uint8_t *v,uint32_t *vn) {
 own(key,n);return efs_kv_get(kv,key,n,v,vn);
}
#define efs_kv_get checked_get
int efs_txn_key_exclusive(struct efs_kv *kv,const uint8_t *key,uint32_t n) {(void)kv;own(key,n);return EFS_OK;}  /* K189: no intents here; test_meta_apply covers BUSY */
int meta_write_batch(struct efs_kv *kv,const struct efs_kv_item *it,uint32_t n) {
 for(uint32_t i=0;i<n;i++)own(it[i].key,it[i].klen);
 return efs_kv_batch(kv,it,n);
}
int efs_meta_apply_get_inode(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *out) {if(missing_parent)return EFS_ERR_NOT_FOUND;assert(0 && "foreign parent read");return EFS_ERR_IO;}
int efs_meta_apply_get_parent_row(struct efs_kv *kv,efs_ino_t ino,struct efs_meta_row *out) {return efs_meta_apply_get_inode(kv,ino,out);}  /* K161: the intent-aware parent read is the plain one when this unit has no intents */
int efs_meta_apply_lookup(struct efs_kv *kv,efs_ino_t parent,const char *name,struct efs_meta_dentry *out) {assert(0 && "foreign lookup");return EFS_ERR_IO;}
int efs_meta_apply_export_salt(struct efs_kv *kv,uint64_t *salt) {assert(0 && "missing mkdir parent passed validation");return EFS_ERR_IO;}
void efs_meta_dir_note_entry(struct efs_meta_row *row,int delta) {assert(0 && "foreign parent write");}
void efs_dir_spread_note(efs_ino_t ino) {assert(0 && "SPLITTING needs transaction");}
int efs_kv_lsm_require_reader(struct efs_kv *kv,uint32_t required) {(void)kv;(void)required;return EFS_OK;}  /* symlink reader gate; memory KV has no format floor */
int efs_session_accept(struct efs_kv *kv,uint32_t sh,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch) {assert(efs_raft_shard_group(sh)==group);return EFS_OK;}
int efs_session_accept_floor(struct efs_kv *kv,uint32_t sh,const uint8_t u[EFS_OPID_UUID_LEN],uint32_t e,uint64_t *fo,uint64_t *fw){if(fo)*fo=0;if(fw)*fw=0;return efs_session_accept(kv,sh,u,e);} /* K150: nothing collected here */
int efs_opid_req_valid(const struct efs_opid_req *q) {return q && q->id.seq && q->id.session_epoch;}
int efs_meta_apply_opid_probe(struct efs_kv *kv,uint32_t sh,const struct efs_opid *id,struct efs_opid_reply *out) {
 assert(efs_raft_shard_group(sh)==group);out->rc=EFS_OK;out->ino=saved;return replay;
}
int opid_hosted(const struct efs_opid *id) {return 1;}
int opid_item(struct efs_kv *kv,uint32_t sh,const struct efs_opid_req *q,const struct efs_opid_reply *rep,uint8_t *key,uint8_t *val,struct efs_kv_item *it) {
 assert(efs_raft_shard_group(sh)==group);saved=rep->ino;return 0;
}
int alloc_hint_or_next(struct efs_kv *kv,uint32_t sh,efs_ino_t want,efs_ino_t *ino,efs_ino_t *next) {
 assert(efs_raft_shard_group(sh)==group);*ino=want;*next=want+(1u<<EFS_KV_SHARD_BITS);return EFS_OK;
}
int alloc_next_free(struct efs_kv *kv,uint32_t sh,efs_ino_t *ino,efs_ino_t *next) {assert(0);return EFS_ERR_IO;}
int alloc_key_claim(struct efs_kv *kv,const uint8_t *key,uint32_t n,uint8_t *ver,uint32_t *vn,uint8_t val[8]) {
 own(key,n);memcpy(ver,key,n);ver[2]=EFS_KV_KIND_PVER;*vn=n;memset(val,0,8);return EFS_OK;
}
static int expiry_local_default(struct efs_kv *kv,efs_ino_t parent,uint8_t g,uint64_t now,struct efs_expiry_record *out) {assert(0);return EFS_ERR_IO;}
int efs_expiry_plan(struct efs_kv *kv,efs_ino_t ino,uint64_t gen,uint64_t expected,const struct efs_expiry_record *r,struct efs_expiry_change *c) {assert(0);return EFS_ERR_IO;}
int efs_lease_pending_value(uint64_t token,uint8_t out[EFS_LEASE_PENDING_VALUE_LEN]) {memset(out,0,EFS_LEASE_PENDING_VALUE_LEN);return EFS_OK;}
'''
# Keep the actual batch, lane codecs, routing and dentry lookup. Omit only
# collaborators named above, rather than substituting an alternate CREATE.
code+='\n'.join(fn(x) for x in ('void pack_lane(', 'int unpack_lane(', 'void pack_inode(',
    'void pack_dentry(', 'int unpack_dentry(', 'int dir_lane_stamp(', 'int dseq_bump(',
    'int efs_meta_capture_dir_retire_lane('))
# CREATE resolves the name from the parent row it already holds.
code+='\nint dent_get_tx(struct efs_kv *kv,uint32_t sh,efs_ino_t p,const char *name,efs_txn_coord_fn coord,void *ctx,struct efs_meta_dentry *out){(void)coord;(void)ctx;return dent_get(kv,sh,p,name,out);}\n'
code+=fn('int efs_meta_apply_lookup_row_tx(')+'\n'
code+=r'''
int dent_get(struct efs_kv *kv,uint32_t sh,efs_ino_t p,const char *name,struct efs_meta_dentry *out) {
 uint8_t key[EFS_KV_KEY_MAX],val[DENT_VAL];uint32_t kn=0,vn=sizeof(val);
 int rc=efs_kv_key_dentry(sh,p,name,key,&kn);if(!rc)rc=efs_kv_get(kv,key,kn,val,&vn);
 return rc?rc:unpack_dentry(val,vn,out);
}
'''+fn('static int create_name_busy(')+fn('static int create_file_batch(')+fn('int efs_meta_apply_create_file_captured(')+fn('static int mkdir_batch(')+r'''
int main(void) {
 struct efs_kv *kv=efs_kv_mem_create();char name[32];uint32_t sh;
 for(unsigned i=0;;i++) {snprintf(name,sizeof(name),"n%u",i);sh=efs_kv_dentry_shard(1,name,EFS_META_LAYOUT_HASHED);if(efs_raft_shard_group(sh)!=efs_raft_shard_group(1))break;}
 group=efs_raft_shard_group(sh);
 uint8_t tk[EFS_KV_KEY_MAX],tv[DENT_VAL];uint32_t tn=0;
 struct efs_meta_dentry tomb={.type=EFS_META_DENT_TOMBSTONE};
 assert(!efs_kv_key_dentry(sh,1,name,tk,&tn));pack_dentry(tv,&tomb);
 assert(!efs_kv_put(kv,tk,tn,tv,sizeof(tv))); /* tombstone is absence, not EEXIST */
 struct efs_meta_create_parent capture={.generation=1,.mtime_gen=7,.group=group};
 struct efs_meta_attrs at={.now=100};efs_ino_t want=sh+(1u<<EFS_KV_SHARD_BITS),ino=0;
 assert(!efs_meta_apply_create_file_captured(kv,&at,1,S_IFREG|0644,name,want,&capture,NULL,NULL,0,0,&ino)&&ino==want);
 uint8_t key[EFS_KV_KEY_MAX],val[LANE_VAL];uint32_t kn=0,vn=sizeof(val);struct lane_rec ln;
 assert(!efs_kv_key_dir_lane(sh,1,1,efs_kv_dir_lane(name),key,&kn));assert(!efs_kv_get(kv,key,kn,val,&vn));assert(!unpack_lane(val,vn,&ln));
 assert(ln.mtime_gen==7&&ln.max_mtime==100&&ln.seq==1);
 uint64_t writes=efs_kv_mem_batches(kv);assert(efs_meta_apply_create_file_captured(kv,&at,1,S_IFREG|0644,name,want,&capture,NULL,NULL,0,0,&ino)==EFS_ERR_EXIST);assert(efs_kv_mem_batches(kv)==writes);
 /* Controlled receipt hit: production batch must return before namespace
  * effects, even though the dentry now exists. */
 struct efs_opid_req q={.id={.session_epoch=1,.seq=1}};replay=1;saved=want;
 assert(!efs_meta_apply_create_file_captured(kv,&at,1,S_IFREG|0644,name,want,&capture,&q,NULL,0,0,&ino)&&ino==want);
 assert(efs_kv_mem_batches(kv)==writes);
 capture.group=efs_raft_shard_group(1);
 assert(efs_meta_apply_create_file_captured(kv,&at,1,S_IFREG|0644,name,want,&capture,NULL,NULL,0,0,&ino)==EFS_ERR_INVAL);
 assert(efs_kv_mem_batches(kv)==writes);
 /* The parent has been removed by a transaction whose lane participant
  * installs this retained marker. A previously captured CREATE must refuse
  * using only that lane's state, including after an own-group snapshot copy. */
 struct efs_meta_row retired={.ino=1,.generation=1,.mode=S_IFDIR|0755,
     .layout=EFS_META_LAYOUT_HASHED,.used_shards=1ull<<efs_kv_dir_lane(name)};
 uint8_t rk[EFS_KV_KEY_MAX],before[LANE_VAL],after[LANE_VAL];uint32_t rkn=0,bn=0;
 assert(!efs_meta_capture_dir_retire_lane(kv,&retired,efs_kv_dir_lane(name),rk,&rkn,before,&bn,after));
 assert(!efs_kv_put(kv,rk,rkn,after,sizeof(after)));
 char late[32];for(unsigned j=0;;j++){snprintf(late,sizeof(late),"late%u",j);if(efs_kv_dir_lane(late)==efs_kv_dir_lane(name))break;}
 capture.group=group;
 writes=efs_kv_mem_batches(kv);
 assert(efs_meta_apply_create_file_captured(kv,&at,1,S_IFREG|0644,late,want,&capture,NULL,NULL,0,0,&ino)==EFS_ERR_NOT_FOUND && "removed directory lane refuses captured create");
 assert(efs_kv_mem_batches(kv)==writes);
 struct efs_kv *snapshot=efs_kv_mem_create();assert(snapshot);
 assert(!efs_kv_put(snapshot,rk,rkn,after,sizeof(after)));
 assert(efs_meta_apply_create_file_captured(snapshot,&at,1,S_IFREG|0644,late,want,&capture,NULL,NULL,0,0,&ino)==EFS_ERR_NOT_FOUND && "own-group snapshot retains removed-directory authority");
 efs_kv_mem_free(snapshot);
 /* These ordinary/log helpers have no foreign-parent capture. Missing is
  * refusal even with a leader-selected FileID and layout. */
 missing_parent=1;replay=0;
 assert(create_file_batch(kv,&at,1,S_IFREG|0644,"absent",NULL,1,want,
     EFS_META_LAYOUT_HASHED,NULL,0,0,0,NULL,NULL,0,&ino)==EFS_ERR_NOT_FOUND);
 assert(mkdir_batch(kv,&at,1,S_IFDIR|0755,"absent-dir",1,want,
     EFS_META_LAYOUT_LOCAL,NULL,&ino)==EFS_ERR_NOT_FOUND);
 assert(efs_kv_mem_batches(kv)==writes);efs_kv_mem_free(kv);
 puts("K136 captured CREATE: own-group reads/writes, lane stamp, duplicate, receipt hit, wrong-group refusal PASS");
}
'''
artifact = os.environ.get('EFS_K136_ARTIFACT_DIR')
if artifact:
    Path(artifact).mkdir(parents=True, exist_ok=False)
with (contextlib.nullcontext(artifact) if artifact else
      tempfile.TemporaryDirectory(prefix='efs-k136-capture-',dir=os.environ.get('TMPDIR'))) as d:
    p=Path(d)/'t.c';p.write_text(code)
    command = shlex.split(os.environ.get('CC','cc'))+['-std=gnu11','-Wall','-Wextra','-Werror',
        '-Wno-unused-parameter','-I'+str(root/'include'),'-I'+str(root/'src/meta/meta_apply'),str(p),
        str(root/'src/kv/kv_mem.c'),str(root/'src/kv/kv_key.c'),'-o',str(p.with_suffix(''))]
    def run(command, label):
        result = subprocess.run(command, capture_output=True, text=True)
        print(result.stdout, end='')
        print(result.stderr, end='', file=__import__('sys').stderr)
        if artifact:
            (Path(d)/(label+'.json')).write_text(json.dumps({'command':command,
                'exit':result.returncode,'stdout':result.stdout,'stderr':result.stderr},indent=2))
        return result.returncode
    if run(command, 'compile'):
        raise SystemExit(2)
    if artifact:
        (Path(d)/'SHA256SUMS').write_text(''.join(hashlib.sha256(f.read_bytes()).hexdigest()+'  '+f.name+'\n'
            for f in (p,p.with_suffix(''))))
    raise SystemExit(1 if run([str(p.with_suffix(''))], 'run') else 0)
