/* Isolated session + open-lease SM. No sockets, no Raft. */
#include "efs/common.h"
#include "efs/raft.h"
#include "efs/kv_snap.h"
#include "efs/session.h"
#include "efs/delegation.h"
#include "efs/txn.h"
#include "efs/meta_apply.h"
#include "efs/kv.h"
#include "efs/kv_lsm.h"
#include "efs/kv_key.h"
#include "efs/lock.h"
#include "efs/common.h"
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <dirent.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>
#include "test_tmpdir.h"
#include "../src/meta/meta_apply/init.h"

static int failures = 0;

#define CHECK(cond, msg)                                                      \
    do {                                                                      \
        if (!(cond)) {                                                        \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, msg);     \
            failures++;                                                       \
        }                                                                     \
    } while (0)

#define T0 1000000000000000000ull

static const struct efs_meta_attrs g_at = { 1000, 1000, T0 };

static void uuid_of(uint8_t u[EFS_OPID_UUID_LEN], uint8_t n)
{
    memset(u, 0, EFS_OPID_UUID_LEN);
    u[15] = n;
}


struct admission_fault {struct efs_kv *base;int error;unsigned batches;};
static int admission_get(void *ctx,const uint8_t*k,uint32_t kn,uint8_t*v,uint32_t*vn)
{ return efs_kv_get(((struct admission_fault*)ctx)->base,k,kn,v,vn); }
static int admission_prefix(void *ctx,const uint8_t*p,uint32_t pn,
    int (*cb)(void*,const uint8_t*,uint32_t,const uint8_t*,uint32_t),void*u)
{ return efs_kv_scan_prefix(((struct admission_fault*)ctx)->base,p,pn,cb,u); }
static int admission_batch(void *ctx,const struct efs_kv_item *items,uint32_t n)
{
    struct admission_fault *f=ctx;f->batches++;
    CHECK(n==2,"combined admission exactly two rows");
    return f->error?f->error:efs_kv_batch(f->base,items,n);
}
static void test_register_establish(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16];uuid_of(uuid,227);
    CHECK(kv!=NULL,"combined admission KV");if(!kv)return;
    struct efs_session_rec rec;
    CHECK(efs_session_register_establish(kv,uuid,1,7)==EFS_ERR_NOT_FOUND,"missing global never ACTIVE");
    CHECK(!efs_session_create(kv,uuid,1),"combined global create");
    static const struct efs_kv_ops ops={.get=admission_get,.scan_prefix=admission_prefix,.batch=admission_batch};
    struct admission_fault fault={kv,EFS_ERR_IO,0};struct efs_kv wrapped={&ops,&fault};
    int errors[]={EFS_ERR_IO,EFS_ERR_NOMEM};
    for(unsigned i=0;i<2;i++){
        fault.error=errors[i];
        CHECK(efs_session_register_establish(&wrapped,uuid,1,7)==errors[i],"batch failure audible");
        CHECK(!efs_session_get(kv,uuid,&rec) && !efs_session_bit_get(rec.touched,7),"failed batch no touched bit");
        CHECK(efs_session_accept(kv,7,uuid,1)==EFS_ERR_UNREGISTERED,"failed batch no floor");
    }
    fault.error=0;CHECK(!efs_session_register_establish(&wrapped,uuid,1,7),"atomic retry");
    CHECK(fault.batches==3 && !efs_session_accept(kv,7,uuid,1),"one batch establishes floor");
    CHECK(!efs_session_get(kv,uuid,&rec) && efs_session_bit_get(rec.touched,7),"one batch registers domain");
    CHECK(!efs_session_register_establish(kv,uuid,1,7),"combined idempotence");
    CHECK(!efs_session_begin_fence(kv,uuid),"BEGIN after combined includes participant");
    CHECK(efs_session_register_establish(kv,uuid,1,7)==EFS_ERR_STALE,"FENCING rejects even existing old bit");
    CHECK(efs_session_register_establish(kv,uuid,2,7)==EFS_ERR_BUSY,"new epoch waits for fence");
    CHECK(!efs_session_fence_local(kv,7,uuid,2) && !efs_session_ack_fence(kv,uuid,7) && !efs_session_finish_fence(kv,uuid),"full participant barrier");
    CHECK(!efs_session_register_establish(kv,uuid,2,7),"next ACTIVE epoch admitted");
    CHECK(efs_session_accept(kv,7,uuid,1)==EFS_ERR_FENCED && !efs_session_accept(kv,7,uuid,2),"floor retained");
    CHECK(efs_session_register_establish(kv,uuid,0,7)==EFS_ERR_INVAL,"zero epoch refused");
    CHECK(efs_session_register_establish(kv,uuid,2,EFS_SESSION_BITS)==EFS_ERR_INVAL,"invalid domain refused");
    struct efs_txid tx={{0}};tx.bytes[15]=81;struct efs_txn_parts parts={.n=1,.shard={7}};
    CHECK(!efs_session_prepare_owner(kv,7,uuid,2,&tx,&parts),"prepare session owner");
    CHECK(efs_session_register_establish(kv,uuid,2,7)==EFS_ERR_BUSY,"compound cannot overwrite prepared floor");
    CHECK(!efs_txn_resolve(kv,&tx,7,EFS_TXN_ABORT),"drain owner guard");
    efs_kv_mem_free(kv);
    char directory[EFS_TEST_PATH];efs_test_path(directory,sizeof(directory),"efs-session-admission-cold-XXXXXX");CHECK(efs_test_mkdtemp(directory)!=NULL,"cold admission directory");
    struct efs_kv_lsm_cfg cfg={0};kv=efs_kv_lsm_open(directory,&cfg);CHECK(kv!=NULL,"cold admission KV");
    if(kv){
        CHECK(!efs_session_create(kv,uuid,1) && !efs_session_register_establish(kv,uuid,1,7),"durable two-row admission");
        efs_kv_lsm_close(kv);kv=efs_kv_lsm_open(directory,&cfg);CHECK(kv!=NULL,"cold reopen");
        if(kv){CHECK(!efs_session_get(kv,uuid,&rec) && efs_session_bit_get(rec.touched,7) && !efs_session_accept(kv,7,uuid,1),"cold touched bit and floor survive together");efs_kv_lsm_close(kv);}
    }
}

static void test_register_and_fence(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    uint8_t u[EFS_OPID_UUID_LEN];
    struct efs_session_rec r;

    uuid_of(u, 1);
    CHECK(kv != NULL, "kv");
    CHECK(efs_session_register(kv, u, 1, 1) == EFS_ERR_NOT_FOUND,
          "register missing owner before create");
    CHECK(efs_session_create(kv, u, 1) == EFS_OK, "create");
    CHECK(efs_session_create(kv, u, 1) == EFS_OK, "create idemp");
    CHECK(efs_session_register(kv, u, 1, 1) == EFS_OK, "reg 1");
    CHECK(efs_session_register(kv, u, 1, 1) == EFS_OK, "reg 1 idemp");
    CHECK(efs_session_establish(kv, 1, u, 1) == EFS_OK, "est");
    CHECK(efs_session_accept(kv, 1, u, 1) == EFS_OK, "accept");
    CHECK(efs_session_accept(kv, 2, u, 1) == EFS_ERR_UNREGISTERED, "need register");
    CHECK(efs_session_fence_finished(kv, u, 1) == EFS_ERR_NOT_FOUND, "live owner releases nothing");
    CHECK(efs_session_begin_fence(kv, u) == EFS_OK, "begin");
    CHECK(efs_session_begin_fence(kv, u) == EFS_OK, "begin idemp");
    CHECK(efs_session_register(kv, u, 1, 2) == EFS_ERR_STALE, "no new shard");
    CHECK(efs_session_register(kv, u, 1, 1) == EFS_OK, "old bit idemp");
    CHECK(efs_session_register(kv, u, 2, 1) == EFS_ERR_BUSY, "new epoch waits");
    CHECK(efs_session_fence_local(kv, 1, u, 2) == EFS_OK, "fence local");
    CHECK(efs_session_accept(kv, 1, u, 1) == EFS_ERR_FENCED, "old epoch");
    CHECK(efs_session_accept(kv, 1, u, 2) == EFS_ERR_UNREGISTERED, "new not established");
    CHECK(efs_session_finish_fence(kv, u) == EFS_ERR_BUSY, "no ack");
    CHECK(efs_session_fence_finished(kv, u, 1) == EFS_ERR_NOT_FOUND,
          "no FINISH receipt, nothing released");
    CHECK(efs_session_ack_fence(kv, u, 1) == EFS_OK, "ack");
    CHECK(efs_session_ack_fence(kv, u, 1) == EFS_OK, "ack idemp");
    CHECK(efs_session_finish_fence(kv, u) == EFS_OK, "finish");
    CHECK(efs_session_get(kv, u, &r) == EFS_OK && r.state == EFS_SESSION_ACTIVE &&
              r.epoch == 2,
          "ACTIVE(2)");
    CHECK(efs_session_fence_finished(kv, u, 1) == EFS_OK, "D92: the completed fence is the receipt");
    CHECK(efs_session_fence_finished(kv, u, 2) == EFS_ERR_NOT_FOUND, "epoch 1's receipt does not release epoch 2");
    CHECK(efs_session_finish_fence_epoch(kv, u, 2) == EFS_OK, "replayed FINISH");
    CHECK(efs_session_fence_finished(kv, u, 1) == EFS_OK, "FINISH replay preserved the receipt");
    CHECK(efs_session_accept(kv, 1, u, 1) == EFS_ERR_FENCED, "still stale");
    CHECK(efs_session_register(kv, u, 2, 1) == EFS_OK, "reg epoch 2");
    CHECK(efs_session_establish(kv, 1, u, 2) == EFS_OK, "est 2");
    CHECK(efs_session_accept(kv, 1, u, 2) == EFS_OK, "accept 2");
    CHECK(efs_session_barrier_done(kv, u, 1) == EFS_OK, "barrier");
    efs_kv_mem_free(kv);
}

static void test_registered_before_establish_fence(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16]={0x73};
    CHECK(kv!=NULL,"first-touch fence KV");if(!kv)return;
    CHECK(efs_session_create(kv,uuid,1)==EFS_OK,"first-touch owner ACTIVE");
    CHECK(efs_session_register(kv,uuid,1,7)==EFS_OK,"participant registered before BEGIN");
    CHECK(efs_session_begin_fence(kv,uuid)==EFS_OK,"BEGIN captures registered participant");
    CHECK(efs_session_register(kv,uuid,1,7)==EFS_OK,"FENCING old-bit success is only idempotent");
    CHECK(efs_session_accept(kv,7,uuid,1)==EFS_ERR_UNREGISTERED,"floor is not yet established");
    CHECK(efs_session_fence_local(kv,7,uuid,2)==EFS_OK,"fence creates absent rejection floor");
    CHECK(efs_session_establish(kv,7,uuid,1)==EFS_ERR_STALE,"late old ESTABLISH cannot cross floor");
    CHECK(efs_session_accept(kv,7,uuid,1)==EFS_ERR_FENCED,"late mutation stays refused");
    CHECK(efs_session_ack_fence(kv,uuid,7)==EFS_OK,"captured participant ACK");
    CHECK(efs_session_finish_fence(kv,uuid)==EFS_OK,"barrier finishes after participant fence");
    CHECK(efs_session_establish(kv,7,uuid,1)==EFS_ERR_STALE,"completed barrier cannot resurrect old floor");
    efs_kv_mem_free(kv);
}

static void test_i19_lease(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    uint8_t u[EFS_OPID_UUID_LEN];
    efs_ino_t ino = 0;
    struct efs_meta_row row;
    struct efs_meta_dentry d;

    uuid_of(u, 2);
    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_session_create(kv, u, 1) == EFS_OK, "sess");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "f", &ino)
              == EFS_OK && ino,
          "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "row");
    CHECK(efs_session_establish(kv, efs_kv_inode_shard(ino), u, 1) == EFS_OK, "est");
    CHECK(efs_lease_open(kv, ino, row.generation, u, 1) == EFS_OK, "open");
    CHECK(efs_lease_open(kv, ino, row.generation + 1, u, 1) == EFS_ERR_STALE,
          "bad gen");
    CHECK(efs_lease_any(kv, ino, row.generation) == 1, "held");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "f", T0) == EFS_OK, "unlink");
    CHECK(efs_meta_apply_lookup(kv, EFS_ROOT_INO, "f", &d) == EFS_ERR_NOT_FOUND,
          "dentry gone");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK && row.nlink == 0,
          "orphan");
    CHECK(efs_meta_apply_reclaim(kv, ino) == EFS_ERR_BUSY, "lease holds");
    CHECK(efs_session_create(kv, u, 1) == EFS_OK, "sess still");
    CHECK(efs_session_begin_fence(kv, u) == EFS_OK, "begin");
    CHECK(efs_session_barrier_done(kv, u, 1) == EFS_ERR_BUSY, "before ACTIVE");
    CHECK(efs_session_finish_fence(kv, u) == EFS_OK, "empty touched finish");
    CHECK(efs_session_barrier_done(kv, u, 1) == EFS_OK, "barrier");
    CHECK(efs_lease_drop_session(kv, efs_kv_inode_shard(ino), u, 1) == EFS_OK,
          "drop");
    CHECK(efs_lease_any(kv, ino, row.generation) == 0, "empty");
    CHECK(efs_meta_apply_reclaim(kv, ino) == EFS_OK, "reclaim");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_ERR_NOT_FOUND, "gone");
    { /* K229: the last close leaves the proof of deletion */
        uint8_t k[EFS_KV_KEY_MAX]; uint32_t kl = 0; uint64_t ver = 0;
        CHECK(efs_kv_key_inode(efs_kv_inode_shard(ino), ino, k, &kl) == EFS_OK &&
              efs_txn_ver_get(kv, k, kl, &ver) == EFS_OK && ver > 0, "reclaim leaves version");
    }
    efs_kv_mem_free(kv);
}

static void test_unlink_no_lease(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row row;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "g", &ino)
              == EFS_OK,
          "create");
    CHECK(efs_meta_apply_unlink(kv, EFS_ROOT_INO, "g", T0) == EFS_OK, "unlink");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_ERR_NOT_FOUND,
          "deleted");
    efs_kv_mem_free(kv);
}

/* FENCE_LOC drops that shard's op-id window for the epoch it fences
 * (fence_epoch - 1). A window on a shard that was not fenced stays. */
static void test_fence_drops_opid(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    uint8_t u[EFS_OPID_UUID_LEN];
    uint8_t key[EFS_KV_KEY_MAX], other[EFS_KV_KEY_MAX], val[8];
    uint32_t klen = 0, olen = 0, vlen;
    uint8_t one = 1;

    uuid_of(u, 9);
    CHECK(kv != NULL, "kv");
    CHECK(efs_kv_key_opid(7, u, 1, key, &klen) == EFS_OK, "key");
    CHECK(efs_kv_key_opid(8, u, 1, other, &olen) == EFS_OK, "other");
    CHECK(efs_kv_put(kv, key, klen, &one, 1) == EFS_OK, "put");
    CHECK(efs_kv_put(kv, other, olen, &one, 1) == EFS_OK, "put other");
    CHECK(efs_session_fence_local(kv, 7, u, 2) == EFS_OK, "fence 7");
    vlen = sizeof(val);
    CHECK(efs_kv_get(kv, key, klen, val, &vlen) == EFS_ERR_NOT_FOUND, "dropped");
    vlen = sizeof(val);
    CHECK(efs_kv_get(kv, other, olen, val, &vlen) == EFS_OK, "other shard kept");
    CHECK(efs_session_fence_local(kv, 7, u, 2) == EFS_OK, "fence idemp");
    efs_kv_mem_free(kv);
}

static int count_lease_key(void *ctx,const uint8_t *key,uint32_t klen,
                            const uint8_t *val,uint32_t vlen)
{
    (void)key;(void)klen;(void)val;(void)vlen;(*(unsigned*)ctx)++;return 0;
}
static void test_pending_create_ownership(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[EFS_OPID_UUID_LEN];uuid_of(uuid,9);
    efs_ino_t ino=0;struct efs_meta_row row;
    uint8_t key[EFS_KV_KEY_MAX],value[EFS_LEASE_PENDING_VALUE_LEN],pref[EFS_KV_KEY_MAX];
    uint32_t klen=0,plen=0;uint64_t token=UINT64_C(0xfedcba9876543210);
    CHECK(kv!=NULL,"pending KV");if(!kv)return;
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"pending init");
    CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0600,"pending",&ino)==EFS_OK,"pending file");
    CHECK(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK,"pending inode");
    CHECK(efs_session_establish(kv,efs_kv_inode_shard(ino),uuid,1)==EFS_OK,"pending session established");
    CHECK(efs_kv_key_lease(efs_kv_inode_shard(ino),ino,row.generation,uuid,1,key,&klen)==EFS_OK,"pending key");
    CHECK(efs_lease_pending_value(token,value)==EFS_OK,"encode full-width token");
    CHECK(efs_lease_pending_value(0,value)==EFS_ERR_INVAL && efs_lease_pending_value(token,NULL)==EFS_ERR_INVAL,"invalid pending token rejected");
    CHECK(efs_kv_put(kv,key,klen,value,sizeof(value))==EFS_OK,"seed staged pending value");
    CHECK(efs_meta_apply_unlink(kv,EFS_ROOT_INO,"pending",T0)==EFS_OK,"unlink pending CREATE");
    CHECK(efs_lease_close(kv,ino,row.generation,uuid,1)==EFS_OK && efs_lease_any(kv,ino,row.generation)==1,"normal last close cannot drop unadopted CREATE");
    CHECK(efs_meta_apply_reclaim(kv,ino)==EFS_ERR_BUSY,"pending CREATE protects open-unlinked inode");
    CHECK(efs_lease_open(kv,ino,row.generation,uuid,1)==EFS_OK,"another local OPEN joins same record");
    CHECK(efs_kv_key_lease_prefix(efs_kv_inode_shard(ino),ino,row.generation,pref,&plen)==EFS_OK,"lease prefix");
    unsigned count=0;CHECK(efs_kv_scan_prefix(kv,pref,plen,count_lease_key,&count)==EFS_OK && count==1,"I19 one lease key despite pending and normal ownership");
    CHECK(efs_lease_close(kv,ino,row.generation,uuid,1)==EFS_OK && efs_lease_any(kv,ino,row.generation)==1,"normal edge preserves pending token");
    CHECK(efs_lease_pending_close(kv,ino,row.generation,uuid,1,token-1,1)==EFS_ERR_STALE,"wrong adoption token refused");
    CHECK(efs_lease_open(kv,ino,row.generation,uuid,1)==EFS_OK,"normal OPEN before abandoned-create cleanup");
    CHECK(efs_lease_pending_close(kv,ino,row.generation,uuid,1,token,0)==EFS_OK && efs_lease_any(kv,ino,row.generation)==1,"abandoned pending cleanup preserves another normal open");
    CHECK(efs_lease_pending_close(kv,ino,row.generation,uuid,1,token,1)==EFS_ERR_STALE && efs_lease_any(kv,ino,row.generation)==1,"delayed pending final close cannot delete a normal-only lease");
    CHECK(efs_lease_close(kv,ino,row.generation,uuid,1)==EFS_OK && efs_lease_any(kv,ino,row.generation)==0,"normal final close removes remaining ownership");
    CHECK(efs_lease_pending_value(token+1,value)==EFS_OK && efs_kv_put(kv,key,klen,value,sizeof(value))==EFS_OK,"new pending claim");
    CHECK(efs_lease_pending_close(kv,ino,row.generation,uuid,1,token,1)==EFS_ERR_STALE && efs_lease_any(kv,ino,row.generation)==1,"old cleanup cannot delete new pending claim");
    CHECK(efs_lease_pending_close(kv,ino,row.generation,uuid,1,token+1,1)==EFS_OK && efs_lease_any(kv,ino,row.generation)==0,"matching final-close token releases pending ownership");
    CHECK(efs_lease_pending_close(kv,ino,row.generation,uuid,1,token+1,1)==EFS_OK,"completed cleanup is idempotent");
    value[0]=2;value[1]=0;
    CHECK(efs_kv_put(kv,key,klen,value,sizeof(value))==EFS_OK,"malformed ownership fixture");
    CHECK(efs_lease_open(kv,ino,row.generation,uuid,1)==EFS_ERR_PROTO && efs_lease_close(kv,ino,row.generation,uuid,1)==EFS_ERR_PROTO,"malformed ownership is not overwritten or discarded");
    CHECK(efs_lease_pending_value(token,value)==EFS_OK && efs_kv_put(kv,key,klen,value,sizeof(value))==EFS_OK,"restore valid ownership");
    CHECK(efs_lease_open(kv,ino,row.generation,uuid,1)==EFS_OK,"normal plus pending before durable revoke");
    CHECK(efs_lease_drop_session(kv,efs_kv_inode_shard(ino),uuid,1)==EFS_OK && efs_lease_any(kv,ino,row.generation)==0,"session cleanup removes the one combined lease");
    CHECK(efs_meta_apply_reclaim(kv,ino)==EFS_OK,"reclaim after session ownership removed");
    efs_kv_mem_free(kv);
}


/* Exit without closing the engine after each acknowledged ownership edge.
 * Recovery must preserve the token and the independent normal-owner bit. */
static void test_negative_create_cold(void)
{
    char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-negative-create-XXXXXX");
    struct efs_kv_lsm_cfg cfg={0};uint8_t uuid[EFS_OPID_UUID_LEN];uuid_of(uuid,23);
    CHECK(efs_test_mkdtemp(dir)!=NULL,"negative cold directory");
    struct efs_opid_req q={0};memcpy(q.id.client_uuid,uuid,sizeof(uuid));q.id.session_epoch=1;q.id.seq=1;
    for(unsigned phase=0;phase<2;phase++) {
        pid_t pid=fork();CHECK(pid>=0,"negative cold fork");if(pid<0)break;
        if(!pid) {
            struct efs_kv *kv=efs_kv_lsm_open(dir,&cfg);int rc=kv?EFS_OK:EFS_ERR_IO;efs_ino_t ino=0;
            if(!phase) {
                if(!rc)rc=efs_meta_apply_init(kv,T0);
                if(!rc)rc=efs_session_create(kv,uuid,1);
                if(!rc)rc=efs_session_register(kv,uuid,1,1);
                if(!rc)rc=efs_session_establish(kv,1,uuid,1);
                if(!rc)rc=efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"conflict",&ino);
                if(!rc) {
                    rc=efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,"conflict",0,-1,&q,uuid,1,&ino);
                    if(rc==EFS_ERR_EXIST)rc=EFS_OK;
                }
            } else if(!rc)rc=efs_meta_apply_unlink(kv,1,"conflict",T0+1);
            _exit(rc==EFS_OK?0:1);
        }
        int status=0;CHECK(waitpid(pid,&status,0)==pid && WIFEXITED(status) && !WEXITSTATUS(status),"negative CREATE/delete acknowledged before crash");
        struct efs_kv *kv=efs_kv_lsm_open(dir,&cfg);CHECK(kv!=NULL,"negative verdict cold reopen");if(!kv)break;
        efs_ino_t ino=0;struct efs_meta_dentry dent;
        CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,"conflict",0,-1,&q,uuid,1,&ino)==EFS_ERR_EXIST && !ino,"cold negative retry cannot create pending lease");
        CHECK(efs_meta_apply_lookup(kv,1,"conflict",&dent)==(phase?EFS_ERR_NOT_FOUND:EFS_OK),"cold negative retry preserves namespace");
        efs_kv_lsm_close(kv);
    }
    DIR *d=opendir(dir);if(d) {
        struct dirent *e;while((e=readdir(d))!=NULL) {
            if(!strcmp(e->d_name,".") || !strcmp(e->d_name,".."))continue;
            char path[1024];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);CHECK(!unlink(path),"remove negative cold file");
        }
        closedir(d);CHECK(!rmdir(dir),"remove negative cold directory");
    }
}

