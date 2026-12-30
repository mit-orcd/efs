/* Isolated POSIX lock SM. No sockets, no Raft. */
#include "efs/lock.h"
#include "efs/meta_apply.h"
#include "efs/kv.h"
#include "efs/kv_key.h"
#include "efs/common.h"
#include "efs/txn.h"
#include "efs/session.h"
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>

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

/* K5: a lock owner's session must be established on the inode shard. */
static int establish(struct efs_kv *kv, efs_ino_t ino, uint8_t n)
{
    uint8_t u[EFS_OPID_UUID_LEN];
    uuid_of(u, n);
    return efs_session_establish(kv, efs_kv_inode_shard(ino), u, 1);
}

static void fill_req(struct efs_lock_req *r, efs_ino_t ino, uint64_t gen,
                     uint8_t domain, uint8_t type, uint64_t start, uint64_t end,
                     uint8_t kind, uint64_t id, uint8_t un)
{
    memset(r, 0, sizeof(*r));
    r->ino = ino;
    r->generation = gen;
    r->domain = domain;
    r->type = type;
    r->start = start;
    r->end = end;
    uuid_of(r->owner.uuid, un);
    r->owner.epoch = 1;
    r->owner.kind = kind;
    r->owner.id = id;
}

static void test_conflict_and_domains(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row row;
    struct efs_lock_req a, b, hit;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "f", &ino)
              == EFS_OK,
          "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "row");
    CHECK(establish(kv, ino, 1) == EFS_OK && establish(kv, ino, 2) == EFS_OK, "owners");
    fill_req(&a, ino, row.generation, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 10,
             EFS_LOCK_PROC, 1, 1);
    fill_req(&b, ino, row.generation, EFS_LOCK_FCNTL, EFS_LOCK_EX, 5, 15,
             EFS_LOCK_PROC, 2, 2);
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "A ex");
    CHECK(efs_lock_grant(kv, &b) == EFS_ERR_AGAIN, "B conflict");
    b.type = EFS_LOCK_SH;
    CHECK(efs_lock_grant(kv, &b) == EFS_ERR_AGAIN, "shared vs ex");
    fill_req(&b, ino, row.generation, EFS_LOCK_FCNTL, EFS_LOCK_SH, 20, 30,
             EFS_LOCK_PROC, 2, 2);
    CHECK(efs_lock_grant(kv, &b) == EFS_OK, "nonoverlap shared");
    fill_req(&b, ino, row.generation, EFS_LOCK_FLOCK, EFS_LOCK_EX, 0,
             ~(uint64_t)0, EFS_LOCK_OFD, 9, 2);
    CHECK(efs_lock_grant(kv, &b) == EFS_OK, "flock independent");
    fill_req(&b, ino, row.generation, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 10,
             EFS_LOCK_OFD, 9, 2);
    CHECK(efs_lock_grant(kv, &b) == EFS_ERR_AGAIN, "OFD vs classic");
    fill_req(&b, ino, row.generation, EFS_LOCK_FCNTL, EFS_LOCK_EX, 5, 15,
             EFS_LOCK_PROC, 2, 2);
    CHECK(efs_lock_getlk(kv, &b, &hit) == EFS_OK, "getlk");
    CHECK(hit.type == EFS_LOCK_EX, "getlk type");
    CHECK(hit.start == 0 && hit.end == 10, "getlk range");
    CHECK(hit.owner.id == 1, "getlk owner");
    fill_req(&b, ino, row.generation, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 10,
             EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_getlk(kv, &b, &hit) == EFS_OK, "getlk self");
    CHECK(hit.type == 0, "getlk self unlck");
    fill_req(&b, ino, row.generation, EFS_LOCK_FCNTL, EFS_LOCK_EX, 40, 50,
             EFS_LOCK_PROC, 2, 2);
    CHECK(efs_lock_getlk(kv, &b, &hit) == EFS_OK, "getlk miss");
    CHECK(hit.type == 0, "getlk miss unlck");
    a.generation = row.generation + 1;
    CHECK(efs_lock_grant(kv, &a) == EFS_ERR_STALE, "stale gen");
    efs_kv_mem_free(kv);
}