static void test_pending_cold_edges(void)
{
  for (unsigned guarded=0;guarded<2;guarded++) {
    char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-pending-lease-XXXXXX");
    struct efs_kv_lsm_cfg cfg = {0};
    uint8_t uuid[EFS_OPID_UUID_LEN], key[EFS_KV_KEY_MAX];
    uint32_t klen = 0;
    efs_ino_t ino = 0;
    const uint64_t token = 1;
    uuid_of(uuid, 10);
    if (!efs_test_mkdtemp(dir)) { CHECK(0, "pending cold directory"); return; }
    for (unsigned phase = 0; phase < 4+2*guarded; phase++) {
        pid_t pid = fork();
        CHECK(pid >= 0, "pending cold fork");
        if (pid < 0) break;
        if (pid == 0) {
            struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
            int rc = kv ? EFS_OK : EFS_ERR_IO;
            struct efs_opid_req edge = {0};
            memcpy(edge.id.client_uuid,uuid,sizeof(uuid));
            edge.id.session_epoch=1;edge.id.seq=phase+1;edge.ack=phase;
            if (rc == EFS_OK && phase == 0) {
                rc = efs_meta_apply_init(kv, T0);
                if (rc==EFS_OK) rc=efs_session_create(kv,uuid,1);
                if (rc==EFS_OK) rc=efs_session_register(kv,uuid,1,1);
                if (rc==EFS_OK) rc=efs_session_establish(kv,1,uuid,1);
                struct efs_opid_req q = {0};
                memcpy(q.id.client_uuid, uuid, sizeof(uuid));
                q.id.session_epoch = 1; q.id.seq = token;
                if (rc == EFS_OK)
                    rc = efs_meta_apply_create_file_log_pending(kv, &g_at,
                           EFS_ROOT_INO, S_IFREG|0600, "cold-pending", 0, -1,
                           &q, uuid, 1, &ino);
            } else if (rc == EFS_OK && phase == 1) {
                rc = guarded ? efs_lease_guarded_edge(kv,ino,1,&edge,EFS_LEASE_EDGE_OPEN,0)
                             : efs_lease_open(kv,ino,1,uuid,1);
            } else if (rc == EFS_OK && phase == 2) {
                rc = guarded ? efs_lease_guarded_edge(kv,ino,1,&edge,EFS_LEASE_EDGE_CLOSE,0)
                             : efs_lease_close(kv,ino,1,uuid,1);
            } else if (rc == EFS_OK && phase==3) {
                rc = guarded ? efs_lease_guarded_edge(kv,ino,1,&edge,
                               EFS_LEASE_EDGE_CLOSE|EFS_LEASE_EDGE_CLEAR_PENDING,token)
                             : efs_lease_pending_close(kv,ino,1,uuid,1,token,1);
            } else if (rc == EFS_OK && phase==5) {
                rc=efs_session_fence_local(kv,1,uuid,2);
            } else if (rc == EFS_OK) {
                rc=efs_lease_guarded_edge(kv,ino+(UINT64_C(1)<<EFS_KV_SHARD_BITS),1,
                                           &edge,EFS_LEASE_EDGE_OPEN,0);
                if (rc==EFS_ERR_NOT_FOUND) rc=EFS_OK;
            }
            _exit(rc == EFS_OK ? 0 : 1);
        }
        int status = 0;
        CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) &&
              WEXITSTATUS(status) == 0, "acknowledged pending cold edge");
        struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
        CHECK(kv != NULL, "recover pending cold edge");
        if (!kv) break;
        if (phase == 0) {
            struct efs_meta_dentry dent;
            int rc = efs_meta_apply_lookup(kv, EFS_ROOT_INO, "cold-pending", &dent);
            CHECK(rc == EFS_OK, "cold CREATE namespace persisted with ownership");
            if (rc != EFS_OK) { efs_kv_lsm_close(kv); break; }
            ino = dent.ino;
            CHECK(efs_kv_key_lease(efs_kv_inode_shard(ino), ino, 1, uuid, 1,
                                 key, &klen) == EFS_OK, "pending cold key");
        }
        uint8_t value[18], expected[18]={0};
        uint32_t len = sizeof(value);
        int rc = efs_kv_get(kv, key, klen, value, &len);
        if ((!guarded && phase==3) || phase>=4) {
            CHECK(rc==EFS_ERR_NOT_FOUND,"cold acknowledged cleanup remains absent");
        } else {
            uint32_t expected_len=EFS_LEASE_PENDING_VALUE_LEN;
            CHECK(efs_lease_pending_value(token,expected)==EFS_OK,"cold expected token");
            if (guarded && phase) {
                memset(expected,0,sizeof(expected));expected[0]=3;
                expected[1]=phase==1?3:(phase==2?2:0);
                expected[9]=(uint8_t)(phase+1);expected[17]=phase<3?1:0;
                expected_len=sizeof(expected);
            } else if (phase==1) expected[1]|=1;
            CHECK(rc==EFS_OK && len==expected_len && !memcmp(value,expected,expected_len),
                  "cold token, guarded sequence and ownership bits exact");
            if (guarded && phase==3)
                CHECK(efs_lease_any(kv,ino,1)==0,"cold closed record holds no ownership");
        }
        if (guarded && phase==5) {
            uint8_t wkey[EFS_KV_KEY_MAX];uint32_t wl=0;
            CHECK(efs_kv_key_opid(1,uuid,1,wkey,&wl)==EFS_OK,"cold fenced window key");
            wkey[2]=EFS_KV_KIND_LEASE_EDGE;len=sizeof(value);
            CHECK(efs_kv_get(kv,wkey,wl,value,&len)==EFS_ERR_NOT_FOUND,"cold local fence removed guarded window");
        }
        if (guarded && phase>=4) {
            struct efs_opid_req old={0};memcpy(old.id.client_uuid,uuid,sizeof(uuid));
            old.id.session_epoch=1;old.id.seq=2;old.ack=1;
            CHECK(efs_lease_guarded_edge(kv,ino,1,&old,EFS_LEASE_EDGE_OPEN,0)==(phase>=5?EFS_ERR_FENCED:EFS_ERR_STALE),
                  "cold retired floor rejects delayed OPEN after tombstone deletion");
        }
        efs_kv_lsm_close(kv);
    }
    DIR *d = opendir(dir);
    if (d) {
        struct dirent *entry;
        while ((entry = readdir(d)) != NULL) {
            if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")) continue;
            char path[1024];
            snprintf(path, sizeof(path), "%s/%s", dir, entry->d_name);
            CHECK(unlink(path) == 0, "remove owned pending fixture file");
        }
        closedir(d);
        CHECK(rmdir(dir) == 0, "remove owned pending fixture directory");
    }
  }
}

static void guarded_session_init(struct efs_kv *kv, uint8_t uuid[EFS_OPID_UUID_LEN])
{
    uuid_of(uuid, 20);
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"guarded metadata init");
    CHECK(efs_session_create(kv,uuid,1)==EFS_OK,"guarded session create");
    CHECK(efs_session_register(kv,uuid,1,1)==EFS_OK,"guarded shard register");
    CHECK(efs_session_establish(kv,1,uuid,1)==EFS_OK,"guarded shard establish");
}
static const uint8_t lockv[EFS_LOCK_VAL]={1};
static struct efs_opid_req guarded_request(const uint8_t *uuid,uint64_t seq,uint64_t ack)
{
    struct efs_opid_req q={0};
    memcpy(q.id.client_uuid,uuid,EFS_OPID_UUID_LEN);q.id.session_epoch=1;q.id.seq=seq;q.ack=ack;
    return q;
}
static unsigned guarded_rows(struct efs_kv *kv)
{
    uint8_t key[EFS_KV_KEY_MAX];uint32_t len=0;unsigned count=0;
    CHECK(efs_kv_key_lease_shard_prefix(1,key,&len)==EFS_OK,"guarded lease prefix");
    CHECK(efs_kv_scan_prefix(kv,key,len,count_lease_key,&count)==EFS_OK,"guarded row scan");
    return count;
}
static int (*guarded_batch_original)(void *,const struct efs_kv_item *,uint32_t);
static int guarded_batch_fail;
static int guarded_batch_fault(void *ctx,const struct efs_kv_item *items,uint32_t count)
{
    return guarded_batch_fail?EFS_ERR_IO:guarded_batch_original(ctx,items,count);
}
static void test_guarded_lease_edges(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[EFS_OPID_UUID_LEN];efs_ino_t ino=0;
    CHECK(kv!=NULL,"guarded KV");if(!kv)return;
    guarded_session_init(kv,uuid);
    CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0600,"edges",&ino)==EFS_OK,"guarded file");
    struct efs_opid_req q=guarded_request(uuid,2,0);
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"CLOSE before delayed OPEN");
    CHECK(efs_lease_any(kv,ino,1)==0,"closed replay row is not an active lease");
    int verdict=123;
    CHECK(efs_lease_guarded_probe(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==1 && verdict==EFS_OK,"read-only lost-reply probe finds durable CLOSE");
    q.id.seq=1;
    CHECK(efs_lease_guarded_probe(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0,&verdict)==0,"read-only missing probe does not acquire ownership");
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_STALE,"late OPEN cannot resurrect CLOSE");
    CHECK(efs_lease_guarded_probe(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0,&verdict)==1 && verdict==EFS_ERR_STALE,"read-only probe preserves recorded stale verdict");
    q.id.seq=3;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"later OPEN accepted");
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_PROTO,"same identity different payload refused");
    CHECK(efs_lease_guarded_probe(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==EFS_ERR_PROTO,"read-only probe rejects changed payload");
    q.id.seq=2;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK && efs_lease_any(kv,ino,1)==1,"replayed CLOSE cannot delete later OPEN");
    CHECK(efs_lease_close(kv,ino,1,uuid,1)==EFS_ERR_STALE && efs_lease_any(kv,ino,1)==1,"legacy edges refuse guarded ownership mutation");
    uint8_t malformed_key[EFS_KV_KEY_MAX],saved_value[1024],bad_value[1024];
    uint32_t malformed_len=0,saved_len=sizeof(saved_value);
    CHECK(efs_kv_key_opid(1,uuid,1,malformed_key,&malformed_len)==EFS_OK,"guarded window corruption key");
    malformed_key[2]=EFS_KV_KIND_LEASE_EDGE;
    CHECK(efs_kv_get(kv,malformed_key,malformed_len,saved_value,&saved_len)==EFS_OK,"save guarded window");
    memcpy(bad_value,saved_value,saved_len);bad_value[12]=EFS_OPID_REPLY_CACHE+1;
    CHECK(efs_kv_put(kv,malformed_key,malformed_len,bad_value,saved_len)==EFS_OK,"seed malformed guarded window");
    CHECK(efs_lease_guarded_probe(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==EFS_ERR_PROTO && efs_lease_any(kv,ino,1)==1,"malformed window cannot authorize a reply or drop ownership");
    CHECK(efs_kv_put(kv,malformed_key,malformed_len,saved_value,saved_len)==EFS_OK,"restore guarded window");
    q.id.seq=4;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"guarded final CLOSE");
    q.id.seq=5;q.ack=4;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK && guarded_rows(kv)==1,"ack retirement preserves later OPEN on same key");
    struct efs_kv_ops ops=*kv->ops;const struct efs_kv_ops *original=kv->ops;
    guarded_batch_original=ops.batch;ops.batch=guarded_batch_fault;kv->ops=&ops;
    q.id.seq=6;q.ack=5;guarded_batch_fail=1;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_IO && efs_lease_any(kv,ino,1)==1,"failed effect/verdict batch preserves ownership");
    guarded_batch_fail=0;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK && efs_lease_any(kv,ino,1)==0,"retry commits final close");
    CHECK(efs_meta_apply_unlink(kv,EFS_ROOT_INO,"edges",T0)==EFS_OK,"unlink guarded closed file");
    int reclaimed=efs_meta_apply_reclaim(kv,ino);
    CHECK(reclaimed==EFS_OK || reclaimed==EFS_ERR_NOT_FOUND,"closed tombstone does not block reclaim");
    struct efs_meta_row dead;
    CHECK(efs_meta_apply_get_inode(kv,ino,&dead)==EFS_ERR_NOT_FOUND,"guarded closed inode actually removed");
    q.id.seq=7;q.ack=6;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_NOT_FOUND,"future OPEN cannot resurrect reclaimed inode");
    q=guarded_request(uuid,1,0);
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_STALE,"ack floor rejects old OPEN after row retirement");
    q=guarded_request(uuid,8,7);
    CHECK(efs_lease_guarded_edge(kv,EFS_ROOT_INO,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_INVAL,"guarded OPEN rejects directories");
    CHECK(efs_lease_guarded_probe(kv,EFS_ROOT_INO,1,&q,EFS_LEASE_EDGE_OPEN,0,&verdict)==1 && verdict==EFS_ERR_INVAL,"directory refusal has a durable replay verdict");
    kv->ops=original;efs_kv_mem_free(kv);
}
static int (*guarded_del_original)(void *,const uint8_t *,uint32_t);
static int guarded_del_fail;
static int guarded_del_fault(void *ctx,const uint8_t *key,uint32_t len)
{
    return guarded_del_fail?EFS_ERR_IO:guarded_del_original(ctx,key,len);
}
static void test_guarded_pending_and_fence(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[EFS_OPID_UUID_LEN];efs_ino_t ino=0;
    CHECK(kv!=NULL,"guarded pending KV");if(!kv)return;
    guarded_session_init(kv,uuid);
    struct efs_opid_req create=guarded_request(uuid,1,0);
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,EFS_ROOT_INO,S_IFREG|0600,"guarded-pending",0,-1,&create,uuid,1,&ino)==EFS_OK,"atomic pending before adoption");
    struct efs_opid_req q=guarded_request(uuid,3,1);
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"normal OPEN before delayed pending close");
    q.id.seq=2;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE|EFS_LEASE_EDGE_CLEAR_PENDING,1)==EFS_ERR_STALE && efs_lease_any(kv,ino,1)==1,"late combined final-close cannot drop later ownership");
    q.id.seq=4;q.ack=3;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLEAR_PENDING,1)==EFS_OK && efs_lease_any(kv,ino,1)==1,"abandoned CREATE cleanup preserves normal OPEN");
    q.id.seq=5;q.ack=4;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK && efs_lease_any(kv,ino,1)==0,"normal last close after pending cleanup");
    CHECK(efs_lease_guarded_retire(kv,1,uuid,1)==EFS_ERR_BUSY,"cannot retire floor before durable global fence");
    q.id.seq=6;q.ack=5;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"active owner before revocation");
    uint8_t window[EFS_KV_KEY_MAX],value[1024];uint32_t wl=0,vl=sizeof(value);
    CHECK(efs_kv_key_opid(1,uuid,1,window,&wl)==EFS_OK,"guarded retirement window key");
    window[2]=EFS_KV_KIND_LEASE_EDGE;
    CHECK(efs_kv_get(kv,window,wl,value,&vl)==EFS_OK,"guarded replay window before fence");
    CHECK(efs_session_begin_fence(kv,uuid)==EFS_OK,"begin guarded fence");
    CHECK(efs_session_fence_local(kv,1,uuid,2)==EFS_OK,"durable local reject floor");
    vl=sizeof(value);
    CHECK(efs_kv_get(kv,window,wl,value,&vl)==EFS_ERR_NOT_FOUND,"local fence retires redundant guarded verdicts");
    CHECK(efs_lease_any(kv,ino,1)==1,"local fence retains active ownership until global barrier");
    CHECK(efs_lease_guarded_retire(kv,1,uuid,1)==EFS_ERR_BUSY,"local floor alone cannot retire replay identity");
    q.id.seq=6;q.ack=5;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_FENCED,"local fence rejects old edges before global barrier finishes");
    CHECK(efs_session_ack_fence(kv,uuid,1)==EFS_OK && efs_session_finish_fence(kv,uuid)==EFS_OK,"complete durable barrier");
    CHECK(efs_lease_guarded_retire(kv,1,uuid,1)==EFS_ERR_BUSY && guarded_rows(kv)==1,"retirement cannot expand into old ownership deletion");
    struct efs_session_cleanup_key cleanup[EFS_SESSION_CLEANUP_MAX];uint32_t nc=0;
    CHECK(efs_session_cleanup_select(kv,1,uuid,1,cleanup,&nc)==EFS_OK && nc==1 &&
          efs_session_cleanup_apply(kv,1,uuid,1,cleanup,nc)==EFS_OK,"bounded ownership phase precedes retirement");
    struct efs_txid retire_tx={{117}};struct efs_txn_parts retire_parts={.n=1,.shard={1}};
    uint8_t replacement=1;
    CHECK(efs_txn_prepare_excl_value(kv,&retire_tx,&retire_parts,window,wl,NULL,
          EFS_TXN_ABSENT,EFS_TXN_PUT,&replacement,1)==EFS_OK,"prepared receipt ownership");
    CHECK(efs_lease_guarded_retire(kv,1,uuid,1)==EFS_ERR_BUSY,"retirement respects prepared receipt ownership");
    CHECK(efs_txn_resolve(kv,&retire_tx,1,EFS_TXN_ABORT)==EFS_OK,"release receipt ownership");
    uint8_t retained[13]={1};
    CHECK(efs_kv_put(kv,window,wl,retained,sizeof(retained))==EFS_OK,"seed retained reply window");
    const struct efs_kv_ops *original_ops=kv->ops;struct efs_kv_ops fault_ops=*original_ops;
    guarded_del_original=fault_ops.del;fault_ops.del=guarded_del_fault;kv->ops=&fault_ops;
    guarded_del_fail=1;
    CHECK(efs_lease_guarded_retire(kv,1,uuid,1)==EFS_ERR_IO,"retirement propagates storage failure");
    vl=sizeof(value);
    CHECK(efs_kv_get(kv,window,wl,value,&vl)==EFS_OK && vl==sizeof(retained),"failed retirement keeps replay window");
    guarded_del_fail=0;kv->ops=original_ops;
    CHECK(efs_lease_guarded_retire(kv,1,uuid,1)==EFS_OK && guarded_rows(kv)==0,"empty phase retires only replay floor");
    CHECK(efs_lease_guarded_retire(kv,1,uuid,1)==EFS_OK,"retirement is idempotent");
    q.id.seq=6;q.ack=5;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_FENCED,"retired old session cannot reopen after floor deletion");
    CHECK(efs_session_register(kv,uuid,2,1)==EFS_OK && efs_session_establish(kv,1,uuid,2)==EFS_OK,"new epoch establish");
    q=guarded_request(uuid,1,0);q.id.session_epoch=2;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"new epoch has independent sequence identity");
    efs_kv_mem_free(kv);
    kv=efs_kv_mem_create();CHECK(kv!=NULL,"combined adoption KV");if(!kv)return;
    guarded_session_init(kv,uuid);
    create=guarded_request(uuid,1,0);ino=0;
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,EFS_ROOT_INO,S_IFREG|0600,"combined-adoption",0,-1,&create,uuid,1,&ino)==EFS_OK,"combined adoption starts pending");
    q=guarded_request(uuid,2,1);
    unsigned combined=EFS_LEASE_EDGE_OPEN|EFS_LEASE_EDGE_CLEAR_PENDING;
    const struct efs_kv_ops *combined_original=kv->ops;
    struct efs_kv_ops combined_ops=*combined_original;
    guarded_batch_original=combined_ops.batch;combined_ops.batch=guarded_batch_fault;kv->ops=&combined_ops;
    guarded_batch_fail=1;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,combined,1)==EFS_ERR_IO && efs_lease_any(kv,ino,1)==1,"failed combined batch retains pending ownership");
    int combined_verdict=999;
    CHECK(efs_lease_guarded_probe(kv,ino,1,&q,combined,1,&combined_verdict)==0,"failed combined batch publishes no success receipt");
    guarded_batch_fail=0;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,combined,1)==EFS_OK && efs_lease_any(kv,ino,1)==1,"atomic combined edge adopts normal ownership");
    CHECK(efs_lease_guarded_probe(kv,ino,1,&q,combined,1,&combined_verdict)==1 && combined_verdict==EFS_OK,"lost combined reply has exact durable verdict");
    struct efs_delegation made;
    CHECK(efs_delegation_get(kv,ino,1,&made)==EFS_OK && made.phase==EFS_DELEG_EXCLUSIVE && made.grant==1 && made.revision==1 &&
          made.mirror_pending && made.owner.session_epoch==1 && !memcmp(made.owner.client_uuid,uuid,16),
          "D83: the create's open step gives the creator the rights, mirror pending");
    CHECK(efs_delegation_publish(kv,ino,1,&q.id,1)==EFS_ERR_BUSY,"D83: nothing is published under the grant before the mirror");
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,combined,1)==EFS_OK,"identical combined retry survives cleared pending token");
    CHECK(efs_delegation_get(kv,ino,1,&made)==EFS_OK && made.revision==1 && made.phase==EFS_DELEG_EXCLUSIVE,"D83: a replayed open step changes nothing");
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,combined,2)==EFS_ERR_PROTO,"changed combined pending token cannot replay success");
    q.id.seq=3;q.ack=2;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK && efs_lease_any(kv,ino,1)==0,"combined adoption leaves no pending hold after final CLOSE");
    kv->ops=combined_original;
    efs_kv_mem_free(kv);
    {
        /* D83: another mount holds a lease before the creator's open step: no rights, shared mode. */
        struct efs_kv *two=efs_kv_mem_create();CHECK(two!=NULL,"D83 shared KV");if(!two)return;
        uint8_t other[16];uuid_of(other,21);efs_ino_t shared=0;
        guarded_session_init(two,uuid);
        CHECK(efs_session_create(two,other,1)==EFS_OK && efs_session_register(two,other,1,1)==EFS_OK &&
              efs_session_establish(two,1,other,1)==EFS_OK,"D83 second mount");
        struct efs_opid_req c2=guarded_request(uuid,1,0);
        CHECK(efs_meta_apply_create_file_log_pending(two,&g_at,EFS_ROOT_INO,S_IFREG|0600,"combined-shared",0,-1,&c2,uuid,1,&shared)==EFS_OK,"D83 shared fixture");
        struct efs_opid_req o2=guarded_request(other,1,0);
        CHECK(efs_lease_guarded_edge(two,shared,1,&o2,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"D83: another mount opens first");
        struct efs_opid_req e2=guarded_request(uuid,2,1);
        CHECK(efs_lease_guarded_edge(two,shared,1,&e2,combined,1)==EFS_OK,"D83: the creator's open step still succeeds");
        CHECK(efs_delegation_get(two,shared,1,&made)==EFS_OK && !made.revision && made.phase==EFS_DELEG_SHARED,"D83: no rights when another mount holds the file");
        efs_kv_mem_free(two);
    }
    kv=efs_kv_mem_create();CHECK(kv!=NULL,"negative combined adoption KV");if(!kv)return;
    guarded_session_init(kv,uuid);ino=0;create=guarded_request(uuid,1,0);
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,EFS_ROOT_INO,S_IFREG|0600,"negative-combined",0,-1,&create,uuid,1,&ino)==EFS_OK,"negative adoption pending fixture");
    q=guarded_request(uuid,2,1);
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,2,&q,combined,1)==EFS_ERR_STALE,"wrong FileID records negative combined verdict");
    CHECK(efs_lease_guarded_probe_deferred(kv,ino,2,&q,combined,1,&combined_verdict)==1 && combined_verdict==EFS_ERR_STALE,"negative combined edge has durable exact proof");
    CHECK(!efs_lease_any(kv,ino,2) && efs_lease_any(kv,ino,1)==1,"negative combined edge acquires nothing and preserves original pending ownership");
    struct efs_opid_req clear=guarded_request(uuid,3,1);
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&clear,EFS_LEASE_EDGE_CLEAR_PENDING,1)==EFS_OK && !efs_lease_any(kv,ino,1),"original CREATE token can clear without fictional CLOSE");
    CHECK(efs_lease_guarded_probe_deferred(kv,ino,2,&q,combined,1,&combined_verdict)==1 && combined_verdict==EFS_ERR_STALE,"later cleanup preserves original negative verdict");
    efs_kv_mem_free(kv);
}
static void test_deferred_adoption_no_cleanup(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16];efs_ino_t ino=0;
    guarded_session_init(kv,uuid);
    struct efs_opid_req create=guarded_request(uuid,1,0);
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,
        "deferred-adoption",0,-1,&create,uuid,1,&ino)==EFS_OK,"adoption pending file");
    struct efs_opid_req q=guarded_request(uuid,2,1);
    unsigned flags=EFS_LEASE_EDGE_OPEN|EFS_LEASE_EDGE_CLEAR_PENDING;
    const struct efs_kv_ops *saved=kv->ops;struct efs_kv_ops fault_ops=*saved;
    guarded_batch_original=fault_ops.batch;fault_ops.batch=guarded_batch_fault;
    kv->ops=&fault_ops;guarded_batch_fail=1;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,flags,1)==EFS_ERR_IO &&
          efs_lease_any(kv,ino,1)==1,"failed adoption retains pending ownership");
    int failed_verdict=999;
    CHECK(efs_lease_guarded_probe_deferred(kv,ino,1,&q,flags,1,&failed_verdict)==0,
          "failed adoption records no false receipt");
    guarded_batch_fail=0;kv->ops=saved;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,flags,1)==EFS_OK,
          "adoption transfers pending to normal ownership");
    uint8_t key[EFS_KV_KEY_MAX],value[EFS_CLOSE_STEP_VALUE];uint32_t len,n=sizeof(value);
    CHECK(efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(ino)),ino,key,&len)==EFS_OK,"adoption marker key");
    key[2]=EFS_KV_KIND_CLOSE_STEP;
    CHECK(efs_kv_get(kv,key,len,value,&n)==EFS_ERR_NOT_FOUND && efs_lease_any(kv,ino,1)==1,
          "owned adoption owes no last-close cleanup");
    int verdict=999;
    CHECK(efs_lease_guarded_probe_deferred(kv,ino,1,&q,flags,1,&verdict)==1 && verdict==EFS_OK,
          "adoption still has exact lost-reply proof");
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,flags,1)==EFS_OK,
          "adoption replay does not create a close marker");
    q.id.seq=3;q.ack=2;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,
          "empty close completes without an empty cleanup round");
    n=sizeof(value);
    CHECK(efs_kv_get(kv,key,len,value,&n)==EFS_ERR_NOT_FOUND && !efs_lease_any(kv,ino,1),
          "empty close retains no cleanup obligation");
    CHECK(efs_lease_guarded_probe_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==1 && verdict==EFS_OK,
          "empty close retains exact replay proof");
    q.id.seq=4;q.ack=3;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,
          "active owner before crash revocation");
    uint32_t shard=efs_kv_inode_shard(ino),count=0;
    struct efs_session_cleanup_key keys[EFS_SESSION_CLEANUP_MAX];
    CHECK(efs_session_fence_local(kv,shard,uuid,2)==EFS_OK &&
          efs_session_cleanup_select(kv,shard,uuid,1,keys,&count)==EFS_OK && count==1,
          "durable fence selects the retained normal lease");
    CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,keys,count)==EFS_OK,
          "revocation atomically replaces ownership with cleanup");
    n=sizeof(value);
    CHECK(efs_kv_get(kv,key,len,value,&n)==EFS_OK && value[28]==255 &&
          !efs_lease_any(kv,ino,1),"revoked owner still creates its cleanup marker");
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_FENCED,
          "late adoption cannot reopen after durable revocation");
    efs_kv_mem_free(kv);
}

static void test_guarded_retire_missing_authority(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[EFS_OPID_UUID_LEN];efs_ino_t ino=0;
    CHECK(kv!=NULL,"missing authority KV");if(!kv)return;
    guarded_session_init(kv,uuid);
    CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"authority",&ino)==EFS_OK,"authority file");
    struct efs_opid_req q=guarded_request(uuid,1,0);
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"authority active owner");
    uint8_t key[EFS_KV_KEY_MAX];uint32_t kl=0;
    CHECK(efs_kv_key_session(efs_kv_session_shard(uuid),uuid,key,&kl)==EFS_OK && efs_kv_del(kv,key,kl)==EFS_OK,"simulate unhosted session owner");
    CHECK(efs_lease_guarded_retire(kv,1,uuid,1)==EFS_ERR_NOT_FOUND,"missing global authority cannot claim successful retirement");
    int verdict=EFS_ERR_BUSY;
    CHECK(efs_lease_any(kv,ino,1)==1 && efs_lease_guarded_probe(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0,&verdict)==1 && verdict==EFS_OK,"missing authority preserves ownership and replay evidence");
    efs_kv_mem_free(kv);
}
static void test_guarded_window_bound(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[EFS_OPID_UUID_LEN];
    CHECK(kv!=NULL,"guarded bound KV");if(!kv)return;
    guarded_session_init(kv,uuid);
    for(unsigned i=1;i<=EFS_OPID_REPLY_CACHE;i++) {
        struct efs_opid_req q=guarded_request(uuid,i,0);
        efs_ino_t ino=((uint64_t)(i+100)<<EFS_KV_SHARD_BITS)|1;
        CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"bounded unacknowledged closed row");
        CHECK(efs_lease_any(kv,ino,1)==0,"missing inode CLOSE holds no ownership");
    }
    uint8_t wkey[EFS_KV_KEY_MAX],wvalue[13 + 60 * EFS_OPID_REPLY_CACHE];uint32_t wklen=0,wn=sizeof(wvalue);
    CHECK(efs_kv_key_opid(1,uuid,1,wkey,&wklen)==EFS_OK,"bounded window key");
    wkey[2]=EFS_KV_KIND_LEASE_EDGE;
    CHECK(efs_kv_get(kv,wkey,wklen,wvalue,&wn)==EFS_OK && wn==13+60*EFS_OPID_REPLY_CACHE,"replay storage has a fixed worst-case byte bound");
    efs_ino_t next=((uint64_t)200<<EFS_KV_SHARD_BITS)|1;
    struct efs_opid_req q=guarded_request(uuid,EFS_OPID_REPLY_CACHE+1,0);
    CHECK(efs_lease_guarded_edge(kv,next,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_BUSY && guarded_rows(kv)==EFS_OPID_REPLY_CACHE,"window pressure refuses new effect without unbounded tombstones");
    struct efs_kv_ops ops=*kv->ops;const struct efs_kv_ops *original=kv->ops;
    guarded_batch_original=ops.batch;ops.batch=guarded_batch_fault;kv->ops=&ops;
    q.ack=EFS_OPID_REPLY_CACHE;guarded_batch_fail=1;
    CHECK(efs_lease_guarded_edge(kv,next,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_IO && guarded_rows(kv)==EFS_OPID_REPLY_CACHE,"failed ack/effect batch cannot lose replay tombstones");
    guarded_batch_fail=0;
    CHECK(efs_lease_guarded_edge(kv,next,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK && guarded_rows(kv)==1,"contiguous ack retires bounded closed rows atomically");
    q.id.seq=1;q.ack=0;
    CHECK(efs_lease_guarded_edge(kv,next,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_STALE,"retired sequence remains fenced");
    kv->ops=original;efs_kv_mem_free(kv);
}

static void test_guarded_malformed_ownership(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[EFS_OPID_UUID_LEN];efs_ino_t ino=0;
    CHECK(kv!=NULL,"malformed guarded KV");if(!kv)return;
    guarded_session_init(kv,uuid);
    CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0600,"malformed",&ino)==EFS_OK,"malformed guarded file");
    struct efs_opid_req q=guarded_request(uuid,1,0);
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"valid guarded owner");
    uint8_t key[EFS_KV_KEY_MAX],good[18],bad[18];uint32_t len=0,n=sizeof(good);
    CHECK(efs_kv_key_lease(1,ino,1,uuid,1,key,&len)==EFS_OK,"malformed lease key");
    CHECK(efs_kv_get(kv,key,len,good,&n)==EFS_OK && n==sizeof(good),"save guarded ownership");
    memcpy(bad,good,sizeof(bad));bad[1]=0;bad[17]=1;
    CHECK(efs_kv_put(kv,key,len,bad,sizeof(bad))==EFS_OK,"malformed closed row retains a token");
    q.id.seq=2;
    CHECK(efs_lease_any(kv,ino,1)==1 && efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_PROTO,"malformed ownership conservatively protects inode and refuses mutation");
    int verdict=0;
    CHECK(efs_lease_guarded_probe(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==0,"failed malformed mutation records no success");
    CHECK(efs_kv_put(kv,key,len,good,sizeof(good))==EFS_OK,"restore ownership after evidence check");
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK && efs_lease_any(kv,ino,1)==0,"same identity retries after malformed evidence repaired");
    efs_kv_mem_free(kv);
}

static void test_guarded_edge_permutations(void)
{
    unsigned tested=0;
    for(unsigned a=1;a<=4;a++)for(unsigned b=1;b<=4;b++)
    for(unsigned c=1;c<=4;c++)for(unsigned d=1;d<=4;d++) {
        if(a==b || a==c || a==d || b==c || b==d || c==d)continue;
        struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[EFS_OPID_UUID_LEN];efs_ino_t ino=0;
        CHECK(kv!=NULL,"permutation KV");if(!kv)return;
        guarded_session_init(kv,uuid);
        CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0600,"order",&ino)==EFS_OK,"permutation file");
        unsigned order[4]={a,b,c,d},latest=0;
        for(unsigned i=0;i<4;i++) {
            struct efs_opid_req q=guarded_request(uuid,order[i],0);
            int expect=order[i]>latest?EFS_OK:EFS_ERR_STALE;
            unsigned flags=(order[i]&1)?EFS_LEASE_EDGE_OPEN:EFS_LEASE_EDGE_CLOSE;
            CHECK(efs_lease_guarded_edge(kv,ino,1,&q,flags,0)==expect,"all arrival orders obey per-file sequence");
            if(order[i]>latest)latest=order[i];
            CHECK(efs_lease_any(kv,ino,1)==(int)(latest&1),"ownership follows newest edge, not arrival order");
        }
        struct efs_opid_req q=guarded_request(uuid,5,4);
        CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK && guarded_rows(kv)==1,"all arrival orders safely retire old closed edge");
        q=guarded_request(uuid,2,0);
        CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_STALE && efs_lease_any(kv,ino,1)==1,"retired delayed CLOSE preserves new ownership in every order");
        efs_kv_mem_free(kv);tested++;
    }
    CHECK(tested==24,"all four-edge permutations covered");
}

/* Pending adoption cleanup is independent of the normal-open bit. A stale
 * cleanup keeps a bounded owner until a fresh, resolved edge can release it. */
static void test_pending_adoption_permutations(void)
{
    unsigned tested=0;
    for(unsigned a=2;a<=6;a++)for(unsigned b=2;b<=6;b++)
    for(unsigned c=2;c<=6;c++)for(unsigned d=2;d<=6;d++)for(unsigned e=2;e<=6;e++) {
        unsigned order[5]={a,b,c,d,e},bits=0;
        for(unsigned i=0;i<5;i++)bits|=1u<<order[i];
        if(bits!=124)continue;
        struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[EFS_OPID_UUID_LEN];efs_ino_t ino=0;
        CHECK(kv!=NULL,"pending permutation KV");if(!kv)return;
        guarded_session_init(kv,uuid);
        struct efs_opid_req create=guarded_request(uuid,1,0);
        CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,"adopt",0,-1,&create,uuid,1,&ino)==EFS_OK,"pending permutation CREATE");
        uint64_t latest=0;int normal=0,pending=1;
        for(unsigned i=0;i<5;i++) {
            unsigned seq=order[i],flags=seq==4?EFS_LEASE_EDGE_CLEAR_PENDING:
                    ((seq==2 || seq==5)?EFS_LEASE_EDGE_OPEN:EFS_LEASE_EDGE_CLOSE);
            struct efs_opid_req q=guarded_request(uuid,seq,0);
            int expect=seq<latest?EFS_ERR_STALE:EFS_OK;
            CHECK(efs_lease_guarded_edge(kv,ino,1,&q,flags,seq==4?1:0)==expect,"pending/adoption edge ordering verdict");
            if(expect==EFS_OK) {
                latest=seq;
                if(seq==4)pending=0;else normal=flags==EFS_LEASE_EDGE_OPEN;
            }
            CHECK(efs_lease_any(kv,ino,1)==(normal || pending),"each adoption ordering preserves precisely owned state");
            int verdict=EFS_ERR_BUSY;
            CHECK(efs_lease_guarded_probe(kv,ino,1,&q,flags,seq==4?1:0,&verdict)==1 && verdict==expect,"ambiguous adoption edge resolves exact stored verdict");
        }
        CHECK(!normal,"highest final-close always removes normal ownership");
        struct efs_opid_req cleanup=guarded_request(uuid,7,6);
        CHECK(efs_lease_guarded_edge(kv,ino,1,&cleanup,pending?EFS_LEASE_EDGE_CLEAR_PENDING:EFS_LEASE_EDGE_CLOSE,pending?1:0)==EFS_OK && !efs_lease_any(kv,ino,1),"fresh cleanup releases stale pending owner after all outcomes known");
        struct efs_opid_req old=guarded_request(uuid,2,0);
        CHECK(efs_lease_guarded_edge(kv,ino,1,&old,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_STALE,"retired adoption cannot resurrect ownership");
        CHECK(efs_meta_apply_unlink(kv,1,"adopt",T0+1)==EFS_OK,"reclaim after resolved adoption cleanup");
        struct efs_meta_row row;CHECK(efs_meta_apply_get_inode(kv,ino,&row)==EFS_ERR_NOT_FOUND,"no orphan after adoption permutations");
        efs_kv_mem_free(kv);tested++;
    }
    CHECK(tested==120,"all five pending/adoption edge permutations covered");
}

static void test_prepared_owner_fence(void)
{
    for (unsigned commit = 0; commit < 2; commit++) {
        struct efs_kv *kv = efs_kv_mem_create();
        CHECK(kv != NULL, "owner fence kv");
        if (!kv)
            continue;
        uint8_t uuid[EFS_OPID_UUID_LEN];
        uuid_of(uuid, 201 + commit);
        struct efs_txid tx = {{0}}, other = {{0}};
        tx.bytes[15] = 1;
        other.bytes[15] = 2;
        struct efs_txn_parts parts = {.n = 1, .shard = {7}};
        CHECK(efs_session_create(kv, uuid, 1) == EFS_OK, "owner global session");
        CHECK(efs_session_register(kv, uuid, 1, 7) == EFS_OK, "owner register");
        CHECK(efs_session_establish(kv, 7, uuid, 1) == EFS_OK, "owner establish");
        CHECK(efs_session_fence_local(kv,7,uuid,0)==EFS_ERR_INVAL,"zero epoch is not a fence barrier");
        CHECK(efs_session_prepare_owner(kv, 8, uuid, 1, &tx, &parts) == EFS_ERR_INVAL,
              "owner must be participant");
        CHECK(efs_session_prepare_owner(kv, 7, uuid, 1, &tx, &parts) == EFS_OK,
              "prepare owner guard");
        CHECK(efs_session_prepare_owner(kv, 7, uuid, 1, &tx, &parts) == EFS_OK,
              "owner retry idempotent");
        CHECK(efs_session_prepare_owner(kv, 7, uuid, 1, &other, &parts) == EFS_ERR_BUSY,
              "concurrent owner no wait");
        uint8_t lease_key[EFS_KV_KEY_MAX], pending[EFS_LEASE_PENDING_VALUE_LEN];
        uint32_t lease_len = 0;
        CHECK(efs_kv_key_lease(7, 7, 1, uuid, 1, lease_key, &lease_len) == EFS_OK,
              "prepared lease key");
        CHECK(efs_lease_pending_value(1, pending) == EFS_OK, "prepared pending value");
        CHECK(efs_txn_prepare_excl_value(kv, &tx, &parts, lease_key, lease_len, NULL,
                                         EFS_TXN_ABSENT, EFS_TXN_PUT, pending,
                                         sizeof(pending)) == EFS_OK,
              "lease and owner same transaction");
        CHECK(efs_lease_any(kv, 7, 1) == 0, "prepared lease not materialized before commit");
        CHECK(efs_session_begin_fence(kv, uuid) == EFS_OK, "begin owner fence");
        CHECK(efs_session_fence_local(kv, 7, uuid, 2) == EFS_ERR_BUSY,
              "prepared owner blocks fence ACK");
        CHECK(efs_session_establish(kv, 7, uuid, 2) == EFS_ERR_BUSY,
              "new establish cannot overwrite prepared guard");
        CHECK(efs_session_reclaimable(kv, 7, uuid, 1) == EFS_ERR_BUSY,
              "cannot retire unresolved owner");
        const struct efs_kv_ops *saved_ops = kv->ops;
        struct efs_kv_ops fault_ops = *saved_ops;
        guarded_batch_original = fault_ops.batch;
        fault_ops.batch = guarded_batch_fault;
        kv->ops = &fault_ops;
        guarded_batch_fail = 1;
        CHECK(efs_txn_resolve(kv, &tx, 7, commit ? EFS_TXN_COMMIT : EFS_TXN_ABORT) == EFS_ERR_IO,
              "failed resolve keeps owner and effect atomic");
        guarded_batch_fail = 0;
        kv->ops = saved_ops;
        CHECK(efs_session_fence_local(kv, 7, uuid, 2) == EFS_ERR_BUSY,
              "failed resolve cannot release guard early");
        CHECK(efs_lease_any(kv, 7, 1) == 0, "failed resolve publishes no pending lease");
        CHECK(efs_txn_resolve(kv, &tx, 7, commit ? EFS_TXN_COMMIT : EFS_TXN_ABORT) == EFS_OK,
              "drain prepared owner");
        CHECK(efs_lease_any(kv, 7, 1) == (int)commit, "resolved owner and lease agree");
        CHECK(efs_session_fence_local(kv, 7, uuid, 2) == EFS_OK,
              "floor only after transaction resolution");
        CHECK(efs_txn_resolve(kv, &tx, 7, commit ? EFS_TXN_COMMIT : EFS_TXN_ABORT) == EFS_OK,
              "late resolve idempotent");
        CHECK(efs_session_accept(kv, 7, uuid, 1) == EFS_ERR_FENCED,
              "late resolve cannot roll floor back");
        CHECK(efs_session_prepare_owner(kv, 7, uuid, 1, &other, &parts) == EFS_ERR_FENCED,
              "fenced owner cannot prepare");
        CHECK(efs_session_ack_fence(kv, uuid, 7) == EFS_OK, "ack drained shard");
        CHECK(efs_session_finish_fence(kv, uuid) == EFS_OK, "finish drained owner barrier");
        CHECK(efs_session_reclaimable(kv, 7, uuid, 1) == EFS_OK, "fully drained owner may retire");
        CHECK(efs_lease_drop_session(kv, 7, uuid, 1) == EFS_OK,
              "drop committed owner after complete barrier");
        CHECK(efs_lease_any(kv, 7, 1) == 0, "no ownership survives completed revocation");
        efs_kv_mem_free(kv);
    }
}