static void test_cap_and_drop(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row row;
    struct efs_lock_req r;
    int i, rc;

    CHECK(kv != NULL, "kv");
    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "g", &ino)
              == EFS_OK,
          "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "row");
    CHECK(establish(kv, ino, 1) == EFS_OK, "owner");
    for (i = 0; i < EFS_LOCK_CAP; i++) {
        fill_req(&r, ino, row.generation, EFS_LOCK_FCNTL, EFS_LOCK_EX,
                 (uint64_t)i * 2, (uint64_t)i * 2 + 1, EFS_LOCK_PROC, 1, 1);
        rc = efs_lock_grant(kv, &r);
        CHECK(rc == EFS_OK, "cap fill");
    }
    fill_req(&r, ino, row.generation, EFS_LOCK_FCNTL, EFS_LOCK_EX,
             EFS_LOCK_CAP * 2, EFS_LOCK_CAP * 2 + 1, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_grant(kv, &r) == EFS_ERR_NOLCK, "ENOLCK");
    CHECK(efs_lock_drop_session(kv, efs_kv_inode_shard(ino), r.owner.uuid, 1) ==
              EFS_OK,
          "drop");
    CHECK(efs_lock_count(kv, ino, row.generation) == 0, "gone");
    efs_kv_mem_free(kv);
}

static int close_fail;
static int (*close_batch)(void *,const struct efs_kv_item *,uint32_t);
static int close_batch_fault(void *ctx,const struct efs_kv_item *items,uint32_t count)
{
    return close_fail?EFS_ERR_IO:close_batch(ctx,items,count);
}
static void test_atomic_final_close(void)
{
    struct efs_kv *kv=efs_kv_mem_create();efs_ino_t ino=0;
    struct efs_meta_row row;struct efs_lock_req r;
    CHECK(efs_meta_apply_init(kv,T0)==EFS_OK,"atomic close init");
    CHECK(efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"close",&ino)==EFS_OK,"atomic close inode");
    CHECK(efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK,"atomic close row");
    CHECK(establish(kv,ino,1)==EFS_OK,"atomic close owner");
    for(unsigned domain=0;domain<2;domain++)for(unsigned i=0;i<EFS_LOCK_CAP;i++) {
        fill_req(&r,ino,row.generation,domain,EFS_LOCK_EX,2*i,2*i+1,EFS_LOCK_PROC,1,1);
        CHECK(efs_lock_grant(kv,&r)==EFS_OK,"fill both capped domains");
    }
    uint8_t key[EFS_KV_KEY_MAX],one[EFS_LOCK_VAL]={EFS_LOCK_EX};uint32_t len;
    CHECK(efs_kv_key_lock(efs_kv_inode_shard(ino),ino,row.generation,r.domain,r.start,r.end,
          r.owner.kind,r.owner.id,r.owner.uuid,r.owner.epoch,key,&len)==EFS_OK,"last lock key");
    struct efs_txid tx={{81}};
    struct efs_txn_parts parts={.n=1};parts.shard[0]=efs_kv_inode_shard(ino);
    CHECK(efs_txn_prepare_excl_value(kv,&tx,&parts,key,len,one,EFS_LOCK_VAL,EFS_TXN_PUT,one,EFS_LOCK_VAL)==EFS_OK,"prepare last lock");
    CHECK(efs_lock_drop_file(kv,ino,row.generation)==EFS_ERR_BUSY,"prepared last lock blocks whole close");
    CHECK(efs_lock_count(kv,ino,row.generation)==64,"BUSY preserves all locks");
    CHECK(efs_txn_resolve(kv,&tx,parts.shard[0],EFS_TXN_ABORT)==EFS_OK,"resolve last lock");
    const struct efs_kv_ops *saved=kv->ops;struct efs_kv_ops ops=*saved;
    close_batch=ops.batch;ops.batch=close_batch_fault;kv->ops=&ops;close_fail=1;
    CHECK(efs_lock_drop_file(kv,ino,row.generation)==EFS_ERR_IO,"atomic close IO failure");
    CHECK(efs_lock_count(kv,ino,row.generation)==64,"IO preserves all locks");
    close_fail=0;
    CHECK(efs_lock_drop_file(kv,ino,row.generation)==EFS_OK,"retry atomic final close");
    CHECK(efs_lock_count(kv,ino,row.generation)==0,"both domains empty");
    CHECK(efs_lock_drop_file(kv,ino,row.generation)==EFS_OK,"final close replay empty");
    kv->ops=saved;
    /* Corrupt/imported over-cap rows must not cause unbounded deletion or a
     * partial effect before the envelope violation is detected. */
    for(unsigned i=0;i<=EFS_LOCK_CAP;i++) {
        CHECK(efs_kv_key_lock(parts.shard[0],ino,row.generation,0,2*i,2*i+1,
              EFS_LOCK_PROC,1,r.owner.uuid,1,key,&len)==EFS_OK &&
              efs_kv_put(kv,key,len,one,EFS_LOCK_VAL)==EFS_OK,"seed over-cap import");
    }
    CHECK(efs_lock_drop_file(kv,ino,row.generation)==EFS_ERR_PROTO,"over-cap refuses atomically");
    CHECK(efs_lock_count(kv,ino,row.generation)==33,"over-cap preserves rows");
    efs_kv_mem_free(kv);
}