static void test_prepared_owner_cold(void)
{
    for (unsigned commit = 0; commit < 2; commit++) {
        char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-prepared-owner-XXXXXX");
        if (!efs_test_mkdtemp(dir)) {
            CHECK(0, "cold owner root");
            return;
        }
        struct efs_kv_lsm_cfg cfg = {0};
        uint8_t uuid[EFS_OPID_UUID_LEN];
        uuid_of(uuid, 211 + commit);
        struct efs_txid tx = {{0}};
        tx.bytes[15] = 9;
        struct efs_txn_parts parts = {.n = 1, .shard = {1}};
        for (unsigned phase = 0; phase < 4; phase++) {
            pid_t pid = fork();
            CHECK(pid >= 0, "cold owner fork");
            if (pid < 0)
                break;
            if (!pid) {
                struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
                if (!kv)
                    _exit(2);
                if (!phase) {
                    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"cold pending namespace init");
                    CHECK(efs_session_create(kv, uuid, 1) == EFS_OK, "cold owner create");
                    CHECK(efs_session_register(kv, uuid, 1, 1) == EFS_OK, "cold owner register");
                    CHECK(efs_session_establish(kv, 1, uuid, 1) == EFS_OK, "cold owner establish");
                    CHECK(efs_session_prepare_owner(kv, 1, uuid, 1, &tx, &parts) == EFS_OK,
                          "cold prepare owner");
                    uint8_t key[EFS_KV_KEY_MAX], value[EFS_LEASE_PENDING_VALUE_LEN];
                    uint32_t len = 0;
                    CHECK(efs_kv_key_lease(1, 4097, 1, uuid, 1, key, &len) == EFS_OK,
                          "cold lease key");
                    CHECK(efs_lease_pending_value(9, value) == EFS_OK, "cold lease value");
                    CHECK(efs_txn_prepare_excl_value(kv, &tx, &parts, key, len, NULL,
                                                     EFS_TXN_ABSENT, EFS_TXN_PUT, value,
                                                     sizeof(value)) == EFS_OK,
                          "cold pending lease intent");
                } else if (phase == 1) {
                    CHECK(efs_session_begin_fence(kv, uuid) == EFS_OK, "cold begin fence");
                    CHECK(efs_session_fence_local(kv, 1, uuid, 2) == EFS_ERR_BUSY,
                          "cold prepared guard blocks fence");
                } else if (phase == 2) {
                    CHECK(efs_txn_resolve(kv, &tx, 1, commit ? EFS_TXN_COMMIT : EFS_TXN_ABORT) ==
                              EFS_OK,
                          "cold resolve owner");
                    CHECK(efs_lease_any(kv, 4097, 1) == (int)commit, "cold resolved lease exact");
                    CHECK(efs_session_fence_local(kv, 1, uuid, 2) == EFS_OK,
                          "cold floor after resolve");
                    CHECK(efs_session_ack_fence(kv, uuid, 1) == EFS_OK, "cold ACK");
                    CHECK(efs_session_finish_fence(kv, uuid) == EFS_OK, "cold finish");
                    CHECK(efs_lease_drop_session(kv, 1, uuid, 1) == EFS_OK, "cold drop");
                } else {
                    CHECK(efs_txn_resolve(kv, &tx, 1, commit ? EFS_TXN_COMMIT : EFS_TXN_ABORT) ==
                              EFS_OK,
                          "cold delayed resolve");
                    CHECK(efs_session_accept(kv, 1, uuid, 1) == EFS_ERR_FENCED,
                          "cold floor retained");
                    CHECK(efs_lease_any(kv, 4097, 1) == 0,
                          "cold delayed resolve cannot restore lease");
                    struct efs_opid_req q={0};memcpy(q.id.client_uuid,uuid,sizeof(uuid));q.id.session_epoch=1;q.id.seq=10;
                    efs_ino_t late=0;struct efs_meta_dentry dent;
                    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,"after-fence",0,-1,&q,uuid,1,&late)==EFS_ERR_FENCED&&!late,"cold delayed CREATE cannot publish an old owner");
                    CHECK(efs_meta_apply_lookup(kv,1,"after-fence",&dent)==EFS_ERR_NOT_FOUND,"cold fenced CREATE has no name");
                }
                _exit(failures ? 1 : 0); /* deliberately no LSM close/checkpoint */
            }
            int status = 0;
            CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 0,
                  "cold owner acknowledged phase");
            struct efs_kv *kv = efs_kv_lsm_open(dir, &cfg);
            CHECK(kv != NULL, "cold owner reopen");
            if (!kv)
                break;
            CHECK(efs_lease_any(kv, 4097, 1) == 0, "cold no early/retired ownership");
            if (phase < 2)
                CHECK(efs_session_fence_local(kv, 1, uuid, 2) == EFS_ERR_BUSY,
                      "cold owner barrier survived process exit");
            else
                CHECK(efs_session_accept(kv, 1, uuid, 1) == EFS_ERR_FENCED,
                      "cold revocation survived process exit");
            efs_kv_lsm_close(kv);
        }
        DIR *owned = opendir(dir);
        CHECK(owned != NULL, "cold owner cleanup");
        if (owned) {
            struct dirent *de;
            while ((de = readdir(owned)))
                if (strcmp(de->d_name, ".") && strcmp(de->d_name, "..")) {
                    char path[1024];
                    snprintf(path, sizeof(path), "%s/%s", dir, de->d_name);
                    CHECK(!unlink(path), "cold owner remove file");
                }
            closedir(owned);
            CHECK(!rmdir(dir), "cold owner remove root");
        }
    }
}

static void test_pending_create_session_fence(void)
{
    struct efs_kv *kv=efs_kv_mem_create();CHECK(kv!=NULL,"pending admission KV");if(!kv)return;
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"pending admission init");
    uint8_t uuid[EFS_OPID_UUID_LEN];uuid_of(uuid,224);
    struct efs_opid_req q={0};memcpy(q.id.client_uuid,uuid,sizeof(uuid));q.id.session_epoch=1;q.id.seq=1;
    efs_ino_t ino=0;struct efs_meta_dentry dent;struct efs_opid_reply rep;
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,"admission",0,-1,&q,uuid,1,&ino)==EFS_ERR_UNREGISTERED,"unestablished pending CREATE refuses ownership");
    CHECK(efs_meta_apply_lookup(kv,1,"admission",&dent)==EFS_ERR_NOT_FOUND,"unestablished CREATE has no namespace effect");
    CHECK(efs_meta_apply_opid_probe(kv,1,&q.id,&rep)==EFS_ERR_UNREGISTERED,"unestablished CREATE records no verdict");
    CHECK(efs_session_create(kv,uuid,1)==EFS_OK&&efs_session_register(kv,uuid,1,1)==EFS_OK&&efs_session_establish(kv,1,uuid,1)==EFS_OK,"pending session admitted");
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,"admission",0,-1,&q,uuid,1,&ino)==EFS_OK&&ino,"admitted pending CREATE");
    uint8_t replay_key[EFS_KV_KEY_MAX],replay_value[EFS_OPID_VAL_MAX];uint32_t replay_len=0,replay_bytes=sizeof(replay_value);
    CHECK(efs_kv_key_opid(1,uuid,1,replay_key,&replay_len)==EFS_OK&&efs_kv_get(kv,replay_key,replay_len,replay_value,&replay_bytes)==EFS_OK,"save pre-fence replay evidence");
    CHECK(efs_session_begin_fence(kv,uuid)==EFS_OK&&efs_session_fence_local(kv,1,uuid,2)==EFS_OK&&efs_session_ack_fence(kv,uuid,1)==EFS_OK&&efs_session_finish_fence(kv,uuid)==EFS_OK,"pending session durably revoked");
    CHECK(efs_lease_drop_session(kv,1,uuid,1)==EFS_OK&&!efs_lease_any(kv,ino,1),"revoked pending ownership removed");
    /* Model a crash after persisting the floor but before old-window deletion. */
    CHECK(efs_kv_put(kv,replay_key,replay_len,replay_value,replay_bytes)==EFS_OK,"retained old replay row behind durable floor");
    CHECK(efs_meta_apply_opid_probe(kv,1,&q.id,&rep)==EFS_ERR_FENCED,"durable floor supersedes retained successful receipt");
    efs_ino_t late=0;
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,"admission",0,-1,&q,uuid,1,&late)==EFS_ERR_FENCED&&!late,"fenced replay cannot grant adoption");
    q.id.seq=2;q.ack=1;
    CHECK(efs_meta_apply_create_file_log_pending(kv,&g_at,1,S_IFREG|0600,"late",0,-1,&q,uuid,1,&late)==EFS_ERR_FENCED&&!late,"delayed pending CREATE cannot cross local fence");
    CHECK(efs_meta_apply_lookup(kv,1,"late",&dent)==EFS_ERR_NOT_FOUND,"fenced CREATE leaves no name");
    CHECK(efs_meta_apply_opid_probe(kv,1,&q.id,&rep)==EFS_ERR_FENCED,"fenced CREATE has no readable new verdict");
    CHECK(!efs_lease_any(kv,ino,1),"late retry cannot resurrect removed pending ownership");
    efs_kv_mem_free(kv);
}

static void test_bounded_session_cleanup(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16],other[16];
    struct efs_session_cleanup_key first[8],next[8],again[8],bad[8];uint32_t n=0,m=0;
    uuid_of(uuid,61);uuid_of(other,62);
    CHECK(kv!=NULL,"bounded cleanup KV");if(!kv)return;
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"bounded cleanup init");
    efs_ino_t ino=0;struct efs_meta_row row;
    CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"bounded",&ino)==EFS_OK,
          "bounded cleanup live inode");
    CHECK(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK,"bounded cleanup generation");
    uint32_t shard=efs_kv_inode_shard(ino);uint8_t key[EFS_KV_KEY_MAX],one=1;uint32_t len;
    for (uint32_t i=0;i<13;i++) {
        efs_ino_t file=ino+(uint64_t)i*4096;
        CHECK(efs_kv_key_lease(shard,file,row.generation,uuid,1,key,&len)==EFS_OK &&
              efs_kv_put(kv,key,len,&one,1)==EFS_OK,"seed old lease");
    }
    for (uint32_t i=0;i<8;i++) {
        CHECK(efs_kv_key_lock(shard,ino,row.generation,1,0,UINT64_MAX,1,i+1,uuid,1,key,&len)==EFS_OK &&
              efs_kv_put(kv,key,len,lockv,EFS_LOCK_VAL)==EFS_OK,"seed old lock");
    }
    CHECK(efs_session_cleanup_select(kv,shard,uuid,1,first,&n)==EFS_ERR_BUSY && !n,
          "missing floor is not empty cleanup");
    CHECK(efs_session_establish(kv,shard,uuid,1)==EFS_OK,"cleanup establish");
    CHECK(efs_session_cleanup_select(kv,shard,uuid,1,first,&n)==EFS_ERR_BUSY,
          "active session cannot be cleaned");
    CHECK(efs_session_fence_local(kv,shard,uuid,2)==EFS_OK,"cleanup durable floor");
    CHECK(efs_kv_key_lease(shard,ino,row.generation,other,1,key,&len)==EFS_OK &&
          efs_kv_put(kv,key,len,&one,1)==EFS_OK,"seed foreign owner");
    CHECK(efs_kv_key_lease(shard,ino,row.generation,uuid,2,key,&len)==EFS_OK &&
          efs_kv_put(kv,key,len,&one,1)==EFS_OK,"seed newer epoch");
    CHECK(efs_session_cleanup_select(kv,shard,uuid,1,first,&n)==EFS_OK && n==8,
          "select only bounded old-owner keys");
    memcpy(bad,first,sizeof(bad));bad[1]=bad[0];
    CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,bad,n)==EFS_ERR_INVAL,"duplicate rejects whole batch");
    memcpy(bad,first,sizeof(bad));bad[n-1].key[19]^=1;
    CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,bad,n)==EFS_ERR_INVAL,"foreign UUID rejects whole batch");
    memcpy(bad,first,sizeof(bad));bad[n-1].key[38]=2;
    CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,bad,n)==EFS_ERR_INVAL,"newer epoch rejects whole batch");
    struct efs_txid tx={{99}};struct efs_txn_parts parts={.n=1,.shard={shard}};
    CHECK(efs_txn_prepare_excl_value(kv,&tx,&parts,first[0].key,first[0].len,&one,1,
          EFS_TXN_PUT,&one,1)==EFS_OK,"prepared cleanup key fixture");
    CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,first,n)==EFS_ERR_BUSY,
          "prepared row refuses cleanup before any deletion");
    CHECK(efs_txn_resolve(kv,&tx,shard,EFS_TXN_ABORT)==EFS_OK,"later resolution releases cleanup");
    /* K42: another client's close-step transaction holds the inode's
     * last-close marker (the cleanup batch must create it): the applied
     * batch refuses with BUSY and deletes nothing, a definite no-op the
     * server certifies for a retry. */
    {
        uint32_t anchor=efs_kv_anchor_shard(shard),ml=0;uint8_t marker[EFS_KV_KEY_MAX];
        CHECK(efs_kv_key_reap(anchor,ino,marker,&ml)==EFS_OK,"marker intent key");
        marker[2]=EFS_KV_KIND_CLOSE_STEP;
        struct efs_txid mt={{98}};struct efs_txn_parts mp={.n=1,.shard={anchor}};
        CHECK(efs_txn_prepare_excl_value(kv,&mt,&mp,marker,ml,NULL,EFS_TXN_ABSENT,
              EFS_TXN_PUT,&one,1)==EFS_OK,"foreign close-step intent fixture");
        CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,first,n)==EFS_ERR_BUSY,
              "marker under a foreign intent refuses cleanup (K42)");
        CHECK(efs_session_cleanup_select(kv,shard,uuid,1,again,&m)==EFS_OK && m==n,
              "refused cleanup deleted nothing");
        CHECK(efs_txn_resolve(kv,&mt,anchor,EFS_TXN_ABORT)==EFS_OK,"foreign intent resolves");
    }
    struct efs_kv_ops ops=*kv->ops;
    guarded_batch_original=ops.batch;ops.batch=guarded_batch_fault;kv->ops=&ops;
    guarded_batch_fail=1;
    CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,first,n)==EFS_ERR_IO,"atomic cleanup failure");
    guarded_batch_fail=0;
    uint8_t before_marker[EFS_KV_KEY_MAX],before_value[EFS_CLOSE_STEP_VALUE];uint32_t before_len,before_vlen=sizeof(before_value);
    CHECK(efs_kv_key_reap(efs_kv_anchor_shard(shard),ino,before_marker,&before_len)==EFS_OK,"atomic marker key");
    before_marker[2]=EFS_KV_KIND_CLOSE_STEP;
    CHECK(efs_kv_get(kv,before_marker,before_len,before_value,&before_vlen)==EFS_ERR_NOT_FOUND,
          "failed cleanup cannot persist marker ahead of lease deletion");
    CHECK(efs_session_cleanup_select(kv,shard,uuid,1,again,&m)==EFS_OK && m==n,
          "failed cleanup retains all old keys");
    for(uint32_t i=0;i<n;i++) CHECK(again[i].len==first[i].len &&
          !memcmp(again[i].key,first[i].key,first[i].len),"failure retains exact selected batch");
    CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,first,n)==EFS_OK,"apply exact cleanup batch");
    uint8_t marker[EFS_KV_KEY_MAX],value[EFS_CLOSE_STEP_VALUE];uint32_t ml,vl=sizeof(value);
    CHECK(efs_kv_key_reap(efs_kv_anchor_shard(shard),ino,marker,&ml)==EFS_OK,"close obligation key");
    marker[2]=EFS_KV_KIND_CLOSE_STEP;
    CHECK(efs_kv_get(kv,marker,ml,value,&vl)==EFS_OK && vl==sizeof(value) && value[35]==255,
          "lease deletion atomically retains durable close obligation");
    CHECK(efs_session_cleanup_select(kv,shard,uuid,1,next,&m)==EFS_OK && m==8,"next bounded phase");
    CHECK(efs_kv_del(kv,marker,ml)==EFS_OK,"retire owned first obligation fixture");
    CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,first,n)==EFS_OK,"exact replay safe");
    vl=sizeof(value);
    CHECK(efs_kv_get(kv,marker,ml,value,&vl)==EFS_ERR_NOT_FOUND,"exact lease cleanup replay cannot recreate retired obligation");
    uint32_t k=0;
    CHECK(efs_session_cleanup_select(kv,shard,uuid,1,again,&k)==EFS_OK && k==m,"replay keeps next batch");
    for(uint32_t i=0;i<m;i++) CHECK(again[i].len==next[i].len &&
          !memcmp(again[i].key,next[i].key,next[i].len),"replay cannot consume later keys");
    CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,next,m)==EFS_OK,"second mixed batch");
    CHECK(efs_session_cleanup_select(kv,shard,uuid,1,next,&m)==EFS_OK && m==5,"final lock batch");
    CHECK(efs_session_cleanup_apply(kv,shard,uuid,1,next,m)==EFS_OK,"final exact batch");
    CHECK(efs_session_cleanup_select(kv,shard,uuid,1,next,&m)==EFS_OK && !m,"lease lock phase empty");
    uint8_t got[8];uint32_t gl=sizeof(got);
    CHECK(efs_kv_key_lease(shard,ino,row.generation,other,1,key,&len)==EFS_OK &&
          efs_kv_get(kv,key,len,got,&gl)==EFS_OK,"foreign owner survives");
    gl=sizeof(got);
    CHECK(efs_kv_key_lease(shard,ino,row.generation,uuid,2,key,&len)==EFS_OK &&
          efs_kv_get(kv,key,len,got,&gl)==EFS_OK,"new epoch survives");
    /* A malformed matching row must not turn into a false empty phase. */
    CHECK(efs_kv_key_lease(shard,ino,row.generation,uuid,1,key,&len)==EFS_OK &&
          efs_kv_put(kv,key,len-1,&one,1)==EFS_OK,"malformed lease fixture");
    CHECK(efs_session_cleanup_select(kv,shard,uuid,1,next,&m)==EFS_ERR_PROTO && !m,
          "malformed cleanup fails closed");
    efs_kv_mem_free(kv);
}

static void test_deferred_close_empty_proof(void)
{
    for(unsigned kind=0;kind<9;kind++) {
        struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16],other[16]={77};efs_ino_t ino=0;
        guarded_session_init(kv,uuid);
        CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"empty-proof",&ino)==EFS_OK,"empty proof file");
        struct efs_opid_req q=guarded_request(uuid,1,0);
        CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"empty proof open");
        uint32_t shard=efs_kv_inode_shard(ino),len=0;uint8_t key[EFS_KV_KEY_MAX],one=1;
        if(kind==1)CHECK(efs_session_establish(kv,efs_kv_inode_shard(ino),other,1)==EFS_OK && efs_lease_open(kv,ino,1,other,1)==EFS_OK,"foreign live lease");
        if(kind==2) {
            CHECK(efs_kv_key_lease(shard,ino,1,other,1,key,&len)==EFS_OK &&
                  efs_kv_put(kv,key,len,&one,1)==EFS_OK,"unknown foreign ownership");
        }
        if(kind==3)CHECK(efs_kv_key_lock(shard,ino,1,1,0,UINT64_MAX,1,1,uuid,1,key,&len)==EFS_OK &&
                        efs_kv_put(kv,key,len,lockv,EFS_LOCK_VAL)==EFS_OK,"empty proof lock debt");
        if(kind==4)CHECK(efs_kv_key_append_rsv(shard,ino,1,0,key,&len)==EFS_OK &&
                        efs_kv_put(kv,key,len,&one,1)==EFS_OK,"empty proof append reservation");
        if(kind==5)CHECK(efs_kv_key_append_cur(shard,ino,1,key,&len)==EFS_OK &&
                        efs_kv_put(kv,key,len,&one,1)==EFS_OK,"empty proof append cursor");
        if(kind==6) {
            uint8_t value[512];uint32_t vl=sizeof(value);struct efs_txid tx={{111}};
            struct efs_txn_parts parts={.n=1};parts.shard[0]=shard;
            CHECK(efs_kv_key_inode(shard,ino,key,&len)==EFS_OK && efs_kv_get(kv,key,len,value,&vl)==EFS_OK &&
                  efs_txn_prepare_excl_value(kv,&tx,&parts,key,len,value,vl,EFS_TXN_PUT,value,vl)==EFS_OK,"empty proof unresolved inode intent");
        }
        if(kind==7)CHECK(efs_meta_apply_unlink(kv,1,"empty-proof",T0)==EFS_OK,"empty proof unlinked inode");
        if(kind==8) {
            uint8_t closed[18]={3,0};closed[9]=1;
            for(unsigned i=0;i<65;i++) {
                other[0]=(uint8_t)(100+i);
                CHECK(efs_kv_key_lease(shard,ino,1,other,1,key,&len)==EFS_OK &&
                      efs_kv_put(kv,key,len,closed,sizeof(closed))==EFS_OK,"bounded proof closed tombstones");
            }
        }
        uint8_t marker[EFS_KV_KEY_MAX],value[EFS_CLOSE_STEP_VALUE];uint32_t ml,vl=sizeof(value);
        CHECK(efs_kv_key_reap(efs_kv_anchor_shard(shard),ino,marker,&ml)==EFS_OK,"empty proof marker key");marker[2]=EFS_KV_KIND_CLOSE_STEP;
        q.id.seq=2;q.ack=1;
        if(!kind) {
            const struct efs_kv_ops *saved=kv->ops;struct efs_kv_ops fault=*saved;
            guarded_batch_original=fault.batch;fault.batch=guarded_batch_fault;kv->ops=&fault;guarded_batch_fail=1;
            CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_IO &&
                  efs_lease_any(kv,ino,1)==1,"empty close batch failure retains ownership");
            int verdict=999;
            CHECK(efs_lease_guarded_probe_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==0,"empty close failure has no false receipt");
            guarded_batch_fail=0;kv->ops=saved;
        }
        CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"empty proof close");
        int rc=efs_kv_get(kv,marker,ml,value,&vl);
        CHECK(kind?rc==EFS_OK:rc==EFS_ERR_NOT_FOUND,"only proven empty live close omits cleanup");
        int verdict=999;
        CHECK(efs_lease_guarded_probe_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==1 && verdict==EFS_OK,"all closes retain exact durable receipt");
        if(!kind) {
            q.id.seq=3;
            CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"empty close reopen");
            q.id.seq=2;
            CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK &&
                  efs_lease_any(kv,ino,1)==1,"old empty close replay cannot close new ownership");
        }
        efs_kv_mem_free(kv);
    }
}

/* K167: the rename reads the victim's lease set, pins the row (an EXCL intent on the inode row, K165 step A), and reads the set
 * again; the second read is exact only if no OPEN edge can apply after the pin. A lease that exists before the pin is seen by
 * efs_lease_any; an OPEN edge (legacy and identified) that applies while the row is under the intent is refused BUSY and
 * leaves the set unchanged; the same edge applies when the intent is gone. */