static void test_rejection_floor(void)
{
 struct efs_kv *kv=efs_kv_mem_create();efs_ino_t ino=0;struct efs_meta_row row;struct efs_lock_req r;
 CHECK(kv!=NULL,"floor lock KV");if(!kv)return;
 CHECK(efs_meta_apply_init(kv,1)==EFS_OK && efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"floor-lock",&ino)==EFS_OK && efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK,"floor lock file");
 fill_req(&r,ino,row.generation,EFS_LOCK_FCNTL,EFS_LOCK_EX,0,1,EFS_LOCK_PROC,1,93);
 CHECK(efs_lock_grant(kv,&r)==EFS_ERR_UNREGISTERED && efs_lock_count(kv,ino,row.generation)==0,"unregistered lock owner refused at apply");
 uint8_t zero[EFS_OPID_UUID_LEN]={0};struct efs_lock_req anonymous=r;memcpy(anonymous.owner.uuid,zero,sizeof(zero));
 CHECK(efs_lock_grant(kv,&anonymous)==EFS_ERR_UNREGISTERED,"lock without identity refused at apply");
 CHECK(establish(kv,ino,93)==EFS_OK,"establish lock owner");
 CHECK(efs_kv_mem_fail_next_batch(kv)==EFS_OK,"inject grant storage failure");
 CHECK(efs_lock_grant(kv,&r)==EFS_ERR_IO && efs_lock_count(kv,ino,row.generation)==0,"failed grant owns no row and retains IO verdict");
 CHECK(efs_lock_grant(kv,&r)==EFS_OK,"registered lock exact retry");
 CHECK(efs_session_fence_local(kv,efs_kv_inode_shard(ino),r.owner.uuid,2)==EFS_OK,"durable lock owner rejection floor");
 CHECK(efs_lock_grant(kv,&r)==EFS_ERR_FENCED,"revoked identical lock is not false grant success");
 CHECK(efs_lock_release(kv,&r)==EFS_OK,"old lock cleanup remains allowed");
 CHECK(efs_lock_grant(kv,&r)==EFS_ERR_FENCED && efs_lock_count(kv,ino,row.generation)==0,"revoked range cannot recreate ownership");
 r.domain=EFS_LOCK_FLOCK;r.owner.kind=EFS_LOCK_OFD;
 CHECK(efs_lock_grant(kv,&r)==EFS_ERR_FENCED,"both lock domains honor floor");
 r.owner.epoch=2;
 CHECK(efs_lock_grant(kv,&r)==EFS_ERR_UNREGISTERED,"next lock epoch needs establishment");
 efs_kv_mem_free(kv);
}

/* A blocking-WAIT identity is the session's own (uuid, epoch, seq) in its own
 * window kind: it passes the real session check and its seqs never meet the
 * ordinary window's. No stub of efs_session_accept or the probe. */
static void test_wait_window_real_session(void)
{
 struct efs_kv *kv=efs_kv_mem_create();efs_ino_t ino=0;struct efs_meta_row row;struct efs_lock_req w,o;struct efs_opid_reply rp;
 CHECK(kv!=NULL,"wait window KV");if(!kv)return;
 CHECK(efs_meta_apply_init(kv,1)==EFS_OK && efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"wait-window",&ino)==EFS_OK && efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK,"wait window file");
 uint32_t shard=efs_kv_inode_shard(ino);
 fill_req(&w,ino,row.generation,EFS_LOCK_FLOCK,EFS_LOCK_EX,0,~(uint64_t)0,EFS_LOCK_OFD,7,41);
 memcpy(w.request.id.client_uuid,w.owner.uuid,EFS_OPID_UUID_LEN);w.request.id.session_epoch=1;w.request.id.seq=5;w.request.ack=4;
 CHECK(efs_lock_wait_grant(kv,&w)==EFS_ERR_UNREGISTERED,"WAIT of an unregistered session is refused");
 CHECK(establish(kv,ino,41)==EFS_OK,"establish WAIT owner");
 CHECK(efs_meta_apply_opid_probe_wait(kv,shard,&w.request.id,&rp)==0,"no WAIT receipt yet, and the session check passes");
 CHECK(efs_lock_wait_grant(kv,&w)==EFS_OK && efs_lock_count(kv,ino,row.generation)==1,"WAIT grants through the real session check");
 CHECK(efs_meta_apply_opid_probe_wait(kv,shard,&w.request.id,&rp)==1 && rp.rc==EFS_OK,"WAIT receipt is in the WAIT window");
 CHECK(efs_meta_apply_opid_probe(kv,shard,&w.request.id,&rp)==0,"the ordinary window never saw that seq");
 /* the same seq in the ordinary space is a different request */
 o=w;o.request.id.seq=5;o.request.ack=4;o.owner.id=8;
 CHECK(efs_lock_grant(kv,&o)==EFS_ERR_AGAIN,"ordinary seq 5 is new: it is judged, not replayed from the WAIT window");
 CHECK(efs_meta_apply_opid_probe(kv,shard,&o.request.id,&rp)==1 && rp.rc==EFS_ERR_AGAIN,"ordinary receipt lands in the ordinary window");
 CHECK(efs_meta_apply_opid_probe_wait(kv,shard,&w.request.id,&rp)==1 && rp.rc==EFS_OK,"and left the WAIT receipt alone");
 /* CANCEL after GRANT replays the stored grant, and a never-granted one records AGAIN in the WAIT window */
 struct efs_lock_req c=w;CHECK(efs_lock_wait_cancel(kv,&c)==EFS_OK,"cancel of a granted WAIT answers its grant");
 struct efs_lock_req d=w;d.request.id.seq=6;d.request.ack=5;d.owner.id=9;
 CHECK(efs_lock_wait_cancel(kv,&d)==EFS_ERR_AGAIN && efs_meta_apply_opid_probe_wait(kv,shard,&d.request.id,&rp)==1 && rp.rc==EFS_ERR_AGAIN,"cancel records AGAIN in the WAIT window");
 CHECK(efs_meta_apply_opid_probe(kv,shard,&d.request.id,&rp)==0,"not in the ordinary window");
 /* a revoked epoch is fenced for WAITs too */
 CHECK(efs_session_fence_local(kv,shard,w.owner.uuid,2)==EFS_OK,"fence the session");
 struct efs_lock_req e=w;e.request.id.seq=7;e.request.ack=6;
 CHECK(efs_lock_wait_grant(kv,&e)==EFS_ERR_FENCED,"fenced epoch cannot WAIT");
 efs_kv_mem_free(kv);
}

/* The WAIT window holds EFS_OPID_REPLY_CACHE entries: the 17th unacknowledged
 * seq is NOMEM at fold and BUSY from the apply; the ordinary window of the
 * same session is a separate 16. */
static void test_wait_window_cap(void)
{
 struct efs_kv *kv=efs_kv_mem_create();efs_ino_t ino=0;struct efs_meta_row row;struct efs_lock_req w;
 CHECK(kv!=NULL,"wait cap KV");if(!kv)return;
 CHECK(efs_meta_apply_init(kv,1)==EFS_OK && efs_meta_apply_create_file(kv,&g_at,1,S_IFREG|0600,"wait-cap",&ino)==EFS_OK && efs_meta_apply_get_inode(kv,ino,&row)==EFS_OK && establish(kv,ino,43)==EFS_OK,"wait cap file");
 fill_req(&w,ino,row.generation,EFS_LOCK_FLOCK,EFS_LOCK_EX,0,~(uint64_t)0,EFS_LOCK_OFD,7,43);
 memcpy(w.request.id.client_uuid,w.owner.uuid,EFS_OPID_UUID_LEN);w.request.id.session_epoch=1;w.request.ack=0;
 for(uint64_t i=1;i<=EFS_OPID_REPLY_CACHE;i++){w.request.id.seq=i;CHECK(efs_lock_wait_cancel(kv,&w)==EFS_ERR_AGAIN,"WAIT window takes every unacknowledged sequence");}
 w.request.id.seq=EFS_OPID_REPLY_CACHE+1;
 CHECK(efs_lock_wait_cancel(kv,&w)==EFS_ERR_BUSY,"the first excess request is BUSY");
 struct efs_lock_req o=w;o.request.id.seq=1;
 CHECK(efs_lock_grant(kv,&o)==EFS_OK,"the ordinary window of the session is separate and empty");
 w.request.ack=EFS_OPID_REPLY_CACHE;
 CHECK(efs_lock_wait_cancel(kv,&w)==EFS_ERR_AGAIN,"an ack that covers the window frees it");
 efs_kv_mem_free(kv);
}