static void test_k167_pin_refuses_open_edge(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16];efs_ino_t ino=0;
    guarded_session_init(kv,uuid);
    CHECK(!efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"k167-pin",&ino),"k167 file");
    uint8_t key[EFS_KV_KEY_MAX],row[2*EFS_INODE_ROW_SIZE];uint32_t kl=0,rl=sizeof(row);
    uint32_t shard=efs_kv_inode_shard(ino);
    CHECK(!efs_kv_key_inode(shard,ino,key,&kl),"k167 inode key");
    CHECK(!efs_kv_get(kv,key,kl,row,&rl) && rl>0,"k167 row image");
    CHECK(efs_lease_any(kv,ino,1)==0,"k167 no lease before the pin");
    struct efs_txid tx={{167}};struct efs_txn_parts parts={.n=1};parts.shard[0]=shard;
    CHECK(!efs_txn_prepare_excl_value(kv,&tx,&parts,key,kl,row,rl,EFS_TXN_DEL,NULL,0),"k167 pin: the row under an exclusive intent");
    struct efs_opid_req q=guarded_request(uuid,1,0);
    CHECK(efs_lease_open_blocked(kv,ino)==EFS_ERR_BUSY,"k167 the K165 REPORT wait sees the pin");
    CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_ERR_BUSY,"k167 legacy OPEN after the pin is refused");
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_BUSY,"k167 identified OPEN after the pin is refused");
    CHECK(efs_lease_any(kv,ino,1)==0,"k167 the second read after the pin still sees no lease");
    CHECK(!efs_txn_resolve(kv,&tx,shard,EFS_TXN_ABORT),"k167 release the pin");
    CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_OK && efs_lease_any(kv,ino,1)==1,"k167 the edge applies once the pin is gone");
    efs_kv_mem_free(kv);
}

/* Internal HOLD-close identity is ordered by this inode group's committed
 * log index, disjoint from nonzero client epochs. An old cleanup must not
 * retire the next close, and the prepared marker blocks a reopen. */
static void test_internal_close_identity(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16];efs_ino_t ino=0;
    guarded_session_init(kv,uuid);
    CHECK(!efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"internal-close",&ino),"internal close file");
    uint8_t key[EFS_KV_KEY_MAX],first[EFS_CLOSE_STEP_VALUE]={0},next[EFS_CLOSE_STEP_VALUE];
    uint32_t kl=0,shard=efs_kv_inode_shard(ino);
    CHECK(!efs_kv_key_reap(efs_kv_anchor_shard(shard),ino,key,&kl),"internal marker key");
    key[2]=EFS_KV_KIND_CLOSE_STEP;first[7]=1;first[35]=41;
    CHECK(efs_close_step_identity_valid(first),"internal domain valid");
    CHECK(!efs_kv_put(kv,key,kl,first,sizeof(first)),"internal marker seed");
    memcpy(next,first,sizeof(next));next[35]=42;
    CHECK(!efs_kv_put(kv,key,kl,next,sizeof(next)),"next committed close identity");
    CHECK(efs_close_step_apply(kv,ino,first,EFS_CLOSE_STEP_RETIRE)==EFS_ERR_STALE,"old internal close cannot retire next");
    struct efs_txid tx={{94}};struct efs_txn_parts parts={.n=1};parts.shard[0]=efs_kv_anchor_shard(shard);
    CHECK(!efs_txn_prepare_excl_value(kv,&tx,&parts,key,kl,next,sizeof(next),EFS_TXN_PUT,next,sizeof(next)),"internal marker prepared");
    CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_ERR_BUSY,"internal close guard blocks legacy reopen");
    struct efs_opid_req q=guarded_request(uuid,1,0);
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_BUSY,"internal close guard blocks identified reopen");
    CHECK(!efs_txn_resolve(kv,&tx,parts.shard[0],EFS_TXN_ABORT),"release internal close owner");
    CHECK(!efs_close_step_apply(kv,ino,next,EFS_CLOSE_STEP_LOCKS),"internal lock phase");
    CHECK(!efs_close_step_apply(kv,ino,next,EFS_CLOSE_STEP_RETIRE),"internal marker retires after owned cleanup");
    CHECK(!efs_close_step_apply(kv,ino,next,EFS_CLOSE_STEP_RETIRE),"retirement replay");
    next[8]=1;
    CHECK(!efs_close_step_identity_valid(next) && efs_close_step_apply(kv,ino,next,EFS_CLOSE_STEP_RETIRE)==EFS_ERR_INVAL,
          "epoch-zero nonzero UUID refuses instead of aliasing a client");
    efs_kv_mem_free(kv);
}

static void test_deferred_close_identity(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16];efs_ino_t ino=0;
    guarded_session_init(kv,uuid);
    CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"deferred",&ino)==EFS_OK,"deferred file");
    struct efs_opid_req q=guarded_request(uuid,1,0);
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"deferred open");
    uint8_t key[EFS_KV_KEY_MAX],before[EFS_CLOSE_STEP_VALUE],value[EFS_CLOSE_STEP_VALUE];uint32_t len,n;
    CHECK(efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(ino)),ino,key,&len)==EFS_OK,"close step key");
    key[2]=EFS_KV_KIND_CLOSE_STEP;
    uint8_t cleanup_lock[EFS_KV_KEY_MAX];uint32_t cleanup_len;
    CHECK(efs_kv_key_lock(efs_kv_inode_shard(ino),ino,1,1,0,UINT64_MAX,1,1,uuid,1,cleanup_lock,&cleanup_len)==EFS_OK &&
          efs_kv_put(kv,cleanup_lock,cleanup_len,lockv,EFS_LOCK_VAL)==EFS_OK,"real close cleanup debt");
    q.id.seq=2;q.ack=1;
    const struct efs_kv_ops *saved=kv->ops;struct efs_kv_ops ops=*saved;
    guarded_batch_original=ops.batch;ops.batch=guarded_batch_fault;kv->ops=&ops;guarded_batch_fail=1;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_IO,"close obligation atomic failure");
    n=sizeof(value);CHECK(efs_kv_get(kv,key,len,value,&n)==EFS_ERR_NOT_FOUND,"failed close no obligation");
    CHECK(efs_lease_any(kv,ino,1)==1,"failed close retains ownership");
    guarded_batch_fail=0;kv->ops=saved;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"atomic deferred close retry");
    n=sizeof(value);CHECK(efs_kv_get(kv,key,len,value,&n)==EFS_OK && n==36,"identified close obligation");
    CHECK(!memcmp(value+8,uuid,16) && value[27]==1 && value[35]==2,"close identity exact UUID epoch sequence");
    memcpy(before,value,sizeof(value));
    int verdict=123;
    CHECK(efs_lease_guarded_probe_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==1 && verdict==EFS_OK,"deferred lost reply probe");
    CHECK(efs_lease_guarded_probe(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==EFS_ERR_PROTO,"legacy/deferred identities distinct");
    struct efs_txid tx={{82}};struct efs_txn_parts parts={.n=1};parts.shard[0]=efs_kv_anchor_shard(efs_kv_inode_shard(ino));
    CHECK(efs_txn_prepare_excl_value(kv,&tx,&parts,key,len,value,n,EFS_TXN_PUT,value,n)==EFS_OK,"prepare close obligation");
    q.id.seq=3;q.ack=1;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_BUSY,"reopen blocked by close ownership");
    CHECK(!efs_lease_any(kv,ino,1),"BUSY cannot acquire lease");
    CHECK(efs_lease_guarded_probe_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0,&verdict)==0,"BUSY does not retire identity");
    CHECK(efs_txn_resolve(kv,&tx,parts.shard[0],EFS_TXN_ABORT)==EFS_OK,"release close ownership");
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"same reopen identity retries");
    q.id.seq=2;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK && efs_lease_any(kv,ino,1)==1,"old close cannot remove reopened lease");
    n=sizeof(value);CHECK(efs_kv_get(kv,key,len,value,&n)==EFS_OK && !memcmp(before,value,n),"old close does not recreate obligation");
    CHECK(efs_close_step_apply(kv,ino,before,EFS_CLOSE_STEP_RETIRE)==EFS_ERR_BUSY,"early retirement retains reopened lease");
    q.id.seq=4;q.ack=3;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"next close changes obligation");
    n=sizeof(value);CHECK(efs_kv_get(kv,key,len,value,&n)==EFS_OK && value[35]==4,"later close has new exact identity");
    CHECK(efs_close_step_apply(kv,ino,before,EFS_CLOSE_STEP_RETIRE)==EFS_ERR_STALE,"obsolete cleanup cannot retire later close");
    uint8_t obligation[EFS_KV_KEY_MAX],one=1;uint32_t obligation_len;
    uint32_t inode_shard=efs_kv_inode_shard(ino);
    CHECK(efs_kv_key_lock(inode_shard,ino,1,1,0,UINT64_MAX,1,1,uuid,1,obligation,&obligation_len)==EFS_OK &&
          efs_kv_put(kv,obligation,obligation_len,lockv,EFS_LOCK_VAL)==EFS_OK,"early retirement lock fixture");
    CHECK(efs_close_step_apply(kv,ino,value,EFS_CLOSE_STEP_RETIRE)==EFS_ERR_BUSY,"early retirement retains outstanding locks");
    CHECK(efs_close_step_apply(kv,ino,value,EFS_CLOSE_STEP_LOCKS)==EFS_OK,"identified lock phase");
    CHECK(efs_kv_key_append_rsv(inode_shard,ino,1,0,obligation,&obligation_len)==EFS_OK &&
          efs_kv_put(kv,obligation,obligation_len,&one,1)==EFS_OK,"early retirement append fixture");
    CHECK(efs_close_step_apply(kv,ino,value,EFS_CLOSE_STEP_RETIRE)==EFS_ERR_BUSY,"early retirement retains outstanding append rows");
    CHECK(efs_kv_del(kv,obligation,obligation_len)==EFS_OK,"clear owned append fixture");
    CHECK(efs_kv_key_append_cur(inode_shard,ino,1,obligation,&obligation_len)==EFS_OK &&
          efs_kv_put(kv,obligation,obligation_len,&one,1)==EFS_OK,"early retirement cursor fixture");
    CHECK(efs_close_step_apply(kv,ino,value,EFS_CLOSE_STEP_RETIRE)==EFS_ERR_BUSY,"early retirement retains append cursor");
    CHECK(efs_kv_del(kv,obligation,obligation_len)==EFS_OK,"clear owned cursor fixture");
    CHECK(efs_close_step_apply(kv,ino,value,EFS_CLOSE_STEP_RETIRE)==EFS_OK,"empty append/lock state retires exact obligation");
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"lost close reply remains known after cleanup");
    n=sizeof(value);CHECK(efs_kv_get(kv,key,len,value,&n)==EFS_ERR_NOT_FOUND,"known close replay cannot recreate retired obligation");
    q.id.seq=5;q.ack=3;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"reopen after cleanup");
    CHECK(efs_kv_put(kv,cleanup_lock,cleanup_len,lockv,EFS_LOCK_VAL)==EFS_OK,"later close cleanup debt");
    q.id.seq=6;q.ack=5;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"new close after cleanup");
    n=sizeof(value);CHECK(efs_kv_get(kv,key,len,value,&n)==EFS_OK && value[35]==6,"new obligation survives old identity retirement");
    q.id.seq=2;q.ack=1;
    CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_STALE,"retired close cannot resurrect old obligation");
    n=sizeof(value);CHECK(efs_kv_get(kv,key,len,value,&n)==EFS_OK && value[35]==6,"retired retry preserves later close");
    efs_kv_mem_free(kv);
}

/* Cold replay across 8+1 ownership pages; retirement retains epoch fencing. */
static void test_guarded_retire_cold(void)
{
    char dir[EFS_TEST_PATH];efs_test_path(dir,sizeof(dir),"efs-retire-cold-XXXXXX");
    CHECK(efs_test_mkdtemp(dir)!=NULL,"retire cold root");
    struct efs_kv_lsm_cfg cfg={0};
    uint8_t uuid[16];uuid_of(uuid,219);
    for(unsigned phase=0;phase<5;phase++) {
        pid_t pid=fork();CHECK(pid>=0,"retire cold fork");if(pid<0)break;
        if(!pid) {
            struct efs_kv *kv=efs_kv_lsm_open(dir,&cfg);
            if(!kv)_exit(2);
            if(!phase) {
                CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"retire cold init");
                CHECK(efs_session_create(kv,uuid,1)==EFS_OK &&
                      efs_session_register(kv,uuid,1,1)==EFS_OK &&
                      efs_session_establish(kv,1,uuid,1)==EFS_OK,"retire cold establish");
                for(unsigned i=0;i<9;i++) {
                    uint8_t key[EFS_KV_KEY_MAX],one=1;uint32_t len;
                    CHECK(efs_kv_key_lease(1,4097+(uint64_t)i*4096,1,uuid,1,key,&len)==EFS_OK &&
                          efs_kv_put(kv,key,len,&one,1)==EFS_OK,"retire cold old rows");
                }
                CHECK(efs_session_begin_fence(kv,uuid)==EFS_OK &&
                      efs_session_fence_local(kv,1,uuid,2)==EFS_OK &&
                      efs_session_ack_fence(kv,uuid,1)==EFS_OK &&
                      efs_session_finish_fence(kv,uuid)==EFS_OK,"retire cold barrier");
            } else if(phase<3) {
                CHECK(efs_lease_guarded_retire(kv,1,uuid,1)==EFS_ERR_BUSY,"cold retirement refuses residual ownership");
                struct efs_session_cleanup_key keys[EFS_SESSION_CLEANUP_MAX];uint32_t n=0;
                CHECK(efs_session_cleanup_select(kv,1,uuid,1,keys,&n)==EFS_OK &&
                      n==(phase==1?8:1),"cold bounded exact ownership page");
                CHECK(efs_session_cleanup_apply(kv,1,uuid,1,keys,n)==EFS_OK,"cold apply ownership page");
            } else {
                CHECK(efs_lease_guarded_retire(kv,1,uuid,1)==EFS_OK,"cold empty retirement replay");
                struct efs_opid_req q=guarded_request(uuid,1,0);
                CHECK(efs_lease_guarded_edge(kv,4097,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_FENCED,
                      "cold retired epoch cannot resurrect old lease");
            }
            efs_kv_lsm_close(kv);_exit(failures?1:0);
        }
        int status=0;CHECK(waitpid(pid,&status,0)==pid && WIFEXITED(status) &&
                           !WEXITSTATUS(status),"retire cold child result");
    }
    DIR *d=opendir(dir);CHECK(d!=NULL,"retire cold cleanup");
    if(d) {
        struct dirent *e;while((e=readdir(d))) {
            if(!strcmp(e->d_name,".") || !strcmp(e->d_name,".."))continue;
            char path[1024];snprintf(path,sizeof(path),"%s/%s",dir,e->d_name);
            CHECK(!unlink(path),"retire cold remove owned file");
        }
        closedir(d);CHECK(!rmdir(dir),"retire cold remove owned root");
    }
}

static void test_legacy_lease_prepared(void)
{
 struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16];efs_ino_t ino=0;
 CHECK(kv!=NULL,"legacy prepared KV");if(!kv)return;
 guarded_session_init(kv,uuid);
 CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"legacy-prepared",&ino)==EFS_OK,"legacy prepared file");
 CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_OK,"legacy prepared initial owner");
 uint32_t shard=efs_kv_inode_shard(ino),kl;uint8_t key[EFS_KV_KEY_MAX],one=1;
 CHECK(efs_kv_key_lease(shard,ino,1,uuid,1,key,&kl)==EFS_OK,"legacy prepared key");
 struct efs_txid tx={{188}};struct efs_txn_parts parts={.n=1,.shard={shard}};
 CHECK(efs_txn_prepare_excl_value(kv,&tx,&parts,key,kl,&one,1,EFS_TXN_PUT,&one,1)==EFS_OK,"legacy lease prepared owner");
 CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_ERR_BUSY,"legacy OPEN cannot bypass prepared lease");
 CHECK(efs_lease_close(kv,ino,1,uuid,1)==EFS_ERR_BUSY && efs_lease_any(kv,ino,1)==1,"legacy CLOSE preserves prepared lease");
 struct efs_opid_req edge=guarded_request(uuid,1,0);
 CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&edge,EFS_LEASE_EDGE_OPEN,0)==EFS_ERR_BUSY,"guarded OPEN cannot bypass prepared pending lease");
 edge.id.seq=2;
 CHECK(efs_lease_guarded_edge_deferred(kv,ino,1,&edge,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_BUSY,"guarded CLOSE cannot bypass prepared pending lease");
 int verdict=0;
 CHECK(efs_lease_guarded_probe_deferred(kv,ino,1,&edge,EFS_LEASE_EDGE_CLOSE,0,&verdict)==0,"blocked pending lease never records false CLOSE success");
 CHECK(efs_txn_resolve(kv,&tx,shard,EFS_TXN_ABORT)==EFS_OK,"legacy prepared lease abort");
 CHECK(efs_lease_close(kv,ino,1,uuid,1)==EFS_OK,"legacy close after resolution");
 efs_kv_mem_free(kv);
}
/* K5 (W134): the apply refuses every unregistered, unknown or fenced
 * identity. There is no absent-row compatibility path. */
static void test_accept_refusals(void)
{
 struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16]={173},zero[16]={0},other[16]={174};efs_ino_t ino=0;
 CHECK(kv!=NULL,"refusal KV");if(!kv)return;
 CHECK(efs_meta_apply_init(kv,1)==EFS_OK,"refusal root");
 CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"refusal",&ino)==EFS_OK,"refusal file");
 uint32_t shard=efs_kv_inode_shard(ino);
 CHECK(efs_session_accept(kv,shard,zero,1)==EFS_ERR_UNREGISTERED,"no identity (zero uuid) is unregistered");
 CHECK(efs_session_accept(kv,shard,uuid,0)==EFS_ERR_UNREGISTERED,"epoch 0 is unregistered");
 CHECK(efs_session_accept(kv,shard,uuid,1)==EFS_ERR_UNREGISTERED,"unknown uuid is unregistered");
 CHECK(efs_lease_open(kv,ino,1,zero,1)==EFS_ERR_UNREGISTERED && efs_lease_any(kv,ino,1)==0,"OPEN without identity refused at apply");
 CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_ERR_UNREGISTERED && efs_lease_any(kv,ino,1)==0,"OPEN of an unknown session refused at apply");
 struct efs_opid id={0};memcpy(id.client_uuid,uuid,16);id.session_epoch=1;id.seq=1;
 struct efs_opid_reply rep;
 CHECK(efs_meta_apply_opid_probe(kv,shard,&id,&rep)==EFS_ERR_UNREGISTERED,"receipt probe of an unknown session refused");
 CHECK(efs_session_create(kv,uuid,1)==EFS_OK,"owner creates session");
 CHECK(efs_session_accept(kv,shard,uuid,1)==EFS_ERR_UNREGISTERED,"created but not established is unregistered");
 CHECK(efs_session_register_establish(kv,uuid,1,shard)==EFS_OK,"register and establish the shard");
 CHECK(efs_session_accept(kv,shard,uuid,1)==EFS_OK,"established epoch accepted");
 CHECK(efs_session_accept(kv,shard,other,1)==EFS_ERR_UNREGISTERED,"another uuid stays unregistered");
 CHECK(efs_session_accept(kv,shard,uuid,2)==EFS_ERR_UNREGISTERED,"newer epoch needs its own establishment");
 CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_OK,"registered OPEN");
 CHECK(efs_lease_close(kv,ino,1,uuid,1)==EFS_OK,"registered CLOSE");
 CHECK(efs_session_fence_local(kv,shard,uuid,2)==EFS_OK,"durable reject floor");
 CHECK(efs_session_accept(kv,shard,uuid,1)==EFS_ERR_FENCED,"stale epoch is fenced");
 CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_ERR_FENCED && efs_lease_any(kv,ino,1)==0,"fenced OPEN cannot resurrect revoked ownership");
 CHECK(efs_meta_apply_opid_probe(kv,shard,&id,&rep)==EFS_ERR_FENCED,"fenced receipt probe refused");
 CHECK(efs_session_establish(kv,shard,uuid,2)==EFS_OK,"new epoch established");
 CHECK(efs_session_accept(kv,shard,uuid,2)==EFS_OK && efs_session_accept(kv,shard,uuid,1)==EFS_ERR_FENCED,"only the new epoch is accepted");
 uint8_t key[EFS_KV_KEY_MAX],bad=0;uint32_t kl;
 CHECK(efs_kv_key_sess_local(shard,uuid,key,&kl)==EFS_OK,"floor key");
 CHECK(efs_kv_put(kv,key,kl,&bad,1)==EFS_OK,"malformed floor");
 CHECK(efs_lease_open(kv,ino,1,uuid,2)==EFS_ERR_PROTO && efs_lease_any(kv,ino,1)==0,"malformed authority fails closed");
 efs_kv_mem_free(kv);
}
static void test_legacy_sequenced_handoff(void)
{
 struct efs_kv *kv=efs_kv_mem_create();uint8_t uuid[16];uuid_of(uuid,237);
 CHECK(kv!=NULL,"handoff KV");if(!kv)return;
 CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"handoff init");
 efs_ino_t ino=0;CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"handoff",&ino)==EFS_OK,"handoff inode");
 uint32_t shard=efs_kv_inode_shard(ino);
 CHECK(efs_session_establish(kv,shard,uuid,1)==EFS_OK,"handoff establish");
 struct efs_opid_req q={0};memcpy(q.id.client_uuid,uuid,16);q.id.session_epoch=1;q.id.seq=1;
 CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"handoff sequenced OPEN");
 uint8_t key[EFS_KV_KEY_MAX],before[18],after[18];uint32_t kl=0,n=sizeof(before);
 CHECK(efs_kv_key_lease(shard,ino,1,uuid,1,key,&kl)==EFS_OK&&efs_kv_get(kv,key,kl,before,&n)==EFS_OK&&n==18,"handoff saved owner");
 CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_OK,"legacy observes existing normal owner");
 CHECK(efs_lease_close(kv,ino,1,uuid,1)==EFS_ERR_STALE,"legacy CLOSE cannot erase sequenced owner");
 CHECK(efs_lease_pending_close(kv,ino,1,uuid,1,1,1)==EFS_ERR_STALE,"legacy pending cleanup cannot erase sequenced owner");
 n=sizeof(after);CHECK(efs_kv_get(kv,key,kl,after,&n)==EFS_OK&&n==18&&!memcmp(before,after,n),"handoff sequence bytes preserved");
 q.id.seq=2;q.ack=1;
 CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"handoff exact CLOSE");
 CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_ERR_STALE,"legacy OPEN cannot resurrect closed sequenced owner");
 CHECK(efs_lease_close(kv,ino,1,uuid,1)==EFS_ERR_STALE&&!efs_lease_any(kv,ino,1),"legacy CLOSE cannot erase replay tombstone");
 uint8_t pending[EFS_LEASE_PENDING_VALUE_LEN];
 CHECK(efs_lease_pending_value(3,pending)==EFS_OK&&efs_kv_put(kv,key,kl,pending,sizeof(pending))==EFS_OK,"handoff pending fixture");
 q.id.seq=4;q.ack=2;
 CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_OPEN,0)==EFS_OK,"sequenced normal owner preserves pending token");
 n=sizeof(before);CHECK(efs_kv_get(kv,key,kl,before,&n)==EFS_OK&&n==18,"handoff saved pending owner");
 CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_OK,"legacy observes pending plus normal owner");
 CHECK(efs_lease_pending_close(kv,ino,1,uuid,1,3,0)==EFS_ERR_STALE,"legacy matching token cannot downgrade sequenced pending owner");
 n=sizeof(after);CHECK(efs_kv_get(kv,key,kl,after,&n)==EFS_OK&&n==18&&!memcmp(before,after,n),"handoff pending bytes preserved");
 q.id.seq=5;q.ack=4;
 CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE|EFS_LEASE_EDGE_CLEAR_PENDING,3)==EFS_OK&&!efs_lease_any(kv,ino,1),"sequenced matching token clears both owners");
 /* Strict format checks fail closed, including empty and short values. */
 for(unsigned len=0;len<18;len++) {
   memset(after,0,sizeof(after));after[0]=3;after[1]=1;after[9]=1;
   CHECK(efs_kv_put(kv,key,kl,after,len)==EFS_OK,"handoff malformed fixture");
   CHECK(efs_lease_open(kv,ino,1,uuid,1)==EFS_ERR_PROTO,"handoff truncation refuses grant");
 }
 memset(after,0,sizeof(after));after[0]=3;after[1]=1;
 CHECK(efs_kv_put(kv,key,kl,after,18)==EFS_OK&&efs_lease_open(kv,ino,1,uuid,1)==EFS_ERR_PROTO,"handoff zero sequence rejected");
 efs_kv_mem_free(kv);
}
static void test_epoch_bound_finish(void)
{
    struct efs_kv *kv=efs_kv_mem_create();CHECK(kv,"epoch finish kv");
    uint8_t uuid[16]={0x71};struct efs_session_rec row;
    CHECK(efs_session_create(kv,uuid,1)==EFS_OK,"epoch finish session");
    CHECK(efs_session_register(kv,uuid,1,0)==EFS_OK,"epoch ACK participant");
    CHECK(efs_session_begin_fence(kv,uuid)==EFS_OK,"epoch two begins");
    CHECK(efs_session_ack_fence_word(kv,uuid,3,0,1)==EFS_ERR_STALE,"future ACK refused");
    CHECK(efs_session_ack_fence_word(kv,uuid,2,0,1)==EFS_OK,"exact epoch ACK");
    CHECK(efs_session_finish_fence_epoch(kv,uuid,3)==EFS_ERR_STALE,"future finish refused");
    CHECK(efs_session_finish_fence_epoch(kv,uuid,2)==EFS_OK,"exact epoch finishes");
    CHECK(efs_session_finish_fence_epoch(kv,uuid,2)==EFS_OK,"exact epoch retry idempotent");
    CHECK(efs_session_ack_fence_word(kv,uuid,2,0,1)==EFS_OK,"finished exact epoch ACK retry");
    CHECK(efs_session_begin_fence(kv,uuid)==EFS_OK,"next epoch begins");
    CHECK(efs_session_ack_fence_word(kv,uuid,2,0,1)==EFS_ERR_STALE,"delayed ACK cannot acknowledge later barrier");
    CHECK(efs_session_get(kv,uuid,&row)==EFS_OK && !row.acked[0],"delayed ACK leaves bitmap clear");
    CHECK(efs_session_finish_fence_epoch(kv,uuid,2)==EFS_ERR_STALE,"delayed finish cannot complete later barrier");
    CHECK(efs_session_get(kv,uuid,&row)==EFS_OK && row.epoch==3 && row.state==EFS_SESSION_FENCING,"later barrier remains fencing");
    CHECK(efs_session_finish_fence_epoch(kv,uuid,3)==EFS_ERR_BUSY,"later barrier still needs fresh ACK");
    CHECK(efs_session_ack_fence_word(kv,uuid,3,0,1)==EFS_OK,"later exact ACK");
    CHECK(efs_session_finish_fence_epoch(kv,uuid,3)==EFS_OK,"later exact epoch completes");
    efs_kv_mem_free(kv);
}