/* K227: bytes of A's lock that A releases or replaces are free for B; the rest stay A's. */
static int can(struct efs_kv *kv, efs_ino_t ino, uint64_t gen, uint8_t type, uint64_t s, uint64_t e)
{
    struct efs_lock_req b;
    fill_req(&b, ino, gen, EFS_LOCK_FCNTL, type, s, e, EFS_LOCK_PROC, 2, 2);
    return efs_lock_blocked(kv, &b, NULL) == 0;
}
static void test_partial_unlock_and_replace(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row row;
    struct efs_lock_req a;
    uint64_t g;

    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "p", &ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "row");
    g = row.generation;
    CHECK(establish(kv, ino, 1) == EFS_OK && establish(kv, ino, 2) == EFS_OK, "owners");
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 100, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "A 0-100");

    /* head */
    a.start = 0, a.end = 50;
    CHECK(efs_lock_release(kv, &a) == EFS_OK, "unlock head");
    CHECK(can(kv, ino, g, EFS_LOCK_EX, 0, 50) && !can(kv, ino, g, EFS_LOCK_EX, 50, 100) &&
          !can(kv, ino, g, EFS_LOCK_EX, 49, 51), "head free, tail held");
    /* tail of the rest, then the middle of what is left: 50-100 -> 50-60 and 80-100 */
    a.start = 60, a.end = 80;
    CHECK(efs_lock_release(kv, &a) == EFS_OK, "unlock middle");
    CHECK(!can(kv, ino, g, EFS_LOCK_EX, 50, 60) && can(kv, ino, g, EFS_LOCK_EX, 60, 80) &&
          !can(kv, ino, g, EFS_LOCK_EX, 80, 100) && can(kv, ino, g, EFS_LOCK_EX, 100, 200), "middle free");
    a.start = 90, a.end = 200;
    CHECK(efs_lock_release(kv, &a) == EFS_OK, "unlock tail");
    CHECK(!can(kv, ino, g, EFS_LOCK_EX, 80, 90) && can(kv, ino, g, EFS_LOCK_EX, 90, 100), "tail free");
    CHECK(efs_lock_count(kv, ino, g) == 2, "two records left: 50-60 and 80-90");
    a.start = 0, a.end = ~(uint64_t)0;
    CHECK(efs_lock_release(kv, &a) == EFS_OK && efs_lock_count(kv, ino, g) == 0, "whole release");

    /* downgrade the middle of an exclusive lock: B may read it, not write; the ends stay exclusive */
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 100, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "A ex");
    a.type = EFS_LOCK_SH, a.start = 40, a.end = 60;
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "A downgrade middle");
    CHECK(can(kv, ino, g, EFS_LOCK_SH, 40, 60) && !can(kv, ino, g, EFS_LOCK_EX, 40, 60) &&
          !can(kv, ino, g, EFS_LOCK_SH, 0, 40) && !can(kv, ino, g, EFS_LOCK_SH, 60, 100), "downgrade part");
    CHECK(efs_lock_count(kv, ino, g) == 3, "three records");
    /* upgrade part of the shared middle back: 45-55 exclusive */
    a.type = EFS_LOCK_EX, a.start = 45, a.end = 55;
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "A upgrade part");
    CHECK(can(kv, ino, g, EFS_LOCK_SH, 40, 45) && can(kv, ino, g, EFS_LOCK_SH, 55, 60) &&
          !can(kv, ino, g, EFS_LOCK_SH, 45, 55), "upgrade part");
    /* a same-type request inside an own lock keeps the rest of it */
    a.type = EFS_LOCK_EX, a.start = 10, a.end = 20;
    CHECK(efs_lock_grant(kv, &a) == EFS_OK && !can(kv, ino, g, EFS_LOCK_EX, 0, 10) &&
          !can(kv, ino, g, EFS_LOCK_EX, 30, 40), "same type inside keeps the rest");
    /* a request that joins two own ranges of its type unites them */
    a.type = EFS_LOCK_SH, a.start = 35, a.end = 50;
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "A shared 35-50");
    CHECK(can(kv, ino, g, EFS_LOCK_SH, 35, 50) && !can(kv, ino, g, EFS_LOCK_SH, 34, 36) &&
          !can(kv, ino, g, EFS_LOCK_SH, 50, 55) && can(kv, ino, g, EFS_LOCK_SH, 55, 60) &&
          efs_lock_count(kv, ino, g) == 5, "united shared 35-50, neighbours cut");
    /* B holding a range blocks A's replace of it */
    {
        struct efs_lock_req b;
        a.start = 0, a.end = ~(uint64_t)0;
        CHECK(efs_lock_release(kv, &a) == EFS_OK, "A clear");
        fill_req(&b, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_SH, 20, 30, EFS_LOCK_PROC, 2, 2);
        CHECK(efs_lock_grant(kv, &b) == EFS_OK, "B shared");
        fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 100, EFS_LOCK_PROC, 1, 1);
        CHECK(efs_lock_grant(kv, &a) == EFS_ERR_AGAIN, "A refused over B");
    }
    efs_kv_mem_free(kv);
}

/* K227 review: the cap of EFS_LOCK_CAP records per file and domain counts the records after the request. */
static void test_partial_cap_and_eof(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row row;
    struct efs_lock_req a, b;
    uint64_t g;
    unsigned i;

    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "q", &ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "row");
    g = row.generation;
    CHECK(establish(kv, ino, 1) == EFS_OK && establish(kv, ino, 2) == EFS_OK, "owners");
    /* A: the cap's worth of disjoint records, the first shared, the others exclusive */
    for (i = 0; i < EFS_LOCK_CAP; i++) {
        fill_req(&a, ino, g, EFS_LOCK_FCNTL, i ? EFS_LOCK_EX : EFS_LOCK_SH, 10 * i, 10 * i + 5, EFS_LOCK_PROC, 1, 1);
        CHECK(efs_lock_grant(kv, &a) == EFS_OK, "fill");
    }
    CHECK(efs_lock_count(kv, ino, g) == EFS_LOCK_CAP, "full");
    /* the type of an exact own record changes at the cap: it needs no new slot */
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 5, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "exact type change at the cap");
    CHECK(!can(kv, ino, g, EFS_LOCK_SH, 0, 5) && efs_lock_count(kv, ino, g) == EFS_LOCK_CAP, "now exclusive, same count");
    /* a record more is refused and nothing changes */
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 1000, 1005, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_grant(kv, &a) == EFS_ERR_NOLCK, "one more: ENOLCK");
    CHECK(can(kv, ino, g, EFS_LOCK_EX, 1000, 1005) && efs_lock_count(kv, ino, g) == EFS_LOCK_CAP, "unchanged after ENOLCK");
    /* a type change inside a record needs two more slots: refused, the lock stays whole */
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_SH, 12, 13, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_grant(kv, &a) == EFS_ERR_NOLCK, "split at the cap: ENOLCK");
    CHECK(!can(kv, ino, g, EFS_LOCK_SH, 10, 15) && !can(kv, ino, g, EFS_LOCK_SH, 12, 13) &&
          efs_lock_count(kv, ino, g) == EFS_LOCK_CAP, "the record is whole after ENOLCK");
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, ~(uint64_t)0, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_release(kv, &a) == EFS_OK && efs_lock_count(kv, ino, g) == 0, "clear");

    /* a refused request leaves the owner's older pieces as they were */
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_SH, 0, 10, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "A 0-10");
    a.start = 50, a.end = 60;
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "A 50-60");
    fill_req(&b, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 20, 30, EFS_LOCK_PROC, 2, 2);
    CHECK(efs_lock_grant(kv, &b) == EFS_OK, "B 20-30");
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, 100, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_grant(kv, &a) == EFS_ERR_AGAIN, "A refused over B");
    CHECK(efs_lock_count(kv, ino, g) == 3 && !can(kv, ino, g, EFS_LOCK_EX, 0, 10) && can(kv, ino, g, EFS_LOCK_SH, 0, 10) &&
          !can(kv, ino, g, EFS_LOCK_EX, 50, 60), "A's pieces intact after AGAIN");
    fill_req(&b, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, ~(uint64_t)0, EFS_LOCK_PROC, 2, 2);
    CHECK(efs_lock_release(kv, &b) == EFS_OK, "B clear");
    a.start = 0, a.end = ~(uint64_t)0;
    CHECK(efs_lock_release(kv, &a) == EFS_OK, "A clear");

    /* a lock to the end of the file (l_len 0), released from the middle on */
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 50, ~(uint64_t)0, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "A 50-end");
    a.start = 60;
    CHECK(efs_lock_release(kv, &a) == EFS_OK, "unlock 60-end");
    CHECK(!can(kv, ino, g, EFS_LOCK_EX, 50, 60) && can(kv, ino, g, EFS_LOCK_EX, 60, 70) &&
          can(kv, ino, g, EFS_LOCK_EX, 1000000, ~(uint64_t)0) && efs_lock_count(kv, ino, g) == 1, "50-60 left, the end free");
    efs_kv_mem_free(kv);
}