/* Case filter: with no argument every case runs; otherwise a case runs when
 * some argument is a substring of its name.  --list prints the case names and
 * exits 0; an argument that matches no case exits 2, so a misspelling is not
 * a silent pass. */
static int g_argc, g_list;
static char **g_argv;
static char *g_used;

static void run_init(int argc, char **argv)
{
    g_argc = argc;
    g_argv = argv;
    g_list = argc == 2 && !strcmp(argv[1], "--list");
    g_used = calloc((size_t)argc, 1);
    if (!g_used)
        abort();
}

static int run_case(const char *name)
{
    int hit = g_argc == 1;

    if (g_list) {
        puts(name);
        return 0;
    }
    for (int i = 1; i < g_argc; i++)
        if (strstr(name, g_argv[i]))
            hit = g_used[i] = 1;
    return hit;
}
#define RUN(fn) do { if (run_case(#fn)) fn(); } while (0)

static int run_unmatched(void)
{
    int bad = 0;

    for (int i = 1; i < g_argc && !g_list; i++)
        if (!g_used[i]) {
            fprintf(stderr, "%s: no case matches '%s' (see --list)\n", g_argv[0], g_argv[i]);
            bad = 1;
        }
    return bad;
}

/* K150 characterisation (current behaviour, not a fix): a session's receipt
 * windows (OPID, WAIT, LEASE_EDGE) are one row per touched inode shard each.
 * Acknowledging every op-id never removes a row; only the revoke fence does
 * (clean unmount runs it: efs_client_session_end -> efs_session_revoke). */
struct win_count {unsigned rows[3],bytes[3];};
static int count_windows(void *ctx,const uint8_t *key,uint32_t klen,const uint8_t *val,uint32_t vlen)
{
    struct win_count *c=ctx;(void)val;
    int i=key[2]==EFS_KV_KIND_OPID?0:key[2]==EFS_KV_KIND_WAIT_WINDOW?1:key[2]==EFS_KV_KIND_LEASE_EDGE?2:-1;
    if(i>=0&&klen>=3+EFS_OPID_UUID_LEN){c->rows[i]++;c->bytes[i]+=vlen;}
    return 0;
}
static struct win_count windows_of(struct efs_kv *kv)
{
    struct win_count c={{0},{0}};uint8_t none=0;
    CHECK(efs_kv_scan_prefix(kv,&none,0,count_windows,&c)==EFS_OK,"window scan");
    return c;
}
static void put_receipt(struct efs_kv *kv,uint32_t shard,const uint8_t *uuid,int wait,uint64_t seq,uint64_t ack)
{
    uint8_t key[EFS_KV_KEY_MAX],cur[EFS_OPID_VAL_MAX],out[EFS_OPID_VAL_MAX];uint32_t kl=0,cn=sizeof(cur),on=sizeof(out);
    struct efs_opid_req q={0};struct efs_opid_reply rep={.seq=seq,.rc=EFS_OK};
    memcpy(q.id.client_uuid,uuid,EFS_OPID_UUID_LEN);q.id.session_epoch=1;q.id.seq=seq;q.ack=ack;
    int rc=wait?efs_kv_key_wait_window(shard,uuid,1,key,&kl):efs_kv_key_opid(shard,uuid,1,key,&kl);
    if(!rc){rc=efs_kv_get(kv,key,kl,cur,&cn);if(rc==EFS_ERR_NOT_FOUND){cn=0;rc=EFS_OK;}}
    if(!rc)rc=efs_opid_fold(cn?cur:NULL,cn,uuid,1,&q,&rep,out,&on);
    if(!rc)rc=efs_kv_put(kv,key,kl,out,on);
    CHECK(rc==EFS_OK,"K150 receipt fold");
}
/* C7 invariant for OPID and WAIT rows: no window holds a reply at or below the acknowledgement floor of its
 * session epoch on its shard (a covered put is dropped, a collect only deletes whole windows). */
struct win_inv {struct efs_kv *kv;unsigned rows,bad;};
static int inv_cb(void *ctx,const uint8_t *key,uint32_t klen,const uint8_t *val,uint32_t vlen)
{
    struct win_inv *c=ctx;int wait=key[2]==EFS_KV_KIND_WAIT_WINDOW;struct efs_opid_window w;uint64_t f=0;
    if((key[2]!=EFS_KV_KIND_OPID&&!wait)||klen<3+EFS_OPID_UUID_LEN+4)return 0;
    c->rows++;
    if(efs_opid_window_unpack(&w,val,vlen)){c->bad++;return 0;}
    uint32_t shard=(uint32_t)key[0]<<8|key[1];
    if(efs_session_floor(c->kv,shard,w.client_uuid,w.session_epoch,wait?EFS_FLOOR_WAIT:EFS_FLOOR_OP,&f)){c->bad++;return 0;}
    for(int i=0;i<w.ncache;i++)if(w.cache[i].seq<=f)c->bad++;
    return 0;
}
static void check_window_floors(struct efs_kv *kv,const char *when)
{
    struct win_inv c={kv,0,0};uint8_t none=0;
    CHECK(efs_kv_scan_prefix(kv,&none,0,inv_cb,&c)==EFS_OK,"invariant scan");
    if(c.bad)fprintf(stderr,"K150 invariant broken after %s: %u of %u windows\n",when,c.bad,c.rows);
    CHECK(!c.bad,"no OPID/WAIT window holds a reply at or below its floor");
}
static void test_k150_window_growth(void)
{
    enum {N=8,FIRST=100,LOCKONLY=200};
    struct efs_kv *kv=efs_kv_mem_create();uint8_t u[EFS_OPID_UUID_LEN],dead[EFS_OPID_UUID_LEN];
    struct win_count c;efs_ino_t ino=0;
    uuid_of(u,150);uuid_of(dead,151);CHECK(kv!=NULL,"kv");if(!kv)return;
    CHECK(!efs_session_create(kv,u,1)&&!efs_session_create(kv,dead,1),"sessions");
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"init");
    CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0600,"k150",&ino)==EFS_OK,"file");
    uint32_t ish=efs_kv_inode_shard(ino);
    for(uint32_t i=0;i<N;i++){
        CHECK(!efs_session_register_establish(kv,u,1,FIRST+i),"establish");
        CHECK(!efs_session_register_establish(kv,dead,1,FIRST+i),"establish dead");
        put_receipt(kv,FIRST+i,u,0,1+i,0);put_receipt(kv,FIRST+i,dead,0,1+i,0);
        put_receipt(kv,FIRST+i,u,1,1+i,0);
        c=windows_of(kv);
        CHECK(c.rows[0]==2*(i+1)&&c.rows[1]==i+1,"rows grow with every touched shard");
    }
    /* a shard where the session only locked: WAIT window only */
    CHECK(!efs_session_register_establish(kv,u,1,LOCKONLY),"lock-only establish");
    put_receipt(kv,LOCKONLY,u,1,20,0);
    CHECK(!efs_session_register_establish(kv,u,1,ish),"edge shard establish");
    struct efs_opid_req q={0};memcpy(q.id.client_uuid,u,16);q.id.session_epoch=1;q.id.seq=50;
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"edge window");
    c=windows_of(kv);
    CHECK(c.rows[0]==2*N&&c.rows[1]==N+1&&c.rows[2]==1,"one row per kind per shard: OPID,WAIT,EDGE");
    CHECK(c.bytes[2]==13+60,"one-entry edge window is 73 bytes");
    CHECK(c.bytes[0]==2*N*(41+28)&&c.bytes[1]==(N+1)*(41+28),"one-entry window is 69 bytes");
    /* acknowledging every op-id never shrinks the row count */
    for(uint32_t i=0;i<N;i++){put_receipt(kv,FIRST+i,u,0,1000+i,999);put_receipt(kv,FIRST+i,u,1,1000+i,999);}
    struct win_count d=windows_of(kv);
    CHECK(d.rows[0]==c.rows[0]&&d.rows[1]==c.rows[1],"acking alone removes no window (the collect does)");
    /* The first receipt is already present. Fill the rest, then try one too many. */
    for(uint64_t s=1001;s<=1000+EFS_OPID_REPLY_CACHE;s++){
        uint8_t key[EFS_KV_KEY_MAX],cur[EFS_OPID_VAL_MAX],out[EFS_OPID_VAL_MAX];uint32_t kl=0,cn=sizeof(cur),on=sizeof(out);
        struct efs_opid_req r={0};struct efs_opid_reply rep={.seq=s};
        memcpy(r.id.client_uuid,u,16);r.id.session_epoch=1;r.id.seq=s;r.ack=999;
        CHECK(!efs_kv_key_opid(FIRST,u,1,key,&kl)&&!efs_kv_get(kv,key,kl,cur,&cn),"cur");
        int rc=efs_opid_fold(cur,cn,u,1,&r,&rep,out,&on);
        if(s < 1000 + EFS_OPID_REPLY_CACHE)
            CHECK(rc == EFS_OK && !efs_kv_put(kv,key,kl,out,on),"all in-window receipts fit");
        else
            CHECK(rc == EFS_ERR_NOMEM && cn == EFS_OPID_VAL_MAX,"full window refuses");
    }
    d=windows_of(kv);
    CHECK(d.bytes[0]<=2*N*(uint32_t)EFS_OPID_VAL_MAX,"OPID bytes bounded");
    /* K150: the collect with the client's ack removes every window of the live session on every shard,
     * touched or lock-only, and leaves the never-collected session alone; the one row left per shard is
     * the 28-byte local row. */
    struct win_count before=windows_of(kv);
    uint32_t cshards[N+2];for(uint32_t i=0;i<N;i++)cshards[i]=FIRST+i;cshards[N]=LOCKONLY;cshards[N+1]=ish;
    for(unsigned i=0;i<N+2;i++){int sk=7;CHECK(efs_session_collect(kv,cshards[i],u,1,5000,5000,&sk)==EFS_OK&&!sk,"collect");}
    c=windows_of(kv);
    printf("k150-measure: shards=%u before: OPID rows=%u bytes=%u WAIT rows=%u bytes=%u EDGE rows=%u bytes=%u | after: OPID rows=%u bytes=%u WAIT rows=%u bytes=%u EDGE rows=%u bytes=%u (the never-collected session keeps %u OPID rows)\n",
           N+2,before.rows[0],before.bytes[0],before.rows[1],before.bytes[1],before.rows[2],before.bytes[2],
           c.rows[0],c.bytes[0],c.rows[1],c.bytes[1],c.rows[2],c.bytes[2],(unsigned)N);
    CHECK(c.rows[0]==N&&c.rows[1]==0&&c.rows[2]==0,"K150: after the collect only the never-collected session keeps windows");
    CHECK(c.bytes[0]<before.bytes[0],"K150: bytes of the live session's OPID windows gone");
    for(unsigned i=0;i<N+2;i++){
        uint8_t k[EFS_KV_KEY_MAX],v[64];uint32_t kl=0,vl=sizeof(v);
        CHECK(!efs_kv_key_sess_local(cshards[i],u,k,&kl)&&!efs_kv_get(kv,k,kl,v,&vl)&&vl==EFS_SESS_LOCAL_VAL,"local row stays, 28 bytes");
        uint64_t f=0;CHECK(!efs_session_floor(kv,cshards[i],u,1,EFS_FLOOR_OP,&f),"floor read");
        CHECK(i==N||i==N+1||f>=5000?1:0,"floor raised");
    }
    /* clean unmount = revoke: BEGIN, FENCE_LOC + ACK every touched shard, FINISH */
    CHECK(!efs_session_begin_fence(kv,u),"begin");
    for(uint32_t i=0;i<N;i++)CHECK(!efs_session_fence_local(kv,FIRST+i,u,2)&&!efs_session_ack_fence(kv,u,FIRST+i),"fence shard");
    CHECK(!efs_session_fence_local(kv,LOCKONLY,u,2)&&!efs_session_ack_fence(kv,u,LOCKONLY),"fence lock-only shard");
    CHECK(!efs_session_fence_local(kv,ish,u,2)&&!efs_session_ack_fence(kv,u,ish),"fence edge shard");
    CHECK(!efs_session_finish_fence_epoch(kv,u,2),"finish");
    c=windows_of(kv);
    CHECK(c.rows[0]==N&&c.rows[1]==0&&c.rows[2]==0,"fence removes every window of the fenced session, lock-only shards included");
    efs_kv_mem_free(kv);
}


/* ---- K150 floor: replay, collect rules, row format --------------------- */
static void k150_est(struct efs_kv *kv,const uint8_t *u,uint32_t epoch,uint32_t shard)
{
    CHECK(!efs_session_register_establish(kv,u,epoch,shard),"establish");
}
static struct efs_opid k150_id(const uint8_t *u,uint32_t epoch,uint64_t seq)
{struct efs_opid i={0};memcpy(i.client_uuid,u,16);i.session_epoch=epoch;i.seq=seq;return i;}

static void test_k150_floor_replay(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t u[16];uuid_of(u,160);
    struct efs_opid_reply r;struct efs_opid id5=k150_id(u,1,5),id6=k150_id(u,1,6);
    CHECK(kv&&!efs_session_create(kv,u,1),"session");if(!kv)return;
    k150_est(kv,u,1,300);
    put_receipt(kv,300,u,0,5,0);put_receipt(kv,300,u,1,5,0);
    CHECK(efs_meta_apply_opid_probe(kv,300,&id5,&r)==1&&r.rc==EFS_OK,"recorded receipt answers from the window");
    int sk=9;
    /* a receipt above the ack keeps its window: skip, floor unchanged */
    CHECK(efs_session_collect(kv,300,u,1,4,4,&sk)==EFS_OK&&sk==1,"receipt above the ack: skipped");
    struct win_count c=windows_of(kv);CHECK(c.rows[0]==1&&c.rows[1]==1,"window kept");
    uint64_t f=1;CHECK(!efs_session_floor(kv,300,u,1,EFS_FLOOR_OP,&f)&&f==0,"floor unchanged");
    /* the collect at the ack: gone, floor up, replay answered as acknowledged, never as new */
    CHECK(efs_session_collect(kv,300,u,1,5,5,&sk)==EFS_OK&&!sk,"collect");
    c=windows_of(kv);CHECK(c.rows[0]==0&&c.rows[1]==0,"windows collected");
    CHECK(!efs_session_floor(kv,300,u,1,EFS_FLOOR_OP,&f)&&f==5,"floor 5");
    CHECK(efs_meta_apply_opid_probe(kv,300,&id5,&r)==1&&r.rc==EFS_ERR_STALE&&!r.ino,"replay of 5: acknowledged, STALE, no effect");
    CHECK(efs_meta_apply_opid_probe_wait(kv,300,&id5,&r)==1&&r.rc==EFS_ERR_STALE,"WAIT replay of 5: STALE");
    CHECK(efs_meta_apply_opid_probe(kv,300,&id6,&r)==0,"seq 6 above the floor is new");
    /* a late COLLECT with a lower ack does not lower the floor */
    put_receipt(kv,300,u,0,7,6);
    CHECK(efs_session_collect(kv,300,u,1,3,3,&sk)==EFS_OK,"late collect");
    CHECK(!efs_session_floor(kv,300,u,1,EFS_FLOOR_OP,&f)&&f==5,"floor never decreases");
    CHECK(efs_meta_apply_opid_probe(kv,300,&id5,&r)==1,"still covered");
    /* the stored window (receipt 7, watermark 6) meets a collect at 7 and the floor takes max(ack, watermark) */
    CHECK(efs_session_collect(kv,300,u,1,7,0,&sk)==EFS_OK&&!sk,"collect 7");
    CHECK(!efs_session_floor(kv,300,u,1,EFS_FLOOR_OP,&f)&&f==7,"floor 7");
    /* opid_item records nothing for a covered seq and records a seq above the floor */
    {uint8_t k[EFS_KV_KEY_MAX],v[EFS_OPID_VAL_MAX];struct efs_kv_item it;struct efs_opid_req oq={0};
     struct efs_opid_reply orp={.rc=EFS_OK};oq.id=id5;
     CHECK(opid_item(kv,300,&oq,&orp,k,v,&it)==0,"covered seq: no receipt item");
     oq.id=k150_id(u,1,8);CHECK(opid_item(kv,300,&oq,&orp,k,v,&it)==1,"seq above the floor: recorded");}
    /* a collect of a lower ack that still finds a collectable window never lowers the floor */
    put_receipt(kv,300,u,0,4,0);
    CHECK(efs_session_collect(kv,300,u,1,4,0,&sk)==EFS_OK&&!sk,"collect at a lower ack");
    CHECK(!efs_session_floor(kv,300,u,1,EFS_FLOOR_OP,&f)&&f==7,"floor still 7");
    /* an epoch-2 window of a shard that only established epoch 1 survives a collect for epoch 2 */
    {uint8_t k[EFS_KV_KEY_MAX],cur[EFS_OPID_VAL_MAX],out[EFS_OPID_VAL_MAX];uint32_t kl=0,on=sizeof(out);
     struct efs_opid_req wq={0};struct efs_opid_reply wr={.seq=3,.rc=EFS_OK};
     memcpy(wq.id.client_uuid,u,16);wq.id.session_epoch=2;wq.id.seq=3;
     CHECK(!efs_kv_key_opid(300,u,2,k,&kl)&&!efs_opid_fold(NULL,0,u,2,&wq,&wr,out,&on)&&!efs_kv_put(kv,k,kl,out,on),"plant epoch 2 window");(void)cur;
     struct win_count w0=windows_of(kv);
     CHECK(efs_session_collect(kv,300,u,2,99,0,&sk)==EFS_OK,"collect of the unestablished epoch");
     struct win_count w1=windows_of(kv);CHECK(w1.rows[0]==w0.rows[0],"epoch 2 window kept by a collect the shard never established");}
    /* an id of another epoch is not covered by epoch 1's floor, and a collect for an epoch the
     * shard has not established changes nothing */
    struct efs_opid n1=k150_id(u,2,1);
    CHECK(efs_meta_apply_opid_probe(kv,300,&n1,&r)!=1||r.rc!=EFS_ERR_STALE,"epoch 2 seq 1 is not covered by the epoch 1 floor");
    CHECK(efs_session_collect(kv,300,u,2,99,99,&sk)==EFS_OK,"unestablished epoch: accepted, does nothing");
    CHECK(!efs_session_floor(kv,300,u,1,EFS_FLOOR_OP,&f)&&f==7,"floor of epoch 1 untouched");
    check_window_floors(kv,"floor replay");
    efs_kv_mem_free(kv);
}

/* K150 review: the floor takes the larger of the ack and the window's watermark (C1), and a floor of
 * another epoch is never carried into the epoch collected (C3). */
static void test_k150_collect_bounds(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t u[16];uuid_of(u,162);
    CHECK(kv&&!efs_session_create(kv,u,1),"session");if(!kv)return;
    k150_est(kv,u,1,320);
    uint64_t f=0;int sk=0;
    /* a window whose watermark (12) is above the ack of the collect (5) and holds no reply: planted, since the
     * folds of the apply always leave the newest reply cached */
    {uint8_t k[EFS_KV_KEY_MAX],pv[EFS_OPID_VAL_MAX];uint32_t kl=0,pn=sizeof(pv);struct efs_opid_window w;
     efs_opid_window_init(&w,u,1);w.highest_contiguous_seq=12;
     CHECK(!efs_kv_key_opid(320,u,1,k,&kl)&&!efs_opid_window_pack(&w,pv,&pn)&&!efs_kv_put(kv,k,kl,pv,pn),"plant a window with watermark 12");}
    CHECK(efs_session_collect(kv,320,u,1,5,0,&sk)==EFS_OK&&!sk,"collect at an ack below the watermark");
    CHECK(!efs_session_floor(kv,320,u,1,EFS_FLOOR_OP,&f)&&f==12,"floor is the watermark 12, not the ack 5");
    struct efs_opid id9=k150_id(u,1,9);struct efs_opid_reply r;
    CHECK(efs_meta_apply_opid_probe(kv,320,&id9,&r)==1&&r.rc==EFS_ERR_STALE,"seq 9 below the watermark: STALE");
    /* epoch 2 on the same shard: the epoch-1 floor does not carry over */
    CHECK(!efs_session_establish(kv,320,u,2),"establish epoch 2");
    {uint8_t k[EFS_KV_KEY_MAX],out[EFS_OPID_VAL_MAX];uint32_t kl=0,on=sizeof(out);
     struct efs_opid_req wq={0};struct efs_opid_reply wr={.seq=4,.rc=EFS_OK};
     memcpy(wq.id.client_uuid,u,16);wq.id.session_epoch=2;wq.id.seq=4;
     CHECK(!efs_kv_key_opid(320,u,2,k,&kl)&&!efs_opid_fold(NULL,0,u,2,&wq,&wr,out,&on)&&!efs_kv_put(kv,k,kl,out,on),"epoch 2 window");}
    CHECK(efs_session_collect(kv,320,u,2,4,0,&sk)==EFS_OK&&!sk,"collect epoch 2");
    CHECK(!efs_session_floor(kv,320,u,2,EFS_FLOOR_OP,&f)&&f==4,"epoch 2 floor is 4, not the epoch 1 floor 12");
    check_window_floors(kv,"collect bounds");
    efs_kv_mem_free(kv);
}

/* A snapshot of the group carries the floor (a row of the group) and the windows with it: a replica that
 * installs it answers a covered replay STALE, and the collected window stays gone. */
static void test_k150_snapshot(void)
{
    struct efs_kv *kv=efs_kv_mem_create(),*kv2=efs_kv_mem_create();uint8_t u[16];uuid_of(u,163);
    uint8_t *blob=NULL;uint32_t blen=0;uint64_t f=0;struct efs_opid_reply r;int sk=0;
    CHECK(kv&&kv2&&!efs_session_create(kv,u,1),"session");if(!kv||!kv2)return;
    k150_est(kv,u,1,330);
    put_receipt(kv,330,u,0,5,0);put_receipt(kv,330,u,1,4,0);put_receipt(kv,332,u,0,9,0);
    CHECK(!efs_session_establish(kv,332,u,1),"establish 332");
    CHECK(!efs_session_collect(kv,330,u,1,5,5,&sk)&&!sk,"collect 330");
    uint8_t g=efs_raft_shard_group(330);
    CHECK(efs_raft_shard_group(332)==g,"332 is in the same group");
    CHECK(!efs_kv_group_export(kv,g,1u<<20,&blob,&blen)&&blob&&blen,"export the group");
    CHECK(!efs_kv_group_import(kv2,g,blob,blen),"install on a replica");
    struct efs_opid id5=k150_id(u,1,5),id9=k150_id(u,1,9);
    CHECK(!efs_session_floor(kv2,330,u,1,EFS_FLOOR_OP,&f)&&f==5,"installed floor 5");
    CHECK(efs_meta_apply_opid_probe(kv2,330,&id5,&r)==1&&r.rc==EFS_ERR_STALE,"replay at the floor: STALE on the replica");
    CHECK(efs_meta_apply_opid_probe(kv2,332,&id9,&r)==1&&r.rc==EFS_OK,"an uncollected window arrives with the snapshot");
    struct win_count c=windows_of(kv2);CHECK(c.rows[0]==1&&c.rows[1]==0,"collected windows are not resurrected");
    check_window_floors(kv2,"snapshot install");
    free(blob);efs_kv_mem_free(kv);efs_kv_mem_free(kv2);
}

/* every writer of the row: 28 bytes, floors set; any other length is refused (fail closed) */
static void test_k150_row_format(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t u[16];uuid_of(u,161);
    uint8_t k[EFS_KV_KEY_MAX],v[64];uint32_t kl=0,vl=sizeof(v);
    CHECK(kv&&!efs_session_create(kv,u,1),"session");if(!kv)return;
    CHECK(!efs_session_register_establish(kv,u,1,310),"register_establish");
    CHECK(!efs_kv_key_sess_local(310,u,k,&kl)&&!efs_kv_get(kv,k,kl,v,&vl)&&vl==EFS_SESS_LOCAL_VAL,"register_establish: 28 bytes");
    for(unsigned i=8;i<EFS_SESS_LOCAL_VAL;i++)CHECK(v[i]==0,"register_establish: floors zero");
    put_receipt(kv,310,u,0,3,0);int sk;
    CHECK(!efs_session_collect(kv,310,u,1,3,0,&sk),"collect");
    vl=sizeof(v);CHECK(!efs_kv_get(kv,k,kl,v,&vl)&&vl==EFS_SESS_LOCAL_VAL&&v[8]==0&&v[11]==1&&v[19]==3,"collect: floor_epoch 1, floor_op 3");
    uint8_t before[EFS_SESS_LOCAL_VAL];memcpy(before,v,sizeof(before));
    CHECK(!efs_session_establish(kv,310,u,1),"same-epoch establish");
    vl=sizeof(v);CHECK(!efs_kv_get(kv,k,kl,v,&vl)&&!memcmp(v,before,sizeof(before)),"same-epoch establish keeps the floors");
    CHECK(!efs_session_register_establish(kv,u,1,310),"same-epoch register_establish");
    vl=sizeof(v);CHECK(!efs_kv_get(kv,k,kl,v,&vl)&&!memcmp(v,before,sizeof(before)),"same-epoch register_establish keeps the floors");
    /* an old 8-byte row is refused, never read as floor 0 */
    uint8_t old[8]={0,0,0,1,0,0,0,0};
    CHECK(!efs_kv_put(kv,k,kl,old,sizeof(old)),"plant old row");
    CHECK(efs_session_accept(kv,310,u,1)==EFS_ERR_PROTO,"8-byte row: PROTO");
    uint8_t longer[EFS_SESS_LOCAL_VAL+1]={0};
    CHECK(!efs_kv_put(kv,k,kl,longer,sizeof(longer)),"plant long row");
    CHECK(efs_session_accept(kv,310,u,1)==EFS_ERR_PROTO,"29-byte row: PROTO");
    efs_kv_mem_free(kv);
}

/* the edge window: collected with its closed-lease tombstone; a replay at or below the floor is STALE */
static void test_k150_edge_collect(void)
{
    struct efs_kv *kv=efs_kv_mem_create();uint8_t u[16];efs_ino_t ino=0;
    CHECK(kv!=NULL,"kv");if(!kv)return;
    guarded_session_init(kv,u);
    CHECK(efs_meta_apply_create_file(kv,&g_at,EFS_ROOT_INO,S_IFREG|0600,"k150e",&ino)==EFS_OK,"file");
    struct efs_opid_req q=guarded_request(u,10,0);
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_OK,"edge");
    struct win_count c=windows_of(kv);CHECK(c.rows[2]==1,"edge window");
    int sk=0;CHECK(!efs_session_collect(kv,1,u,1,9,0,&sk)&&sk==1,"edge reply above the ack: skipped");
    CHECK(!efs_session_collect(kv,1,u,1,10,0,&sk)&&!sk,"collect at the ack");
    c=windows_of(kv);CHECK(c.rows[2]==0,"edge window collected");
    int verdict=0;
    CHECK(efs_lease_guarded_probe(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==EFS_ERR_STALE,"edge replay at the floor: STALE");
    CHECK(efs_lease_guarded_edge(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0)==EFS_ERR_STALE,"edge write at the floor: STALE, no window");
    c=windows_of(kv);CHECK(c.rows[2]==0,"no edge window re-created for a covered seq");
    q.id.seq=11;CHECK(efs_lease_guarded_probe(kv,ino,1,&q,EFS_LEASE_EDGE_CLOSE,0,&verdict)==0,"above the floor: not recorded");
    efs_kv_mem_free(kv);
}


static int delegation_step(struct efs_kv *home, struct efs_kv *peer, efs_ino_t ino,
                           uint64_t gen, const struct efs_opid *id,
                           enum efs_delegation_action op, uint64_t rev, uint64_t detail)
{
    int rc = efs_delegation_apply(home, ino, gen, id, op, rev, detail);
    if (rc != EFS_OK)
        return rc;
    struct efs_delegation s;
    rc = efs_delegation_get(home, ino, gen, &s);
    if (rc != EFS_OK || !s.mirror_pending)
        return rc;
    uint8_t group = efs_raft_shard_group(efs_kv_inode_shard(ino));
    uint8_t cmd[EFS_MD_DELEG_MIRROR_LEN];
    efs_delegation_mirror_command(ino, gen, &s, cmd);
    if (efs_delegation_publish_group(home, group, ino, gen, id, s.grant) != EFS_ERR_BUSY ||
        !efs_delegation_mirror_valid(group ^ 2u, cmd, sizeof(cmd)) ||
        efs_delegation_mirror_valid(group, cmd, sizeof(cmd)) ||
        efs_delegation_mirror_proof(home, cmd) != EFS_OK)
        return EFS_ERR_PROTO;
    cmd[1] = EFS_MD_SESS_DELEG_SYNC;
    if (efs_delegation_mirror_proof(peer, cmd) != EFS_ERR_STALE)
        return EFS_ERR_PROTO;
    cmd[1] = EFS_MD_SESS_DELEG_MIRROR;
    rc = efs_delegation_mirror_apply(peer, cmd);
    if (rc != EFS_OK)
        return rc;
    /* K329: a redo of the first commit is a no-op, and the applied state alone shows it done: that is how a redo
     * of the pair resumes at the second commit. */
    if (efs_delegation_mirror_apply(peer, cmd) != EFS_OK)
        return EFS_ERR_PROTO;
    cmd[1] = EFS_MD_SESS_DELEG_SYNC;
    if (efs_delegation_mirror_proof(peer, cmd) != EFS_OK)
        return EFS_ERR_PROTO;
    cmd[1] = EFS_MD_SESS_DELEG_MIRROR;
    efs_store_be64(cmd + 18, s.revision - 1);
    if (efs_delegation_mirror_apply(peer, cmd) != EFS_ERR_STALE)
        return EFS_ERR_PROTO;
    efs_store_be64(cmd + 18, s.revision);
    cmd[1] = EFS_MD_SESS_DELEG_SYNC;
    rc = efs_delegation_mirror_proof(peer, cmd);
    if (rc == EFS_OK)
        rc = efs_delegation_mirror_apply(home, cmd);
    if (rc == EFS_OK && efs_delegation_mirror_apply(home, cmd) != EFS_OK) /* K329: the second commit twice */
        return EFS_ERR_PROTO;
    if (rc == EFS_OK && efs_delegation_publish_group(home, group, ino, gen, id, s.grant) !=
                         efs_delegation_publish_group(peer, group ^ 2u, ino, gen, id, s.grant))
        return EFS_ERR_PROTO;
    return rc;
}

/* One walk of the events from cursor (0, gen): 2 * events + times `want` was among them, -1 on an error. */
static int callback_walk(struct efs_kv *kv, uint32_t anchor, const struct efs_opid *id, uint64_t gen, efs_ino_t want)
{
    efs_ino_t ino = 0;
    int n = 0, seen = 0;
    do {
        if (efs_delegation_next(kv, anchor, id, &ino, &gen) || n > 1000)
            return -1;
        n += ino != 0;
        seen += ino == want;
    } while (ino);
    return 2 * n + seen;
}