/* K226: a release names what it covers (order.seq, order.exc); a grant with a later number survives any copy of it. */
static void test_release_order(void)
{
    struct efs_kv *kv = efs_kv_mem_create();
    efs_ino_t ino = 0;
    struct efs_meta_row row;
    struct efs_lock_req a, rel;
    uint64_t g;

    CHECK(efs_meta_apply_init(kv, T0) == EFS_OK, "init");
    CHECK(efs_meta_apply_create_file(kv, &g_at, EFS_ROOT_INO, S_IFREG | 0644, "o", &ino) == EFS_OK, "create");
    CHECK(efs_meta_apply_get_inode(kv, ino, &row) == EFS_OK, "row");
    g = row.generation;
    CHECK(establish(kv, ino, 1) == EFS_OK && establish(kv, ino, 2) == EFS_OK, "owners");
#define GRANT(s0, e0, n) do { fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, s0, e0, EFS_LOCK_PROC, 1, 1); \
    a.order.seq = (n); CHECK(efs_lock_grant(kv, &a) == EFS_OK, "grant " #n); } while (0)
#define RELEASE(upto, ...) do { uint64_t x_[] = {0, __VA_ARGS__}; fill_req(&rel, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 0, ~(uint64_t)0, EFS_LOCK_PROC, 1, 1); \
    rel.order.seq = (upto); rel.order.nexc = (uint32_t)(sizeof(x_) / sizeof(x_[0]) - 1); \
    for (unsigned i_ = 1; i_ < sizeof(x_) / sizeof(x_[0]); i_++) rel.order.exc[i_ - 1] = x_[i_]; \
    CHECK(efs_lock_release(kv, &rel) == EFS_OK, "release " #upto); } while (0)
    /* release(upto=7, except {5}) after grant 5 and grant 3: 5 stays, 3 goes */
    GRANT(0, 10, 3);
    GRANT(20, 30, 5);
    RELEASE(7, 5);
    CHECK(can(kv, ino, g, EFS_LOCK_EX, 0, 10) && !can(kv, ino, g, EFS_LOCK_EX, 20, 30), "7 except {5}: 3 gone, 5 kept");
    /* a grant after the release (8) survives it, and a second copy of the same release changes nothing */
    GRANT(40, 50, 8);
    RELEASE(7, 5);
    CHECK(!can(kv, ino, g, EFS_LOCK_EX, 40, 50) && !can(kv, ino, g, EFS_LOCK_EX, 20, 30), "8 and 5 survive a resend of 7");
    /* the same grant applied after the release (any arrival order) */
    RELEASE(7, 5);
    GRANT(60, 70, 6); /* a waiter drawn before the close, granted after it, named in its exceptions */
    RELEASE(7, 6);
    CHECK(!can(kv, ino, g, EFS_LOCK_EX, 60, 70), "6 kept by {6} after it was granted");
    /* a re-request of a held exact range takes the new number: an older release does not remove it */
    GRANT(40, 50, 9);
    RELEASE(8);
    CHECK(!can(kv, ino, g, EFS_LOCK_EX, 40, 50), "9 survives release 8");
    /* a release with no number (the flock domain, internal callers) covers everything */
    RELEASE(0);
    CHECK(efs_lock_count(kv, ino, g) == 0, "release 0: all");
    /* B1: a grant that overlaps an older record of the owner does not take over its bytes: the part outside the
     * request keeps its number, so the release that names the grant frees it. */
    GRANT(0, 100, 3);
    GRANT(50, 150, 5);
    RELEASE(7, 5);
    CHECK(can(kv, ino, g, EFS_LOCK_EX, 0, 50) && !can(kv, ino, g, EFS_LOCK_EX, 50, 150), "overlap: [0,50) freed, [50,150) kept");
    RELEASE(0);
    /* a request applied late (number 3) over a later one (5): the bytes of 5 stay held by a release made between (4);
     * the cost is that [100,150) also stays until the next release */
    GRANT(0, 100, 5);
    GRANT(50, 150, 3);
    RELEASE(4);
    CHECK(!can(kv, ino, g, EFS_LOCK_EX, 0, 50) && !can(kv, ino, g, EFS_LOCK_EX, 50, 150), "late older request: [0,50) and [50,150) held");
    RELEASE(6);
    CHECK(efs_lock_count(kv, ino, g) == 0, "release 6 frees all");
    /* the same over a record of another type (downgrade by the older request): the number is still the later one */
    GRANT(0, 100, 5);
    {
        struct efs_lock_req sh;
        fill_req(&sh, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_SH, 50, 150, EFS_LOCK_PROC, 1, 1);
        sh.order.seq = 3;
        CHECK(efs_lock_grant(kv, &sh) == EFS_OK, "older SH over a later EX");
    }
    RELEASE(4);
    CHECK(!can(kv, ino, g, EFS_LOCK_EX, 50, 150), "older downgrade keeps the later number");
    RELEASE(0);
    /* another owner's records are never matched */
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 400, 410, EFS_LOCK_PROC, 2, 2);
    a.order.seq = 1;
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "B");
    RELEASE(100);
    fill_req(&rel, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 400, 410, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_blocked(kv, &rel, NULL) == 1, "B untouched by A's release");
    /* the same owner id in another session (a remount restarts the numbers, a fence changes the epoch) is another owner */
    CHECK(establish(kv, ino, 3) == EFS_OK, "session C");
    {uint8_t u4[EFS_OPID_UUID_LEN];uuid_of(u4, 4);CHECK(efs_session_establish(kv, efs_kv_inode_shard(ino), u4, 2) == EFS_OK, "session D, epoch 2");}
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 600, 610, EFS_LOCK_PROC, 1, 3);
    a.order.seq = 1;
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "C: same id, other session uuid");
    fill_req(&a, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 700, 710, EFS_LOCK_PROC, 1, 4);
    a.owner.epoch = 2;
    a.order.seq = 1;
    CHECK(efs_lock_grant(kv, &a) == EFS_OK, "D: same id, epoch 2");
    RELEASE(100);
    fill_req(&rel, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 600, 610, EFS_LOCK_PROC, 1, 1);
    CHECK(efs_lock_blocked(kv, &rel, NULL) == 1, "an old session's release does not remove another session's lock (uuid)");
    rel.start = 700;
    rel.end = 710;
    CHECK(efs_lock_blocked(kv, &rel, NULL) == 1, "nor a session of epoch 2's");
    /* a partial release cuts only what it covers: pieces keep their numbers */
    GRANT(0, 100, 20);
    GRANT(200, 300, 30);
    fill_req(&rel, ino, g, EFS_LOCK_FCNTL, EFS_LOCK_EX, 40, 60, EFS_LOCK_PROC, 1, 1);
    rel.order.seq = 25;
    CHECK(efs_lock_release(kv, &rel) == EFS_OK, "unlock 40-60 at 25");
    CHECK(can(kv, ino, g, EFS_LOCK_EX, 40, 60) && !can(kv, ino, g, EFS_LOCK_EX, 0, 40) && !can(kv, ino, g, EFS_LOCK_EX, 60, 100), "cut");
    RELEASE(25);
    CHECK(can(kv, ino, g, EFS_LOCK_EX, 0, 100) && !can(kv, ino, g, EFS_LOCK_EX, 200, 300), "25 removes the cut pieces (20), not 30");
    efs_kv_mem_free(kv);
}

int main(void)
{
    test_partial_unlock_and_replace();
    test_partial_cap_and_eof();
    test_release_order();
    test_rejection_floor();
    test_wait_window_real_session();
    test_wait_window_cap();
    test_conflict_and_domains();
    test_cap_and_drop();
    test_atomic_final_close();
    if (failures) {
        fprintf(stderr, "test_lock: %d failure(s)\n", failures);
        return 1;
    }
    printf("test_lock: OK\n");
    return 0;
}