static void test_delegation(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    struct efs_kv *peer = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_opid a = {.session_epoch=1, .seq=1};
    struct efs_opid b = {.session_epoch=1, .seq=2};
    struct efs_delegation s;
    uuid_of(a.client_uuid, 91);
    uuid_of(b.client_uuid, 92);
    CHECK(!efs_meta_apply_init(kv, T0), "init");
    CHECK(!efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG|0600, "dg", &ino), "create");
    uint32_t shard = efs_kv_inode_shard(ino);
    CHECK(!efs_session_establish(kv, shard, a.client_uuid, 1), "A established");
    CHECK(!efs_session_establish(kv, shard, b.client_uuid, 1), "B established");
    CHECK(!efs_lease_open(kv, ino, 1, a.client_uuid, 1), "A open");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_ACCESS, 0, 0), "offer");
    CHECK(!efs_delegation_get(kv, ino, 1, &s) && s.phase == EFS_DELEG_OFFER, "await receiver");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_GRANT_ACK, 1, 0), "A accepts");
    CHECK(!efs_delegation_publish(kv, ino, 1, &a, 1), "owner publishes exact grant");
    CHECK(efs_delegation_publish(kv, ino, 1, &b, 1) == EFS_ERR_DELEGATION, "different mount");
    CHECK(!delegation_step(kv, peer, ino, 1, &b, EFS_DELEG_BARRIER_BEGIN, 2, 0), "path request");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_SURRENDER, 3, 0), "quiesced");
    CHECK(!efs_delegation_get(kv, ino, 1, &s) && s.phase == EFS_DELEG_PAUSED, "paused through commit");
    /* K488: a command asked again of another member after it applied, or arriving late, names a revision that
     * moved: STALE, never a second hand-back. */
    CHECK(delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_SURRENDER, 3, 0) == EFS_ERR_STALE, "repeated surrender");
    CHECK(delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_BARRIER_END, 4, 0)==EFS_ERR_STALE, "wrong caller");
    CHECK(!delegation_step(kv, peer, ino, 1, &b, EFS_DELEG_BARRIER_END, 4, 0), "operation completed");
    struct efs_meta_truncate_lazy cut = {
        .ino = ino, .inode_gen = 1, .expect_epoch = 1, .size = 1,
        .kind = EFS_META_TRUNCATE_EXTEND, .barrier_seq = b.seq, .q.id = b
    };
    struct efs_meta_row before_cut;
    CHECK(!efs_meta_apply_get_inode(kv, ino, &before_cut), "read initial epoch");
    cut.expect_epoch = before_cut.content_epoch;
    uint64_t epoch;
    CHECK(efs_meta_apply_truncate_lazy(kv, &cut, &epoch) == EFS_ERR_STALE, "late resize after END");
    CHECK(efs_delegation_publish(kv, ino, 1, &a, 1) == EFS_ERR_DELEGATION, "old grant refused");
    CHECK(!efs_delegation_get(kv, ino, 1, &s) && s.phase == EFS_DELEG_SHARED && !s.grant, "END reoffers nothing");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_ACCESS, 5, 0), "A asks again");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_GRANT_ACK, 6, 0), "regrant");
    CHECK(delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_GRANT_ACK, 6, 0) == EFS_ERR_STALE, "repeated ack");
    CHECK(delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_SURRENDER, 3, 0) == EFS_ERR_STALE, "late surrender after regrant");
    CHECK(!efs_delegation_get(kv, ino, 1, &s) && s.phase == EFS_DELEG_EXCLUSIVE, "the new rights stand");
    CHECK(!efs_lease_open(kv, ino, 1, b.client_uuid, 1), "B lease");
    CHECK(!delegation_step(kv, peer, ino, 1, &b, EFS_DELEG_ACCESS, 7, 0), "recall");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_PROGRESS, 8, 19), "progress");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_PROGRESS, 9, 19), "duplicate progress");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_FLUSH_FAILED, 9, 28), "flush failed");
    CHECK(delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_FLUSH_FAILED, 9, 28) == EFS_ERR_STALE, "repeated failure");
    CHECK(!efs_delegation_get(kv, ino, 1, &s) && s.phase == EFS_DELEG_RECALL && s.error == -28 &&
          s.published == 19 && s.owner.client_uuid[15] == 91, "retain failing owner");
    struct efs_opid other_incarnation = a;
    other_incarnation.session_epoch++;
    CHECK(delegation_step(kv, peer, ino, 1, &other_incarnation, EFS_DELEG_SURRENDER, 10, 0) != EFS_OK,
          "another incarnation cannot surrender A");
    CHECK(delegation_step(kv, peer, ino, 1, &b, EFS_DELEG_SURRENDER, 10, 0) == EFS_ERR_STALE,
          "B cannot surrender A");
    struct efs_meta_row pinned_row;
    uint8_t pin[EFS_PUB_PIN_LEN], inode_key[EFS_KV_KEY_MAX];
    uint32_t inode_key_len = 0;
    struct efs_txid pending = {{97}};
    struct efs_txn_parts parts = {.n=1, .shard={shard}};
    CHECK(!efs_meta_apply_get_inode(kv, ino, &pinned_row), "current pin incarnation");
    efs_meta_pub_pin_encode(pinned_row.generation, pinned_row.content_epoch, 0, pin);
    memcpy(pin + 25, a.client_uuid, sizeof(a.client_uuid));
    efs_store_be32(pin + 41, a.session_epoch);
    efs_store_be64(pin + 45, s.grant);
    CHECK(!efs_kv_key_inode(shard, ino, inode_key, &inode_key_len), "pin key");
    CHECK(!efs_txn_apply_prepare(kv, EFS_TXN_PUBLISH, &pending, &parts, inode_key,
                                 inode_key_len, pin, sizeof(pin)), "publication retains the inode");
    CHECK(delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_SURRENDER, 10, 0) == EFS_ERR_BUSY,
          "owner cannot surrender while a publication is pinned");
    CHECK(!efs_delegation_get(kv, ino, 1, &s) && s.revision == 10 && s.phase == EFS_DELEG_RECALL,
          "refused surrender keeps the same recall");
    CHECK(!efs_txn_decide_parts(kv, shard, &pending, &parts, EFS_TXN_ABORT), "decide pinned set");
    CHECK(!efs_meta_apply_txn_resolve(kv, &pending, shard, EFS_TXN_ABORT), "resolve pinned set");
    CHECK(delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_SURRENDER, 10, 0) == EFS_ERR_BUSY,
          "decided and resolved pin still prevents surrender until retirement");
    CHECK(!efs_meta_apply_txn_retire(kv, shard, &pending, T0 + 1000), "retire publication pin");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_SURRENDER, 10, 0), "flush recovered");
    CHECK(delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_SURRENDER, 10, 0) == EFS_ERR_STALE,
          "a duplicate surrender cannot advance the revision");
    CHECK(!efs_delegation_get(kv, ino, 1, &s) && s.phase == EFS_DELEG_SHARED, "shared");
    CHECK(!efs_lease_close(kv, ino, 1, b.client_uuid, 1), "B closed");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_ACCESS, 11, 0), "new offer");
    CHECK(!efs_lease_open(kv, ino, 1, b.client_uuid, 1), "B arrives before ACK");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_GRANT_ACK, 12, 0), "recheck members");
    CHECK(!efs_delegation_get(kv, ino, 1, &s) && s.phase == EFS_DELEG_SHARED, "offer cancelled");
    CHECK(delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_GRANT_ACK, 12, 0)==EFS_ERR_STALE, "delayed ACK");
    CHECK(!efs_lease_close(kv, ino, 1, b.client_uuid, 1), "only A remains");
    CHECK(!efs_delegation_get(kv, ino, 1, &s), "current revision");
    CHECK(!delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_ACCESS, s.revision, 0), "offer A");
    CHECK(!efs_delegation_get(kv, ino, 1, &s) && s.phase == EFS_DELEG_OFFER, "A offered");
    uint64_t offer = s.revision;
    CHECK(!delegation_step(kv, peer, ino, 1, &b, EFS_DELEG_BARRIER_BEGIN, offer, 0), "stat overtakes ACK");
    CHECK(delegation_step(kv, peer, ino, 1, &a, EFS_DELEG_GRANT_ACK, offer, 0) == EFS_ERR_STALE, "late offer ACK");
    CHECK(!efs_meta_apply_truncate_lazy(kv, &cut, &epoch), "paused mutation commits");
    CHECK(!delegation_step(kv, peer, ino, 1, &b, EFS_DELEG_BARRIER_END, offer + 1, 0), "stat done");
    CHECK(!efs_meta_apply_truncate_lazy(kv, &cut, &epoch), "receipt survives END");
    CHECK(!efs_delegation_get(kv, ino, 1, &s) && s.phase == EFS_DELEG_SHARED && !s.grant,
          "a barrier that overtakes the ACK ends without an offer");
    struct efs_meta_setattr change = {.mask=EFS_META_SET_MODE, .mode=0641, .barrier_seq=b.seq,
                                      .request={.id=b}};
    change.request.id.seq = 25;
    CHECK(efs_meta_apply_setattr(kv, ino, T0, &change) == EFS_ERR_STALE,
          "chmod that arrives after the stat barrier ended fails closed");
    uint64_t delayed = s.revision;
    CHECK(!delegation_step(kv, peer, ino, 1, &b, EFS_DELEG_BARRIER_CANCEL, delayed, 0), "cancel before BEGIN");
    CHECK(delegation_step(kv, peer, ino, 1, &b, EFS_DELEG_BARRIER_BEGIN, delayed, 0) == EFS_ERR_STALE,
          "delayed BEGIN cannot strand a barrier");
    /* A failed data flush may supply metadata for one requester without
     * surrendering the grant, unpinning a transaction or admitting data. */
    efs_ino_t full = 0;
    CHECK(!efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG|0600, "full", &full), "quota file");
    uint32_t full_shard = efs_kv_inode_shard(full);
    CHECK(!efs_session_establish(kv, full_shard, a.client_uuid, 1), "quota A session");
    CHECK(!efs_session_establish(kv, full_shard, b.client_uuid, 1), "quota B session");
    CHECK(!efs_lease_open(kv, full, 1, a.client_uuid, 1), "quota A open");
    CHECK(!delegation_step(kv, peer, full, 1, &a, EFS_DELEG_ACCESS, 0, 0), "quota offer");
    CHECK(!delegation_step(kv, peer, full, 1, &a, EFS_DELEG_GRANT_ACK, 1, 0), "quota grant");
    /* K387: a watcher on a member's last conn asks from (0, 1), which the member does not park, in place of (0, 0).
     * Same events, asked before and after one arrives, and after nobody asked for a while. */
    uint32_t anchor = efs_kv_anchor_shard(full_shard);
    int had = callback_walk(kv, anchor, &a, 0, full);
    CHECK(had >= 0 && had == callback_walk(kv, anchor, &a, 1, full) && !(had & 1), "both cursors, before the recall");
    CHECK(!delegation_step(kv, peer, full, 1, &b, EFS_DELEG_BARRIER_BEGIN, 2, 1), "quota lookup");
    for (int ask = 0; ask < 2; ask++)
        CHECK(callback_walk(kv, anchor, &a, 1, full) == had + 2 + 1 && callback_walk(kv, anchor, &a, 0, full) == had + 2 + 1,
              "the new event is there, once a walk, for both cursors, and still there when asked again");
    efs_ino_t next = full;
    uint64_t next_gen = 0;
    CHECK(!efs_delegation_next(kv, efs_kv_anchor_shard(full_shard), &a, &next, &next_gen) &&
          next == full && next_gen == 1, "callback can decode current-format recall event");
    CHECK(efs_delegation_apply_attrs(kv, full, 1, &b, EFS_DELEG_QUOTA_ATTRS, 3, 123, 78, 45) ==
          EFS_ERR_STALE, "foreign mount cannot report owner data attributes");
    CHECK(!efs_delegation_apply_attrs(kv, full, 1, &a, EFS_DELEG_QUOTA_ATTRS, 3, 123, 78, 45),
          "quiesced owner supplies EOF and mtime");
    CHECK(efs_delegation_apply_attrs(kv, full, 1, &a, EFS_DELEG_QUOTA_ATTRS, 3, 123, 78, 45) == EFS_ERR_STALE,
          "repeated attributes");
    CHECK(!efs_delegation_get(kv, full, 1, &s) && s.phase == EFS_DELEG_PAUSING &&
          s.error == EFS_ERR_QUOTA && s.has_quota_attrs && s.quota_size == 123 &&
          s.quota_mtime == 78 && s.quota_nsec == 45 && s.grant == 1, "failed owner retains grant and snapshot");
    CHECK(efs_delegation_metadata(kv, full, 1, &b, b.seq, NULL) == EFS_ERR_STALE, "snapshot cannot mutate");
    CHECK(efs_delegation_publish(kv, full, 1, &b, 0) == EFS_ERR_DELEGATION, "snapshot cannot publish");
    CHECK(!efs_delegation_publish(kv, full, 1, &a, 1), "old dirty owner still owns original ticket");
    CHECK(!delegation_step(kv, peer, full, 1, &b, EFS_DELEG_BARRIER_END, 4, 0), "observation ends");
    CHECK(!efs_delegation_get(kv, full, 1, &s) && s.phase == EFS_DELEG_RECALL &&
          s.grant == 1 && !s.has_quota_attrs, "new observer cannot reuse expired snapshot");
    CHECK(!delegation_step(kv, peer, full, 1, &a, EFS_DELEG_PROGRESS, s.revision, 23),
          "owner made progress during recall");
    CHECK(!efs_delegation_get(kv, full, 1, &s) && s.published == 23, "current progress");
    CHECK(!efs_delegation_apply_attrs(kv, full, 1, &a, EFS_DELEG_QUOTA_ATTRS,
                                      s.revision, 123, 78, 45), "failed owner supplies new snapshot");
    CHECK(!efs_delegation_get(kv, full, 1, &s), "snapshot revision");
    CHECK(!delegation_step(kv, peer, full, 1, &b, EFS_DELEG_BARRIER_BEGIN, s.revision, 1),
          "new quota observer");
    CHECK(!efs_delegation_get(kv, full, 1, &s) && s.phase == EFS_DELEG_PAUSING &&
          s.grant == 1 && s.published == 23, "begin cannot generate progress");
    CHECK(!delegation_step(kv, peer, full, 1, &b, EFS_DELEG_BARRIER_CANCEL, s.revision, 0),
          "cancel this observer");
    CHECK(!efs_delegation_get(kv, full, 1, &s) && s.phase == EFS_DELEG_RECALL &&
          s.grant == 1 && s.published == 23, "cancel cannot generate progress");
    efs_ino_t idle;
    CHECK(!efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG|0600, "idle", &idle), "idle file");
    uint32_t idle_shard = efs_kv_inode_shard(idle);
    uint8_t idle_group = efs_raft_shard_group(idle_shard);
    CHECK(!efs_session_establish(kv, idle_shard, a.client_uuid, 1), "A metadata session");
    CHECK(!efs_session_establish(kv, idle_shard, b.client_uuid, 1), "B write-through session");
    CHECK(!delegation_step(kv, peer, idle, 1, &a, EFS_DELEG_BARRIER_BEGIN, 0, 0), "ownerless truncate");
    CHECK(!efs_lease_open(kv, idle, 1, b.client_uuid, 1), "B opens while truncate waits");
    CHECK(!delegation_step(kv, peer, idle, 1, &b, EFS_DELEG_ACCESS, 1, 0), "B shared ACCESS");
    CHECK(!efs_delegation_get(kv, idle, 1, &s) && s.phase == EFS_DELEG_PAUSED && !s.grant &&
          !s.owner.session_epoch && s.barrier.seq == a.seq, "A's barrier persists without a cache holder");
    CHECK(!efs_delegation_publish_group(kv, idle_group, idle, 1, &b, 0) &&
          !efs_delegation_publish_group(peer, idle_group ^ 2u, idle, 1, &b, 0), "write-through on both groups");
    CHECK(!efs_delegation_metadata(kv, idle, 1, &a, a.seq, NULL) &&
          efs_delegation_metadata(kv, idle, 1, &b, a.seq, NULL) == EFS_ERR_STALE,
          "only A can commit under its barrier");
    CHECK(delegation_step(kv, peer, idle, 1, &b, EFS_DELEG_GRANT_ACK, 1, 0) == EFS_ERR_STALE,
          "no cache grant while A's truncate waits");
    CHECK(!delegation_step(kv, peer, idle, 1, &a, EFS_DELEG_BARRIER_END, 1, 0), "truncate completes");
    CHECK(!efs_delegation_get(kv, idle, 1, &s) && s.phase == EFS_DELEG_SHARED && !s.grant, "END offers nothing");
    CHECK(!delegation_step(kv, peer, idle, 1, &b, EFS_DELEG_ACCESS, 2, 0), "B asks");
    CHECK(!efs_delegation_get(kv, idle, 1, &s) && s.phase == EFS_DELEG_OFFER && s.grant == 3 &&
          !memcmp(s.owner.client_uuid, b.client_uuid, sizeof(b.client_uuid)), "offer only current sole mount");
    CHECK(!delegation_step(kv, peer, idle, 1, &b, EFS_DELEG_GRANT_ACK, 3, 0), "sole mount acknowledges");
    CHECK(efs_delegation_publish_group(kv, idle_group, idle, 1, &b, 0) == EFS_ERR_DELEGATION &&
          efs_delegation_publish_group(peer, idle_group ^ 2u, idle, 1, &b, 0) == EFS_ERR_DELEGATION,
          "shared publication cannot revive after regrant");
    CHECK(!efs_delegation_get(kv, idle, 1, &s), "sole B after regrant");
    uint64_t grant_before_cancel = s.grant;
    uint64_t current = s.revision;
    CHECK(!delegation_step(kv, peer, idle, 1, &a, EFS_DELEG_BARRIER_BEGIN, current, 1),
          "remote stat begins while B is sole");
    CHECK(!delegation_step(kv, peer, idle, 1, &a, EFS_DELEG_BARRIER_CANCEL, current + 1, 0),
          "stat interrupted before owner drain");
    CHECK(!efs_delegation_get(kv, idle, 1, &s) && s.phase == EFS_DELEG_RECALL &&
          s.grant == grant_before_cancel, "cancel leaves original recall outstanding");
    CHECK(!delegation_step(kv, peer, idle, 1, &b, EFS_DELEG_SURRENDER, current + 2, 0),
          "sole B completes the outstanding recall");
    CHECK(!efs_delegation_get(kv, idle, 1, &s) && s.phase == EFS_DELEG_OFFER &&
          s.grant > grant_before_cancel && s.owner.session_epoch == b.session_epoch &&
          !memcmp(s.owner.client_uuid, b.client_uuid, sizeof(b.client_uuid)), "reoffer to sole B after cancel");
    for (unsigned group = 0; group < 2; group++) {
        struct efs_kv *authority = group ? peer : kv;
        uint8_t g = group ? idle_group ^ 2u : idle_group;
        CHECK(efs_delegation_publish_group(authority, g, idle, 1, &b, grant_before_cancel) == EFS_ERR_DELEGATION &&
              efs_delegation_publish_group(authority, g, idle, 1, &b, s.grant) == EFS_ERR_DELEGATION &&
              !efs_delegation_publish_group(authority, g, idle, 1, &b, 0), "neither cached grant usable before ACK");
    }
    CHECK(delegation_step(kv, peer, idle, 1, &b, EFS_DELEG_GRANT_ACK, current + 2, 0) == EFS_ERR_STALE,
          "old revision cannot authorize the new offer");
    CHECK(!delegation_step(kv, peer, idle, 1, &b, EFS_DELEG_GRANT_ACK, s.revision, 0),
          "receiver confirms fresh grant");
    CHECK(!efs_delegation_publish_group(kv, idle_group, idle, 1, &b, s.grant) &&
          !efs_delegation_publish_group(peer, idle_group ^ 2u, idle, 1, &b, s.grant), "both groups admit new B grant");
    CHECK(!efs_delegation_get(kv, idle, 1, &s), "new exclusive revision");
    current = s.revision;
    CHECK(!delegation_step(kv, peer, idle, 1, &a, EFS_DELEG_BARRIER_BEGIN, current, 1) &&
          !delegation_step(kv, peer, idle, 1, &a, EFS_DELEG_BARRIER_CANCEL, current + 1, 0) &&
          !delegation_step(kv, peer, idle, 1, &b, EFS_DELEG_SURRENDER, current + 2, 0),
          "closing holder can finish its issued recall");
    CHECK(!efs_delegation_get(kv, idle, 1, &s) && s.phase == EFS_DELEG_OFFER, "closing receiver sees offer");
    CHECK(!delegation_step(kv, peer, idle, 1, &b, EFS_DELEG_SURRENDER, s.revision, 0) &&
          !efs_delegation_get(kv, idle, 1, &s) && s.phase == EFS_DELEG_SHARED &&
          !s.grant && !s.owner.session_epoch, "surrender of an unaccepted offer ends without a new offer");
    efs_kv_mem_free(peer);
    efs_kv_mem_free(kv);
}

static void failed_close_pin(int unlink_order, int outcome)
{
    struct efs_kv *home = efs_kv_mem_create(), *other = efs_kv_mem_create();
    uint8_t uuid[16];
    guarded_session_init(home, uuid);
    efs_ino_t ino = 0;
    CHECK(!efs_meta_apply_create_file(home, &g_at, EFS_ROOT_INO, S_IFREG|0600, "late", &ino), "file");
    uint32_t shard = efs_kv_inode_shard(ino);
    uint8_t group = efs_raft_shard_group(shard);
    struct efs_opid_req open = guarded_request(uuid, 1, 0);
    struct efs_opid a = open.id, b = {.session_epoch=1, .seq=1};
    uuid_of(b.client_uuid, 72);
    CHECK(!efs_session_establish(home, shard, b.client_uuid, 1), "peer session");
    CHECK(!efs_lease_guarded_edge_deferred(home, ino, 1, &open, EFS_LEASE_EDGE_OPEN, 0), "guarded open");
    CHECK(!delegation_step(home, other, ino, 1, &a, EFS_DELEG_ACCESS, 0, 0) &&
          !delegation_step(home, other, ino, 1, &a, EFS_DELEG_GRANT_ACK, 1, 0), "exclusive owner");

    if (unlink_order == 1)
        CHECK(!efs_meta_apply_unlink(home, EFS_ROOT_INO, "late", T0),
              "last name removed while the owner's normal lease is live");

    struct efs_txid pending = {{99}};
    struct efs_txn_parts parts = {.n=1, .shard={shard}};
    uint8_t pin[EFS_PUB_PIN_LEN], key[EFS_KV_KEY_MAX];
    uint32_t len;
    struct efs_meta_row row;
    CHECK(!efs_meta_apply_get_inode(home, ino, &row), "current inode");
    efs_meta_pub_pin_encode(row.generation, row.content_epoch, 0, pin);
    memcpy(pin + 25, a.client_uuid, sizeof(a.client_uuid));
    efs_store_be32(pin + 41, a.session_epoch);
    efs_store_be64(pin + 45, 1);
    CHECK(!efs_kv_key_inode(shard, ino, key, &len) &&
          !efs_txn_apply_prepare(home, EFS_TXN_PUBLISH, &pending, &parts, key, len, pin, sizeof(pin)),
          "prepared publication");
    struct efs_opid_req close = guarded_request(uuid, 2, 1);
    CHECK(!efs_lease_guarded_edge_deferred(home, ino, 1, &close, EFS_LEASE_EDGE_CLOSE, 0) &&
          !efs_lease_any(home, ino, 1), "final description released its guarded lease");
    struct efs_delegation state;
    CHECK(!efs_delegation_get(home, ino, 1, &state) && state.phase == EFS_DELEG_EXCLUSIVE &&
          state.revision == 2 && state.grant == 1 &&
          !memcmp(&state.owner.client_uuid, a.client_uuid, sizeof(a.client_uuid)) &&
          state.owner.session_epoch == a.session_epoch, "same exclusive incarnation survives last CLOSE");
    /* K236 (review A2): a chmod() or utimensat() command that carries no barrier is refused while a mount holds
     * cache rights: its apply would order before the holder's unpublished writes. */
    struct efs_meta_setattr bare_mode = {.request = guarded_request(uuid, 50, 1), .mask = EFS_META_SET_MODE,
                                         .mode = 0640, .expect_gen = row.generation};
    CHECK(efs_meta_apply_setattr(home, ino, T0, &bare_mode) == EFS_ERR_STALE,
          "chmod without a barrier refused under cache rights");
    struct efs_meta_utimens bare_time = {.request = guarded_request(uuid, 51, 1), .mask = EFS_META_SET_MTIME,
                                         .mtime = 5, .mtime_gen = row.mtime_gen + 1, .expect_gen = row.generation};
    CHECK(efs_meta_apply_utimens(home, ino, T0, &bare_time) == EFS_ERR_STALE,
          "utimens without a barrier refused under cache rights");
    struct efs_meta_row same;
    CHECK(!efs_meta_apply_get_inode(home, ino, &same) && same.mode == row.mode && same.mtime_gen == row.mtime_gen,
          "the refused commands changed nothing");
    if (unlink_order) {
        if (unlink_order == 2)
            CHECK(!efs_meta_apply_unlink(home, EFS_ROOT_INO, "late", T0),
                  "last name removed after the final guarded lease CLOSE");
        int reclaim_rc = efs_meta_apply_orphan_reclaim(home, ino, 1);
        if (reclaim_rc != EFS_ERR_BUSY)
            fprintf(stderr, "prepared zero-link reclaim rc=%d, expected BUSY\n", reclaim_rc);
        CHECK(reclaim_rc == EFS_ERR_BUSY, "prepared pin blocks zero-link reclaim");
        CHECK(!efs_meta_apply_get_inode(home, ino, &row) && !row.nlink,
              "the zero-link inode survives until the transaction retires");
        CHECK(!efs_txn_decide_parts(home, shard, &pending, &parts, outcome),
              "record the original decision");
        CHECK(efs_meta_apply_orphan_reclaim(home, ino, 1) == EFS_ERR_BUSY,
              "decided publication blocks reclaim before resolve");
        CHECK(!efs_meta_apply_txn_resolve(home, &pending, shard, outcome),
              "normal finisher resolves the existing decision");
        CHECK(efs_meta_apply_orphan_reclaim(home, ino, 1) == EFS_ERR_BUSY,
              "resolved publication pin still blocks reclaim before retirement");
        CHECK(!efs_meta_apply_txn_retire(home, shard, &pending, T0 + 1000) &&
              !efs_meta_apply_orphan_reclaim(home, ino, 1) &&
              efs_meta_apply_get_inode(home, ino, &row) == EFS_ERR_NOT_FOUND,
              "zero-link file can retire only after the last pin");
        uint8_t marker[32];
        uint32_t marker_len = sizeof(marker);
        CHECK(!efs_kv_key_reap(efs_kv_anchor_shard(shard), ino, key, &len) &&
              !efs_kv_get(home, key, len, marker, &marker_len), "reap marker exists before REAP_DONE");
        CHECK(!efs_meta_apply_reap_done(home, ino, 1) &&
              efs_kv_get(home, key, len, marker, &marker_len) == EFS_ERR_NOT_FOUND,
              "normal REAP_DONE removes the physical marker before callback delivery");
        efs_ino_t next = 0;
        uint64_t next_gen = 0;
        CHECK(!efs_delegation_next(home, efs_kv_anchor_shard(shard), &a, &next, &next_gen) &&
              next == ino && next_gen == 1, "reclaimed inode recalls the live incarnation");
        CHECK(!efs_delegation_get(home, ino, 1, &state) && state.phase == EFS_DELEG_RECALL &&
              state.reclaimed && state.grant == 1 && state.revision == 3 &&
              !efs_delegation_publish_group(other, group ^ 2u, ino, 1, &a, 1) &&
              efs_delegation_publish_group(home, group, ino, 1, &b, 0) == EFS_ERR_DELEGATION,
              "reclaim preserves exact authority until owner acknowledgement");
        CHECK(!delegation_step(home, other, ino, 1, &a, EFS_DELEG_SURRENDER, 3, 0) &&
              !efs_delegation_get(home, ino, 1, &state) && state.phase == EFS_DELEG_SHARED &&
              !state.grant && !state.owner.session_epoch &&
              efs_delegation_publish_group(other, group ^ 2u, ino, 1, &a, 1) == EFS_ERR_DELEGATION,
              "zero remaining leases terminate the reclaimed owner's grant on both groups");
        next = 0;
        CHECK(!efs_delegation_next(home, efs_kv_anchor_shard(shard), &a, &next, &next_gen) &&
              !next, "the finished recall is no longer a durable event");
        efs_kv_mem_free(other);
        efs_kv_mem_free(home);
        return;
    }
    CHECK(!efs_lease_open(home, ino, 1, b.client_uuid, 1) &&
          !delegation_step(home, other, ino, 1, &b, EFS_DELEG_ACCESS, 2, 0), "peer recalls original owner");
    CHECK(!efs_delegation_publish_group(home, group, ino, 1, &a, 1) &&
          !efs_delegation_publish_group(other, group^2u, ino, 1, &a, 1) &&
          efs_delegation_publish_group(home, group, ino, 1, &b, 0) == EFS_ERR_DELEGATION &&
          efs_delegation_publish_group(other, group^2u, ino, 1, &b, 0) == EFS_ERR_DELEGATION,
          "both groups still permit only the original owner's publication");
    CHECK(delegation_step(home, other, ino, 1, &a, EFS_DELEG_SURRENDER, 3, 0) == EFS_ERR_BUSY,
          "unresolved pin survived last CLOSE");
    CHECK(!efs_txn_decide_parts(home, shard, &pending, &parts, EFS_TXN_ABORT) &&
          !efs_meta_apply_txn_resolve(home, &pending, shard, EFS_TXN_ABORT) &&
          delegation_step(home, other, ino, 1, &a, EFS_DELEG_SURRENDER, 3, 0) == EFS_ERR_BUSY,
          "decided publication still requires retirement");
    CHECK(!efs_meta_apply_txn_retire(home, shard, &pending, T0 + 1000) &&
          !delegation_step(home, other, ino, 1, &a, EFS_DELEG_SURRENDER, 3, 0),
          "after normal retirement the original holder can complete recall");
    efs_kv_mem_free(other);
    efs_kv_mem_free(home);
}

static void test_delegation_failed_close_pin(void)
{
    failed_close_pin(0, EFS_TXN_ABORT);
    for (int order = 1; order <= 2; order++) {
        failed_close_pin(order, EFS_TXN_COMMIT);
        failed_close_pin(order, EFS_TXN_ABORT);
    }
}

int main(int argc, char **argv)
{
    run_init(argc, argv);
    RUN(test_delegation);
    RUN(test_delegation_failed_close_pin);
    RUN(test_k150_window_growth);
    RUN(test_k150_floor_replay);
    RUN(test_k150_row_format);
    RUN(test_k150_collect_bounds);
    RUN(test_k150_snapshot);
    RUN(test_k150_edge_collect);
    RUN(test_epoch_bound_finish);
    RUN(test_legacy_sequenced_handoff);
    RUN(test_accept_refusals);
    RUN(test_legacy_lease_prepared);
    RUN(test_guarded_retire_cold);
    RUN(test_deferred_close_empty_proof);
    RUN(test_deferred_close_identity);
    RUN(test_internal_close_identity);
    RUN(test_k167_pin_refuses_open_edge);
    RUN(test_deferred_adoption_no_cleanup);
    RUN(test_bounded_session_cleanup);
    RUN(test_pending_create_session_fence);
    RUN(test_prepared_owner_fence);
    RUN(test_prepared_owner_cold);
    RUN(test_pending_adoption_permutations);
    RUN(test_guarded_edge_permutations);
    RUN(test_guarded_malformed_ownership);
    RUN(test_guarded_lease_edges);
    RUN(test_guarded_pending_and_fence);
    RUN(test_guarded_retire_missing_authority);
    RUN(test_guarded_window_bound);
    RUN(test_negative_create_cold);
    RUN(test_pending_cold_edges);
    RUN(test_pending_create_ownership);
    RUN(test_register_and_fence);
    RUN(test_registered_before_establish_fence);
    RUN(test_register_establish);
    RUN(test_i19_lease);
    RUN(test_unlink_no_lease);
    RUN(test_fence_drops_opid);
    if (g_list)
        return 0;
    if (run_unmatched())
        return 2;
    if (failures) {
        fprintf(stderr, "test_session: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_session: OK\n");
    return 0;
}
