/* Transactional APPEND completion. Reuse the applied-state state machine to
 * capture exact replacement images, rather than duplicating its frontier,
 * hole and DONE-row cleanup rules. The capture KV never mutates its base. */
#include "efs/meta_apply.h"
#include "efs/session.h"
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

/* Capture the shard's local session row as the owner's EXCL comparison
 * image and authorize the request from those exact bytes (K5, I23). The
 * caller's earlier efs_session_accept read is not the image: a FENCE_LOC
 * can land between the two reads, and a CAS against the fenced row would
 * succeed. The rules are efs_session_accept's: a missing row or another
 * established epoch is UNREGISTERED, an epoch below the floor or below the
 * established epoch is FENCED. A fence after this capture fails the owner
 * PREPARE instead (the row differs); one after the PREPARE waits on the
 * standing shared guard (K132: the host prepares the unchanged image as an
 * exact-value guard, not as an exclusive intent). */
static int session_owner_capture(struct efs_kv *kv,uint32_t shard,
    const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,
    uint8_t *key,uint32_t *klen,uint8_t image[EFS_SESS_LOCAL_VAL],uint32_t *image_len)
{
    *image_len=EFS_SESS_LOCAL_VAL;
    int rc=efs_kv_key_sess_local(shard,uuid,key,klen);
    if(rc==EFS_OK)rc=efs_kv_get(kv,key,*klen,image,image_len);
    if(rc==EFS_ERR_NOT_FOUND)return EFS_ERR_UNREGISTERED;
    if(rc!=EFS_OK)return rc;
    if(*image_len!=EFS_SESS_LOCAL_VAL)return EFS_ERR_PROTO;
    uint32_t established=0,floor=0;
    for(unsigned i=0;i<4;i++) {established=established<<8|image[i];floor=floor<<8|image[4+i];}
    if(epoch<floor || epoch<established)return EFS_ERR_FENCED;
    if(established!=epoch)return EFS_ERR_UNREGISTERED;
    return EFS_OK;
}

struct append_owner_context {
    const struct efs_meta_append_ops *ops;
    void *ctx;
    struct efs_meta_append_image owner;
    unsigned first;
};
static int append_owner_prepare(void *user,const struct efs_txid *tx,
    const struct efs_txn_parts *parts,const struct efs_meta_append_image *image)
{
    struct append_owner_context *c=user;int rc=EFS_OK;
    if(c->first) {c->first=0;rc=c->ops->prepare(c->ctx,tx,parts,&c->owner);}
    return rc==EFS_OK?c->ops->prepare(c->ctx,tx,parts,image):rc;
}
static int append_owner_decide(void *user,const struct efs_txid *tx,
    const struct efs_txn_parts *parts,int decision)
{struct append_owner_context *c=user;return c->ops->decide(c->ctx,tx,parts,decision);}
static int append_owner_resolve(void *user,const struct efs_txid *tx,
    const struct efs_txn_parts *parts,int decision)
{struct append_owner_context *c=user;return c->ops->resolve(c->ctx,tx,parts,decision);}
int efs_meta_execute_append_owned(struct efs_kv *kv,const struct efs_meta_append_plan *plan,
    const struct efs_opid_req *q,const struct efs_txid *tx,
    const struct efs_meta_append_ops *ops,void *ctx)
{
    if(!kv || !plan || !q || !efs_opid_req_valid(q) || !tx || !ops ||
       !ops->prepare || !ops->decide || !ops->resolve)return EFS_ERR_INVAL;
    if(!plan->count)return EFS_OK;
    if(plan->count<4 || plan->images[2].klen!=31 ||
       memcmp(plan->images[2].key+11,q->id.client_uuid,16) ||
       ((uint32_t)plan->images[2].key[27]<<24 | (uint32_t)plan->images[2].key[28]<<16 |
        (uint32_t)plan->images[2].key[29]<<8 | plan->images[2].key[30])!=q->id.session_epoch)
        return EFS_ERR_INVAL;
    uint32_t shard=((uint32_t)plan->images[0].key[0]<<8)|plan->images[0].key[1];
    int rc=efs_session_accept(kv,shard,q->id.client_uuid,q->id.session_epoch);
    if(rc!=EFS_OK)return rc;
    struct append_owner_context c={.ops=ops,.ctx=ctx,.first=1};
    rc=session_owner_capture(kv,shard,q->id.client_uuid,q->id.session_epoch,
        c.owner.key,&c.owner.klen,c.owner.expected,&c.owner.expected_len);
    if(rc!=EFS_OK)return rc;
    c.owner.op=EFS_TXN_PUT;c.owner.new_len=EFS_SESS_LOCAL_VAL;
    memcpy(c.owner.value,c.owner.expected,EFS_SESS_LOCAL_VAL);
    const struct efs_meta_append_ops owned_ops={append_owner_prepare,append_owner_decide,append_owner_resolve};
    return efs_meta_execute_append(plan,tx,&owned_ops,&c);
}

/* Regular-file mtime (utimens) owned by a session (K5). The inode shard's
 * local session row is prepared first with an unchanged exact image, as a
 * shared exact-value guard (K132), so a FENCE_LOC that lands before makes the
 * PREPARE fail its CAS, and one that lands after waits on the guard. */
struct mtime_owner_context {
    const struct efs_meta_mtime_ops *ops;
    void *ctx;
    struct efs_meta_mtime_image owner, receipt;
    unsigned first, record;
};
static int mtime_owner_prepare(void *user,const struct efs_txid *tx,
    const struct efs_txn_parts *parts,const struct efs_meta_mtime_image *image)
{
    struct mtime_owner_context *c=user;int rc=EFS_OK;
    if(c->first) {
        c->first=0;rc=c->ops->prepare(c->ctx,tx,parts,&c->owner);
        if(rc==EFS_OK && c->record)rc=c->ops->prepare(c->ctx,tx,parts,&c->receipt);
    }
    return rc==EFS_OK?c->ops->prepare(c->ctx,tx,parts,image):rc;
}
static int mtime_owner_decide(void *user,const struct efs_txid *tx,
    const struct efs_txn_parts *parts,int decision)
{struct mtime_owner_context *c=user;return c->ops->decide(c->ctx,tx,parts,decision);}
static int mtime_owner_resolve(void *user,const struct efs_txid *tx,
    const struct efs_txn_parts *parts,int decision)
{struct mtime_owner_context *c=user;return c->ops->resolve(c->ctx,tx,parts,decision);}
static int mtime_execute_owned(struct efs_kv *kv,const struct efs_meta_mtime_plan *plan,
    const struct efs_opid *id,const struct efs_opid_req *q,const struct efs_txid *tx,
    const struct efs_meta_mtime_ops *ops,void *ctx)
{
    if(!kv || !plan || !id || !tx || !ops || !ops->prepare || !ops->decide ||
       !ops->resolve || !plan->count)return EFS_ERR_INVAL;
    uint32_t shard=((uint32_t)plan->images[0].key[0]<<8)|plan->images[0].key[1];
    int rc=efs_session_accept(kv,shard,id->client_uuid,id->session_epoch);
    if(rc!=EFS_OK)return rc;
    struct mtime_owner_context c={.ops=ops,.ctx=ctx,.first=1};
    if(q) {
        if(!efs_opid_req_valid(q) || !q->id.session_epoch || q->ack>=q->id.seq ||
           plan->images[0].klen!=11 || plan->images[0].key[2]!=EFS_KV_KIND_INODE)return EFS_ERR_INVAL;
        rc=efs_kv_key_opid(shard,q->id.client_uuid,q->id.session_epoch,c.receipt.key,&c.receipt.klen);
        /* The pending check comes before the probe: a RESOLVE between them is then seen by the probe (K218). */
        if(rc==EFS_OK)rc=efs_txn_opid_busy(kv,c.receipt.key,c.receipt.klen,q->id.seq);
        if(rc!=EFS_OK)return rc;
        struct efs_opid_reply reply={0};
        rc=efs_meta_apply_opid_probe(kv,shard,&q->id,&reply);
        if(rc<0)return rc;
        if(rc)return reply.rc;
        uint8_t window[EFS_OPID_VAL_MAX],folded[EFS_OPID_VAL_MAX];
        uint32_t bytes=sizeof(folded),cur=sizeof(window);
        rc=efs_kv_get(kv,c.receipt.key,c.receipt.klen,window,&cur);
        if(rc==EFS_ERR_NOT_FOUND){rc=EFS_OK;cur=0;}
        if(rc!=EFS_OK)return rc;
        reply.rc=EFS_OK;reply.ino=efs_load_be64(plan->images[0].key+3);
        /* K114: refused unless the window can record it. Receipts still pending are not in the window; they fit
         * with this one as long as no seq is more than the reply cache past its ack (the mount's id window). */
        if(q->id.seq-q->ack>EFS_OPID_REPLY_CACHE)return EFS_ERR_BUSY;
        rc=efs_opid_fold(window,cur,q->id.client_uuid,q->id.session_epoch,q,&reply,folded,&bytes);
        if(rc==EFS_ERR_NOMEM)return EFS_ERR_BUSY;
        if(rc!=EFS_OK)return rc;
        efs_txn_encode_opid(c.receipt.value,q,&reply);
        c.receipt.new_len=EFS_TXN_REDUCE_OPID_WIRE;c.receipt.expected_len=EFS_TXN_ABSENT;
        c.receipt.reduce=1;c.record=1;
    }
    rc=session_owner_capture(kv,shard,id->client_uuid,id->session_epoch,
        c.owner.key,&c.owner.klen,c.owner.expected,&c.owner.expected_len);
    if(rc!=EFS_OK)return rc;
    c.owner.new_len=EFS_SESS_LOCAL_VAL;
    memcpy(c.owner.value,c.owner.expected,EFS_SESS_LOCAL_VAL);
    const struct efs_meta_mtime_ops owned={mtime_owner_prepare,mtime_owner_decide,mtime_owner_resolve};
    return efs_meta_execute_mtime(plan,tx,&owned,&c);
}

int efs_meta_execute_mtime_owned(struct efs_kv *kv,const struct efs_meta_mtime_plan *plan,
    const struct efs_opid *id,const struct efs_txid *tx,
    const struct efs_meta_mtime_ops *ops,void *ctx)
{return mtime_execute_owned(kv,plan,id,NULL,tx,ops,ctx);}
int efs_meta_execute_mtime_identified(struct efs_kv *kv,const struct efs_meta_mtime_plan *plan,
    const struct efs_opid_req *q,const struct efs_txid *tx,
    const struct efs_meta_mtime_ops *ops,void *ctx)
{
    if(!q)return EFS_ERR_INVAL;
    return mtime_execute_owned(kv,plan,&q->id,q,tx,ops,ctx);
}

struct finish_image {
    uint8_t key[EFS_KV_KEY_MAX];
    uint32_t klen, expected_len, new_len;
    int op, changed;
    uint8_t *expected, *replacement;
};
struct finish_capture {
    struct efs_kv *base;
    struct finish_image *images;
    uint32_t count, capacity, mutations;
    efs_ino_t close_ino,release_ino; /* release_ino: a reservation of it is taken back (K191) */
    uint64_t release_gen,release_epoch,release_off;
    int release_bounded; /* a lower reservation stays OPEN, so pins are checked again (K211) */
    int refused; /* finish_execute: the refused PREPARE's rc (COMMIT never proposed) */
};
static int finish_data_key(const uint8_t *key,uint32_t n)
{
    if(n<11)return 0;
    return key[2]==EFS_KV_KIND_INODE || key[2]==EFS_KV_KIND_LANE ||
           key[2]==EFS_KV_KIND_APPEND_CUR || key[2]==EFS_KV_KIND_APPEND_RSV ||
           key[2]==EFS_KV_KIND_CLOSE_STEP;
}
static int finish_record(struct finish_capture *c,const uint8_t *key,uint32_t n,
                           const uint8_t *value,uint32_t length,uint32_t *slot)
{
    if(n>EFS_KV_KEY_MAX || (length!=EFS_TXN_ABSENT && length>EFS_OPID_VAL_MAX))
        return EFS_ERR_INVAL;
    for(uint32_t i=0;i<c->count;++i) {
        struct finish_image *im=&c->images[i];
        if(im->klen!=n || memcmp(im->key,key,n))continue;
        if(im->expected_len!=length ||
           (length!=EFS_TXN_ABSENT && length && memcmp(im->expected,value,length)))
            return EFS_ERR_BUSY; /* source moved while collecting */
        *slot=i;return EFS_OK;
    }
    if(c->count>=2*(EFS_META_LANES+5))return EFS_ERR_OVERFLOW;
    if(c->count==c->capacity) {
        uint32_t cap=c->capacity?c->capacity*2:16;
        if(cap>2*(EFS_META_LANES+5))
            cap=2*(EFS_META_LANES+5);
        size_t bytes=(size_t)cap*sizeof(*c->images);
        if(cap<c->capacity || bytes/sizeof(*c->images)!=cap)return EFS_ERR_NOMEM;
        struct finish_image *images=realloc(c->images,bytes);
        if(!images)return EFS_ERR_NOMEM;
        c->images=images;c->capacity=cap;
    }
    struct finish_image *im=&c->images[c->count];memset(im,0,sizeof(*im));
    memcpy(im->key,key,n);im->klen=n;im->expected_len=length;
    im->op=length==EFS_TXN_ABSENT?EFS_TXN_DEL:EFS_TXN_PUT;
    im->new_len=length==EFS_TXN_ABSENT?0:length;
    if(length!=EFS_TXN_ABSENT && length) {
        im->expected=malloc(length);if(!im->expected)return EFS_ERR_NOMEM;
        memcpy(im->expected,value,length);
    }
    *slot=c->count++;return EFS_OK;
}
static int finish_get(void *ctx,const uint8_t *key,uint32_t n,uint8_t *value,uint32_t *length)
{
    struct finish_capture *c=ctx;
    /* Later completions see the earlier planned cursor/frontier, but every
     * PREPARE still compares against the original durable source image. */
    for(uint32_t i=0;i<c->count;++i) {
        struct finish_image *im=&c->images[i];
        if(!im->changed || im->klen!=n || memcmp(im->key,key,n))continue;
        if(im->op==EFS_TXN_DEL)return EFS_ERR_NOT_FOUND;
        if(*length<im->new_len){*length=im->new_len;return EFS_ERR_OVERFLOW;}
        if(im->new_len)memcpy(value,im->replacement,im->new_len);
        *length=im->new_len;return EFS_OK;
    }
    int rc=efs_kv_get(c->base,key,n,value,length);
    if((rc==EFS_OK || rc==EFS_ERR_NOT_FOUND) && finish_data_key(key,n)) {
        uint32_t slot;
        int saved=finish_record(c,key,n,value,rc==EFS_OK?*length:EFS_TXN_ABSENT,&slot);
        if(saved!=EFS_OK)return saved;
    }
    return rc;
}
struct finish_scan_overlay {
    struct finish_capture *capture;
    int (*callback)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t);
    void *user;
};
static int finish_scan_row(void *ctx,const uint8_t *key,uint32_t kl,
    const uint8_t *value,uint32_t vl)
{
    struct finish_scan_overlay *s=ctx;
    for(uint32_t i=0;i<s->capture->count;++i) {
        struct finish_image *im=&s->capture->images[i];
        if(!im->changed || im->klen!=kl || memcmp(im->key,key,kl))continue;
        if(im->op==EFS_TXN_DEL)return 0;
        return s->callback(s->user,key,kl,im->replacement,im->new_len);
    }
    return s->callback(s->user,key,kl,value,vl);
}
static int finish_scan(void *ctx,const uint8_t *prefix,uint32_t n,
                         int (*callback)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t),void *user)
{
    struct finish_capture *c=ctx;
    /* The captured cursor and inode guard own reservation-set changes.
     * Materialized cursor reads and scans must stay in the same domain. */
    struct finish_scan_overlay scan={c,callback,user};
    return efs_kv_scan_prefix(c->base,prefix,n,finish_scan_row,&scan);
}
static int finish_scan_from(void *ctx,const uint8_t *prefix,uint32_t n,
                              const uint8_t *start,uint32_t sn,
                              int (*callback)(void *,const uint8_t *,uint32_t,const uint8_t *,uint32_t),void *user)
{
    struct finish_capture *c=ctx;
    struct finish_scan_overlay scan={c,callback,user};
    return efs_kv_scan_from(c->base,prefix,n,start,sn,finish_scan_row,&scan);
}
static int finish_batch(void *ctx,const struct efs_kv_item *items,uint32_t count)
{
    struct finish_capture *c=ctx;
    if(!count)return EFS_ERR_INVAL;
    for(uint32_t i=0;i<count;++i) {
        const struct efs_kv_item *q=&items[i];
        uint8_t old[EFS_OPID_VAL_MAX];uint32_t n=sizeof(old),slot;
        if(!finish_data_key(q->key,q->klen) ||
           (q->op!=EFS_KV_PUT && q->op!=EFS_KV_DEL) || q->vlen>sizeof(old))return EFS_ERR_INVAL;
        for(slot=0;slot<c->count;++slot)
            if(c->images[slot].klen==q->klen && !memcmp(c->images[slot].key,q->key,q->klen))break;
        if(slot==c->count) {
            int rc=efs_kv_get(c->base,q->key,q->klen,old,&n);
            if(rc!=EFS_OK && rc!=EFS_ERR_NOT_FOUND)return rc;
            rc=finish_record(c,q->key,q->klen,old,rc==EFS_OK?n:EFS_TXN_ABSENT,&slot);
            if(rc!=EFS_OK)return rc;
        }
        struct finish_image *im=&c->images[slot];
        free(im->replacement);im->replacement=NULL;
        im->op=q->op==EFS_KV_PUT?EFS_TXN_PUT:EFS_TXN_DEL;
        im->new_len=q->op==EFS_KV_PUT?q->vlen:0;
        if(im->new_len) {
            im->replacement=malloc(im->new_len);if(!im->replacement)return EFS_ERR_NOMEM;
            memcpy(im->replacement,q->val,im->new_len);
        }
        im->changed=1;
    }
    c->mutations+=count;return EFS_OK;
}
static int finish_execute(struct finish_capture *capture,const struct efs_txid *t,
                            const struct efs_meta_append_ops *ops,void *ctx)
{
    struct finish_capture c=*capture;
    struct efs_txn_parts parts={0};
    int rc=EFS_OK;
    /* The first read is the inode. Freeze it before any cursor or lane,
     * preventing activation, legacy reserve/resolve and truncate races. */
    if(!c.count || c.images[0].klen!=11 ||
       c.images[0].key[2]!=(c.close_ino?EFS_KV_KIND_CLOSE_STEP:EFS_KV_KIND_INODE)) {
        rc=EFS_ERR_INVAL;goto out;
    }
    if(c.count>EFS_META_LANES+4+EFS_META_APPEND_COMPLETE_MAX+(c.close_ino!=0))
        {rc=EFS_ERR_INVAL;goto out;}
    for(uint32_t i=0;i<c.count;++i) {
        struct finish_image *im=&c.images[i];
        if(memcmp(im->key+3,c.images[0].key+3,8)){rc=EFS_ERR_INVAL;goto out;}
        uint32_t shard=((uint32_t)im->key[0]<<8)|im->key[1],j;
        for(j=0;j<parts.n;++j)if(parts.shard[j]==shard)break;
        if(j==parts.n) {
            if(parts.n==EFS_TXN_MAX_PART){rc=EFS_ERR_INVAL;goto out;}
            parts.shard[parts.n++]=shard;
        }
    }
    for(uint32_t i=0;i<c.count;++i) {
        struct finish_image *im=&c.images[i];struct efs_meta_append_image q={0};
        memcpy(q.key,im->key,im->klen);q.klen=im->klen;
        q.op=im->op;q.expected_len=im->expected_len;q.new_len=im->new_len;
        if(im->expected_len!=EFS_TXN_ABSENT && im->expected_len)
            memcpy(q.expected,im->expected,im->expected_len);
        if(im->new_len)memcpy(q.value,im->replacement?im->replacement:im->expected,im->new_len);
        rc=ops->prepare(ctx,t,&parts,&q);
        if(rc==EFS_OK && !i && c.close_ino) {
            /* Deferred OPEN/CLOSE checks this prepared obligation. A lease
             * acquired after capture but before PREPARE must stop cleanup. */
            int held=efs_lease_any(c.base,c.close_ino,
                (uint64_t)q.expected[0]<<56 | (uint64_t)q.expected[1]<<48 |
                (uint64_t)q.expected[2]<<40 | (uint64_t)q.expected[3]<<32 |
                (uint64_t)q.expected[4]<<24 | (uint64_t)q.expected[5]<<16 |
                (uint64_t)q.expected[6]<<8 | q.expected[7]);
            rc=held<0?held:held?EFS_ERR_BUSY:EFS_OK;
        }
        /* K191, K211: a publication staged or pinned since the plan may reach into the released range and commit after
         * it. Every lane and the inode row are prepared now, so no further one can be staged or pinned; the retry sees
         * it and leaves a hole. */
        if(rc==EFS_OK && i+1==c.count && c.release_ino) {
            rc=efs_meta_pub_staged_past(c.base,c.release_ino,c.release_gen,c.release_off);
            if(rc==EFS_OK && c.release_bounded)
                rc=efs_meta_pub_claimed_past(c.base,c.release_ino,c.release_gen,c.release_epoch,c.release_off);
        }
        if(rc!=EFS_OK) {
            capture->refused=rc;
            int aborted=ops->decide(ctx,t,&parts,EFS_TXN_ABORT);
            if(aborted!=EFS_OK)rc=aborted;
            else (void)ops->resolve(ctx,t,&parts,EFS_TXN_ABORT);
            goto out;
        }
    }
    rc=ops->decide(ctx,t,&parts,EFS_TXN_COMMIT);
    if(rc==EFS_OK)rc=ops->resolve(ctx,t,&parts,EFS_TXN_COMMIT);
    /* A failed COMMIT acknowledgement is ambiguous, never an ABORT. */
out:
    return rc;
}

static void finish_free(struct finish_capture *c)
{
    for(uint32_t i=0;i<c->count;++i){free(c->images[i].expected);free(c->images[i].replacement);}
    free(c->images);
}
int efs_meta_finish_append_batch(struct efs_kv *kv,efs_ino_t ino,
                            const uint64_t *offsets,uint32_t count,
                            int outcome,const struct efs_txid *t,
                            const struct efs_meta_append_ops *ops,void *ctx)
{
    struct finish_capture c={.base=kv};
    const struct efs_kv_ops capture_ops={.get=finish_get,.scan_prefix=finish_scan,.scan_from=finish_scan_from};
    struct efs_kv capture={.ops=&capture_ops,.ctx=&c};
    if(!kv || !ino || !offsets || !count || count>EFS_META_APPEND_COMPLETE_MAX ||
       !t || !ops || !ops->prepare || !ops->decide || !ops->resolve)
        return EFS_ERR_INVAL;
    int rc=EFS_OK;
    /* Completion only changes existing reservation keys: scans can overlay
     * replacements in their original ordering without an insertion merge. */
    for(uint32_t i=0;i<count && rc==EFS_OK;++i)
        rc=efs_meta_collect_append_completion(&capture,ino,offsets[i],outcome,finish_batch,&c);
    if(rc==EFS_OK && c.mutations)rc=finish_execute(&c,t,ops,ctx);
    finish_free(&c);return rc;
}
int efs_meta_finish_append(struct efs_kv *kv,efs_ino_t ino,uint64_t offset,
    int outcome,const struct efs_txid *tx,const struct efs_meta_append_ops *ops,void *ctx)
{return efs_meta_finish_append_batch(kv,ino,&offset,1,outcome,tx,ops,ctx);}

int efs_meta_finish_append_batch_owned(struct efs_kv *kv, efs_ino_t ino,
    const uint64_t *offsets,uint32_t count,
    int outcome, const struct efs_opid *id, const struct efs_txid *tx,
    const struct efs_meta_append_ops *ops, void *ctx)
{
    struct efs_opid_req q = {0};
    if (id) q.id = *id;
    q.id.seq = 1; /* Session ownership guard, not a new operation receipt. */
    if (!kv || !ino || !offsets || !count || count>EFS_META_APPEND_COMPLETE_MAX ||
        !id || !id->session_epoch || !efs_opid_req_valid(&q) ||
        !tx || !ops || !ops->prepare || !ops->decide || !ops->resolve)
        return EFS_ERR_INVAL;
    uint32_t shard = efs_kv_inode_shard(ino);
    int rc = efs_session_accept(kv, shard, id->client_uuid, id->session_epoch);
    if (rc != EFS_OK) return rc;
    struct append_owner_context c = {.ops=ops, .ctx=ctx, .first=1};
    rc = session_owner_capture(kv, shard, id->client_uuid, id->session_epoch,
        c.owner.key, &c.owner.klen, c.owner.expected, &c.owner.expected_len);
    if (rc != EFS_OK) return rc;
    c.owner.op = EFS_TXN_PUT; c.owner.new_len = EFS_SESS_LOCAL_VAL;
    memcpy(c.owner.value, c.owner.expected, EFS_SESS_LOCAL_VAL);
    const struct efs_meta_append_ops owned_ops = {
        append_owner_prepare, append_owner_decide, append_owner_resolve};
    return efs_meta_finish_append_batch(kv, ino, offsets, count, outcome, tx, &owned_ops, &c);
}
int efs_meta_finish_append_owned(struct efs_kv *kv,efs_ino_t ino,uint64_t offset,
    int outcome,const struct efs_opid *id,const struct efs_txid *tx,
    const struct efs_meta_append_ops *ops,void *ctx)
{return efs_meta_finish_append_batch_owned(kv,ino,&offset,1,outcome,id,tx,ops,ctx);}

/* A PREPARE refused with BUSY or STALE (a concurrent append took a lock or
 * a guard) ends the transaction before COMMIT is ever proposed: a definite
 * no-op, whatever the coordinator's own DECIDE ABORT answered (a failed one
 * is finished by the server's ABORT finisher or recovery; K42 saw it on a
 * five-member loopback). BUSY with *wait ABORTED. Any other refusal and
 * every COMMIT keep their own result. */
__thread const char *efs_meta_append_cleanup_why;
static int finish_refusal(const struct finish_capture *c,int rc,unsigned *wait)
{
    efs_meta_append_cleanup_why=c->refused?"prepare":"commit";
    if(rc!=EFS_OK && (c->refused==EFS_ERR_BUSY || c->refused==EFS_ERR_STALE)) {
        *wait=EFS_META_APPEND_WAIT_ABORTED;return EFS_ERR_BUSY;
    }
    return rc;
}

/* wait (K42, revoked-session cleanup only): name a no-op BUSY; NULL keeps
 * every result exactly as the other callers expect it. */
static int retire_barriers(struct efs_kv *kv,efs_ino_t ino,
    const struct efs_opid *id,const struct efs_txid *tx,
    const struct efs_meta_append_ops *ops,void *ctx,unsigned *wait)
{
    if(!kv || !ino || !tx || !ops || !ops->prepare || !ops->decide ||
       !ops->resolve)return EFS_ERR_INVAL;
    struct finish_capture capture={.base=kv};
    const struct efs_kv_ops capture_ops={.get=finish_get};
    struct efs_kv reader={.ops=&capture_ops,.ctx=&capture};
    int rc=efs_meta_collect_append_barrier_retirement(&reader,ino,finish_batch,&capture);
    /* A reservation opened after the caller's state read. */
    if(rc==EFS_ERR_BUSY && wait)*wait=EFS_META_APPEND_WAIT_OPEN;
    if(wait)efs_meta_append_cleanup_why="barrier-collect";
    struct append_owner_context owner={.ops=ops,.ctx=ctx,.first=1};
    const struct efs_meta_append_ops owned_ops={append_owner_prepare,append_owner_decide,append_owner_resolve};
    if(rc==EFS_OK && capture.mutations && id) {
        uint32_t shard=efs_kv_inode_shard(ino);
        struct efs_opid_req q={.id=*id};q.id.seq=1;
        if(!efs_opid_req_valid(&q) || !id->session_epoch)rc=EFS_ERR_INVAL;
        if(rc==EFS_OK)rc=efs_session_accept(kv,shard,id->client_uuid,id->session_epoch);
        if(rc==EFS_OK)rc=session_owner_capture(kv,shard,id->client_uuid,id->session_epoch,
            owner.owner.key,&owner.owner.klen,owner.owner.expected,&owner.owner.expected_len);
        if(rc==EFS_OK) {
            owner.owner.op=EFS_TXN_PUT;owner.owner.new_len=EFS_SESS_LOCAL_VAL;
            memcpy(owner.owner.value,owner.owner.expected,EFS_SESS_LOCAL_VAL);
        }
    }
    if(rc==EFS_OK && capture.mutations) {
        rc=finish_execute(&capture,tx,id?&owned_ops:ops,id?(void *)&owner:ctx);
        if(wait)rc=finish_refusal(&capture,rc,wait);
    }
    finish_free(&capture);return rc;
}

int efs_meta_retire_append_barriers(struct efs_kv *kv,efs_ino_t ino,
    const struct efs_opid *id,const struct efs_txid *tx,
    const struct efs_meta_append_ops *ops,void *ctx)
{
    return retire_barriers(kv,ino,id,tx,ops,ctx,NULL);
}


/* K42: the inode is gone, so REAP_MULTI owes the rows of every session on
 * it, but its only driver is the group leader's GC pass, one queue for every
 * dead inode of the cluster: a revoke that waited for it spent its whole
 * budget behind that queue. This session's own rows (its receipt and its
 * reservations, one transaction of at most APPEND_DEAD_PAGE) need no reaper:
 * delete them here, guarded by the inode's absence. REAP_MULTI deletes the
 * same keys from its list later; a key that is already gone is not an error
 * there. Other sessions' rows stay with the reaper. Rows the reaper took
 * first are progress too: no transaction when none is left. */
#define APPEND_DEAD_PAGE 11 /* dead rows per transaction, beside the inode image */
struct dead_scan {struct finish_capture *capture;const uint8_t *uuid;uint32_t epoch,count;int rc;};
static int dead_row(void *user,const uint8_t *key,uint32_t kl,const uint8_t *val,uint32_t vl)
{
    struct dead_scan *s=user;uint32_t epoch=0,slot;const uint8_t *owner;
    if(key[2]==EFS_KV_KIND_APPEND_RSV) {
        if(kl!=27 || vl!=48 || val[44]>1){s->rc=EFS_ERR_PROTO;return 1;}
        owner=val+16;for(unsigned i=32;i<36;i++)epoch=epoch<<8|val[i];
    } else {
        if(kl!=31 || !vl || vl>EFS_OPID_VAL_MAX){s->rc=EFS_ERR_PROTO;return 1;}
        owner=key+11;for(unsigned i=27;i<31;i++)epoch=epoch<<8|key[i];
    }
    if(memcmp(owner,s->uuid,16) || epoch!=s->epoch)return 0;
    s->rc=finish_record(s->capture,key,kl,val,vl,&slot);
    if(s->rc!=EFS_OK)return 1;
    s->capture->images[slot].op=EFS_TXN_DEL;s->capture->images[slot].new_len=0;
    return ++s->count==APPEND_DEAD_PAGE;
}
static int retire_dead(struct finish_capture *c,efs_ino_t ino,
    const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,const struct efs_txid *tx,
    const struct efs_meta_append_ops *ops,void *ctx,unsigned *progress,unsigned *wait)
{
    const struct efs_kv_ops capture_ops={.get=finish_get};
    struct efs_kv capture={.ops=&capture_ops,.ctx=c};
    struct efs_meta_row row;
    *progress=0;efs_meta_append_cleanup_why="dead-capture";
    /* First read: finish_execute freezes the (absent) inode as image 0. */
    int rc=efs_meta_apply_get_inode(&capture,ino,&row);
    if(rc==EFS_OK)return EFS_ERR_BUSY; /* re-created: not a certified no-op */
    if(rc!=EFS_ERR_NOT_FOUND)return rc;
    struct dead_scan scan={.capture=c,.uuid=uuid,.epoch=epoch};
    uint8_t prefix[EFS_KV_KEY_MAX];uint32_t plen;
    rc=efs_kv_key_inode(efs_kv_inode_shard(ino),ino,prefix,&plen);
    static const uint8_t kinds[2]={EFS_KV_KIND_APPEND_RSV,EFS_KV_KIND_APPEND_RECEIPT};
    for(unsigned k=0;k<2 && rc==EFS_OK && scan.count<APPEND_DEAD_PAGE;k++) {
        prefix[2]=kinds[k]; /* all generations: the inode row is gone */
        rc=efs_kv_scan_prefix(c->base,prefix,plen,dead_row,&scan);
        if(rc==1)rc=EFS_OK;
        if(rc==EFS_OK)rc=scan.rc;
    }
    if(rc==EFS_OK && !scan.count){*progress=1;return EFS_OK;} /* the reaper took them */
    if(rc==EFS_OK)rc=finish_refusal(c,finish_execute(c,tx,ops,ctx),wait);
    if(rc==EFS_OK)*progress=scan.count;
    return rc;
}

static int finish_take_back(struct efs_kv *kv,efs_ino_t ino,uint64_t generation,
    uint64_t offset,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,int wait_stage,
    const struct efs_txid *t,const struct efs_meta_append_ops *ops,void *ctx,
    unsigned *wait);

int efs_meta_finish_append_fenced(struct efs_kv *kv,efs_ino_t ino,uint64_t generation,
    uint64_t offset,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,
    const struct efs_txid *t,const struct efs_meta_append_ops *ops,void *ctx,
    unsigned *wait)
{
    if(!kv || !ino || !generation || !uuid || !epoch || !t || !ops || !wait ||
       !ops->prepare || !ops->decide || !ops->resolve)return EFS_ERR_INVAL;
    *wait=EFS_META_APPEND_WAIT_NONE;efs_meta_append_cleanup_why="floor";
    int rc=efs_session_cleanup_floor(kv,efs_kv_inode_shard(ino),uuid,epoch);
    if(rc!=EFS_OK)return rc;
    return finish_take_back(kv,ino,generation,offset,uuid,epoch,0,t,ops,ctx,wait);
}

/* The row at offset of (uuid, epoch) is taken back, or completes as a hole. The caller proves the owner never
 * publishes into it: its epoch is superseded, or it dropped the bytes itself (K625). Every captured row is compared
 * exactly in the transaction. */
static int finish_take_back(struct efs_kv *kv,efs_ino_t ino,uint64_t generation,
    uint64_t offset,const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,int wait_stage,
    const struct efs_txid *t,const struct efs_meta_append_ops *ops,void *ctx,
    unsigned *wait)
{
    efs_meta_append_cleanup_why="capture";
    struct finish_capture c={.base=kv};
    const struct efs_kv_ops capture_ops={.get=finish_get,.scan_prefix=finish_scan,.scan_from=finish_scan_from};
    struct efs_kv capture={.ops=&capture_ops,.ctx=&c};
    struct efs_meta_row row;
    int rc=efs_meta_apply_get_inode(&capture,ino,&row);
    if(rc==EFS_ERR_NOT_FOUND) {
        unsigned progress;
        rc=retire_dead(&c,ino,uuid,epoch,t,ops,ctx,&progress,wait);
        finish_free(&c);return rc;
    }
    if(rc==EFS_OK && row.generation!=generation)rc=EFS_ERR_STALE;
    uint8_t key[EFS_KV_KEY_MAX],value[48];uint32_t kl=0,vl=sizeof(value);
    if(rc==EFS_OK)rc=efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,generation,offset,key,&kl);
    if(rc==EFS_OK)rc=efs_kv_get(&capture,key,kl,value,&vl);
    if(rc==EFS_OK && (vl!=sizeof(value) || value[44]>1))rc=EFS_ERR_PROTO;
    if(rc==EFS_OK && (memcmp(value+16,uuid,16) ||
       ((uint32_t)value[32]<<24 | (uint32_t)value[33]<<16 |
        (uint32_t)value[34]<<8 | value[35])!=epoch))rc=EFS_ERR_STALE;
    int released=0;
    if(rc==EFS_OK)rc=efs_meta_collect_append_discard(&capture,kv,ino,offset,
                                      EFS_META_APPEND_FENCED_HOLE,wait_stage,finish_batch,&c,&released);
    if(released) {
        c.release_ino=ino;c.release_gen=generation;c.release_epoch=row.content_epoch;c.release_off=offset;
        c.release_bounded=released>1;
    }
    if(rc==EFS_OK && c.mutations)rc=finish_refusal(&c,finish_execute(&c,t,ops,ctx),wait);
    finish_free(&c);return rc;
}

/* K625/D256: one reservation of the CLOSE's own session and file, granted before it (seq below the CLOSE's), highest
 * first. Only while that session is ACTIVE at that epoch: a superseded one goes the fence's way. NOT_FOUND: none. */
int efs_meta_give_back_append(struct efs_kv *kv,efs_ino_t ino,uint64_t generation,const struct efs_opid *close_id,
    uint64_t *last,const struct efs_txid *t,const struct efs_meta_append_ops *ops,void *ctx,unsigned *wait)
{
    if(!kv || !ino || !generation || !close_id || !close_id->session_epoch || !close_id->seq || !last || !t || !ops || !wait ||
       !ops->prepare || !ops->decide || !ops->resolve)return EFS_ERR_INVAL;
    *wait=EFS_META_APPEND_WAIT_NONE;
    uint32_t shard=efs_kv_inode_shard(ino);
    struct append_owner_context c={.ops=ops,.ctx=ctx,.first=1};
    int rc=efs_session_accept(kv,shard,close_id->client_uuid,close_id->session_epoch);
    if(rc==EFS_OK)rc=session_owner_capture(kv,shard,close_id->client_uuid,close_id->session_epoch,
        c.owner.key,&c.owner.klen,c.owner.expected,&c.owner.expected_len);
    if(rc!=EFS_OK)return rc;
    c.owner.op=EFS_TXN_PUT;c.owner.new_len=EFS_SESS_LOCAL_VAL;
    memcpy(c.owner.value,c.owner.expected,EFS_SESS_LOCAL_VAL);
    uint64_t offset=0;
    rc=efs_meta_apply_append_owned_top(kv,ino,generation,close_id,&offset);
    if(rc!=EFS_OK)return rc;
    if(offset==*last)return EFS_ERR_BUSY; /* a take-back that answered OK and left the row: end the loop */
    *last=offset;
    const struct efs_meta_append_ops owned_ops={append_owner_prepare,append_owner_decide,append_owner_resolve};
    return finish_take_back(kv,ino,generation,offset,close_id->client_uuid,close_id->session_epoch,1,t,&owned_ops,&c,wait);
}

/* Eight deletes plus inode/cursor guards per cleanup transaction. */
#define APPEND_PRUNE_PAGE 8
struct prune_scan {struct finish_capture *capture;unsigned count,minimum;uint64_t frontier;int rc,unsafe;};
static int prune_row(void *user,const uint8_t *key,uint32_t kl,const uint8_t *val,uint32_t vl)
{
    struct prune_scan *s=user;uint32_t slot;
    if(kl!=27 || vl!=48 || val[44]!=1){s->rc=EFS_ERR_PROTO;return 1;}
    uint64_t offset=0,stored=0,length=0;
    for(unsigned i=0;i<8;i++) {
        offset=offset<<8|key[19+i];stored=stored<<8|val[i];length=length<<8|val[8+i];
    }
    if(offset!=stored || !length || offset>UINT64_MAX-length) {
        s->rc=EFS_ERR_PROTO;return 1;
    }
    ++s->count;
    if(!s->capture) {
        if(!s->minimum)return 1;
        s->unsafe=offset+length>s->frontier;
        return s->unsafe || s->count==s->minimum;
    }
    s->rc=finish_record(s->capture,key,kl,val,vl,&slot);
    if(s->rc!=EFS_OK)return 1;
    s->capture->images[slot].op=EFS_TXN_DEL;
    s->capture->images[slot].new_len=0;
    return s->count==APPEND_PRUNE_PAGE;
}
static int prune_capture(struct efs_kv *kv,efs_ino_t ino,struct finish_capture *c,unsigned *count,unsigned minimum)
{
    uint8_t key[EFS_KV_KEY_MAX],value[EFS_OPID_VAL_MAX];uint32_t kl,n;
    struct efs_meta_row row;
    struct prune_scan scan={.capture=c,.minimum=minimum};
    const struct efs_kv_ops capture_ops={.get=finish_get};
    struct efs_kv capture={.ops=&capture_ops,.ctx=c};
    struct efs_kv *reader=c?&capture:kv;
    *count=0;
    int rc=efs_meta_apply_get_inode(reader,ino,&row);
    if(rc!=EFS_OK)return rc;
    scan.frontier=row.base_size;
    rc=efs_kv_key_append_cur(efs_kv_inode_shard(ino),ino,row.generation,key,&kl);
    if(rc!=EFS_OK)return rc;
    n=sizeof(value);rc=efs_kv_get(reader,key,kl,value,&n);
    if(rc==EFS_OK) {
        if(n!=24)return EFS_ERR_PROTO;
        /* DONE entries still carry frontier dependencies while OPEN exists. */
        if(value[16] || value[17] || value[18] || value[19])return EFS_OK;
        uint64_t frontier=0;for(unsigned i=8;i<16;i++)frontier=frontier<<8|value[i];
        if(frontier<scan.frontier)scan.frontier=frontier;
    } else if(rc!=EFS_ERR_NOT_FOUND)return rc;
    rc=efs_kv_key_append_rsv_prefix(efs_kv_inode_shard(ino),ino,row.generation,key,&kl);
    if(rc==EFS_OK)rc=efs_kv_scan_prefix(kv,key,kl,prune_row,&scan);
    if(scan.rc!=EFS_OK)return scan.rc;
    *count=scan.unsafe?minimum:scan.count;return rc==1?EFS_OK:rc;
}
int efs_meta_append_prune_pending(struct efs_kv *kv,efs_ino_t ino)
{
    unsigned count; if(!kv || !ino)return EFS_ERR_INVAL;
    int rc=prune_capture(kv,ino,NULL,&count,0);
    return rc==EFS_OK?(count?1:0):rc;
}
/* Last completion removes its cursor and folds the frontier into base_size.
 * Completed rows wholly below that inode-authoritative floor cannot affect a
 * later burst; its exact inode image is guarded before reservation. Retain
 * fewer than one cleanup page; shrink/reset ranges still demand retirement. */
int efs_meta_append_prune_due(struct efs_kv *kv,efs_ino_t ino)
{
    if(!kv || !ino)return EFS_ERR_INVAL;
    unsigned count;int rc=prune_capture(kv,ino,NULL,&count,APPEND_PRUNE_PAGE);
    return rc==EFS_OK?(count>=APPEND_PRUNE_PAGE):rc;
}
int efs_meta_prune_append(struct efs_kv *kv,efs_ino_t ino,const struct efs_txid *t,
                           const struct efs_meta_append_ops *ops,void *ctx,unsigned *removed)
{
    struct finish_capture c={.base=kv};unsigned count=0;
    if(!kv || !ino || !t || !ops || !ops->prepare || !ops->decide || !ops->resolve || !removed)
        return EFS_ERR_INVAL;
    *removed=0;
    int rc=prune_capture(kv,ino,&c,&count,0);
    if(rc==EFS_OK && count)rc=finish_execute(&c,t,ops,ctx);
    if(rc==EFS_OK)*removed=count;
    finish_free(&c);return rc;
}

static int close_capture(struct efs_kv *kv,efs_ino_t ino,const uint8_t *identity,
                            struct finish_capture *c)
{
    uint8_t key[EFS_KV_KEY_MAX],value[EFS_CLOSE_STEP_VALUE];uint32_t kl,n=sizeof(value),slot;
    int rc=efs_kv_key_reap(efs_kv_anchor_shard(efs_kv_inode_shard(ino)),ino,key,&kl);
    if(rc!=EFS_OK)return rc;
    key[2]=EFS_KV_KIND_CLOSE_STEP;
    rc=efs_kv_get(kv,key,kl,value,&n);
    if(rc==EFS_ERR_NOT_FOUND)return EFS_ERR_STALE;
    if(rc!=EFS_OK)return rc;
    if(n!=sizeof(value))return EFS_ERR_PROTO;
    if(memcmp(value,identity,sizeof(value)))return EFS_ERR_STALE;
    struct efs_meta_row row;
    rc=efs_meta_apply_get_inode(kv,ino,&row);
    if(rc!=EFS_OK)return rc;
    uint64_t gen=0;for(unsigned i=0;i<8;i++)gen=gen<<8|identity[i];
    if(row.generation!=gen)return EFS_ERR_STALE;
    c->close_ino=ino;
    return finish_record(c,key,kl,value,n,&slot);
}
int efs_meta_finish_append_close(struct efs_kv *kv,efs_ino_t ino,uint64_t offset,
    const uint8_t identity[EFS_CLOSE_STEP_VALUE],const struct efs_txid *t,
    const struct efs_meta_append_ops *ops,void *ctx)
{
    struct finish_capture c={.base=kv};
    const struct efs_kv_ops capture_ops={.get=finish_get,.scan_prefix=finish_scan,.scan_from=finish_scan_from};
    struct efs_kv capture={.ops=&capture_ops,.ctx=&c};
    if(!kv || !ino || !identity || !t || !ops || !ops->prepare || !ops->decide || !ops->resolve)
        return EFS_ERR_INVAL;
    int rc=close_capture(kv,ino,identity,&c);
    if(rc==EFS_OK)rc=efs_meta_collect_append_completion(&capture,ino,offset,
        EFS_META_APPEND_ABORTED_HOLE,finish_batch,&c);
    if(rc==EFS_OK && c.mutations)rc=finish_execute(&c,t,ops,ctx);
    finish_free(&c);return rc;
}
int efs_meta_prune_append_close(struct efs_kv *kv,efs_ino_t ino,
    const uint8_t identity[EFS_CLOSE_STEP_VALUE],const struct efs_txid *t,
    const struct efs_meta_append_ops *ops,void *ctx,unsigned *removed)
{
    struct finish_capture c={.base=kv};unsigned count=0;
    if(!kv || !ino || !identity || !t || !ops || !ops->prepare || !ops->decide || !ops->resolve || !removed)
        return EFS_ERR_INVAL;
    *removed=0;
    int rc=close_capture(kv,ino,identity,&c);
    if(rc==EFS_OK)rc=prune_capture(kv,ino,&c,&count,0);
    if(rc==EFS_OK && count)rc=finish_execute(&c,t,ops,ctx);
    if(rc==EFS_OK)*removed=count;
    finish_free(&c);return rc;
}

struct receipt_selection {
    uint32_t shard,epoch;const uint8_t *uuid;
    uint8_t key[EFS_KV_KEY_MAX],value[EFS_OPID_VAL_MAX];
    uint32_t kl,vl;int rc;
};
static int receipt_row(void *user,const uint8_t *key,uint32_t kl,
    const uint8_t *value,uint32_t vl)
{
    struct receipt_selection *s=user;struct efs_opid_window window;
    if(kl!=31 || vl>sizeof(s->value) || !vl) {s->rc=EFS_ERR_PROTO;return 1;}
    if(memcmp(key+11,s->uuid,16))return 0;
    uint32_t epoch=0;for(unsigned i=27;i<31;i++)epoch=epoch<<8|key[i];
    if(epoch!=s->epoch)return 0;
    if(efs_opid_window_unpack(&window,value,vl)!=EFS_OK ||
       !window.inited || window.session_epoch!=s->epoch ||
       memcmp(window.client_uuid,s->uuid,16)) {s->rc=EFS_ERR_PROTO;return 1;}
    efs_ino_t ino=0;for(unsigned i=3;i<11;i++)ino=ino<<8|key[i];
    if(!ino || efs_kv_inode_shard(ino)!=s->shard){s->rc=EFS_ERR_PROTO;return 1;}
    memcpy(s->key,key,kl);memcpy(s->value,value,vl);s->kl=kl;s->vl=vl;return 1;
}
static int retired_reservation_row(void *user,const uint8_t *key,uint32_t kl,
    const uint8_t *value,uint32_t vl)
{
    struct receipt_selection *s=user;
    if(kl!=27 || vl!=48 || value[44]>1){s->rc=EFS_ERR_PROTO;return 1;}
    if(memcmp(value+16,s->uuid,16))return 0;
    uint32_t epoch=0;for(unsigned i=32;i<36;i++)epoch=epoch<<8|value[i];
    if(epoch!=s->epoch)return 0;
    if(!value[44]){s->rc=EFS_ERR_BUSY;return 1;}
    efs_ino_t ino=0;uint64_t gen=0,offset=0,stored=0,length=0;
    for(unsigned i=0;i<8;i++) {
        ino=ino<<8|key[3+i];gen=gen<<8|key[11+i];offset=offset<<8|key[19+i];
        stored=stored<<8|value[i];length=length<<8|value[8+i];
    }
    if(!ino || !gen || !length || stored!=offset || offset>UINT64_MAX-length ||
       efs_kv_inode_shard(ino)!=s->shard){s->rc=EFS_ERR_PROTO;return 1;}
    memcpy(s->key,key,kl);s->kl=kl;return 1;
}
/* The row efs_meta_retire_append_session would retire next: an exact
 * receipt, else a DONE reservation of uuid/epoch (selected->kl 0: none).
 * Read-only; requires the durable local floor. */
static int retire_select(struct efs_kv *kv,struct receipt_selection *selected)
{
    int rc=efs_session_cleanup_floor(kv,selected->shard,selected->uuid,selected->epoch);
    if(rc!=EFS_OK)return rc;
    uint32_t shard=selected->shard;
    uint8_t prefix[3]={(uint8_t)(shard>>8),(uint8_t)shard,EFS_KV_KIND_APPEND_RECEIPT};
    rc=efs_kv_scan_prefix(kv,prefix,sizeof(prefix),receipt_row,selected);
    if(rc!=EFS_OK && rc!=1)return rc;
    if(selected->rc!=EFS_OK)return selected->rc;
    if(selected->kl)return EFS_OK;
    prefix[2]=EFS_KV_KIND_APPEND_RSV;
    rc=efs_kv_scan_prefix(kv,prefix,sizeof(prefix),retired_reservation_row,selected);
    if(rc!=EFS_OK && rc!=1)return rc;
    return selected->rc;
}

int efs_meta_append_session_idle(struct efs_kv *kv,uint32_t shard,
    const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,int *idle)
{
    if(!kv || !uuid || !idle)return EFS_ERR_INVAL;
    *idle=0;
    efs_ino_t ino;uint64_t generation,offset;unsigned found=0;
    int rc=efs_meta_append_session_next(kv,shard,uuid,epoch,&ino,&generation,&offset,&found);
    if(rc!=EFS_OK || found)return rc;
    struct receipt_selection selected={.shard=shard,.epoch=epoch,.uuid=uuid};
    rc=retire_select(kv,&selected);
    if(rc==EFS_OK)*idle=!selected.kl;
    return rc;
}

/* Stop retirement while another session's append is OPEN (K112): only this
 * session's DONE rows wholly below min(base_size, frontier) go; every scan
 * that moves the frontier starts at it, so none reads them. Rows at or above
 * the frontier still hold up the open reservation and stay (remaining). */
struct floor_scan {struct finish_capture *capture;const uint8_t *uuid;uint32_t epoch;
                   uint64_t floor;unsigned count;int rc,remaining;};
static int floor_row(void *user,const uint8_t *key,uint32_t kl,const uint8_t *val,uint32_t vl)
{
    struct floor_scan *s=user;uint32_t slot,epoch=0;
    if(kl!=27 || vl!=48 || val[44]>1){s->rc=EFS_ERR_PROTO;return 1;}
    if(memcmp(val+16,s->uuid,16))return 0;
    for(unsigned i=32;i<36;i++)epoch=epoch<<8|val[i];
    if(epoch!=s->epoch)return 0;
    uint64_t offset=0,stored=0,length=0;
    for(unsigned i=0;i<8;i++) {
        offset=offset<<8|key[19+i];stored=stored<<8|val[i];length=length<<8|val[8+i];
    }
    if(offset!=stored || !length || offset>UINT64_MAX-length){s->rc=EFS_ERR_PROTO;return 1;}
    if(!val[44] || offset+length>s->floor){s->remaining=1;return 1;}
    s->rc=finish_record(s->capture,key,kl,val,vl,&slot);
    if(s->rc!=EFS_OK)return 1;
    s->capture->images[slot].op=EFS_TXN_DEL;s->capture->images[slot].new_len=0;
    return ++s->count==APPEND_PRUNE_PAGE;
}
/* Reads only the images the caller already captured: no second read of the
 * inode, so a writer's append cannot move a source between the two. */
static int captured_get(void *ctx,const uint8_t *key,uint32_t n,uint8_t *value,uint32_t *length)
{
    const struct finish_capture *c=ctx;
    for(uint32_t i=0;i<c->count;++i) {
        const struct finish_image *im=&c->images[i];
        if(im->klen!=n || memcmp(im->key,key,n))continue;
        if(im->expected_len==EFS_TXN_ABSENT)return EFS_ERR_NOT_FOUND;
        if(*length<im->expected_len){*length=im->expected_len;return EFS_ERR_OVERFLOW;}
        if(im->expected_len)memcpy(value,im->expected,im->expected_len);
        *length=im->expected_len;return EFS_OK;
    }
    return EFS_ERR_PROTO;
}
static int retire_below_floor(struct efs_kv *kv,struct finish_capture *c,efs_ino_t ino,
    uint64_t frontier,const uint8_t *uuid,uint32_t epoch,unsigned *removed,int *remaining)
{
    uint8_t key[EFS_KV_KEY_MAX];uint32_t kl;struct efs_meta_row row;
    struct floor_scan scan={.capture=c,.uuid=uuid,.epoch=epoch};
    const struct efs_kv_ops image_ops={.get=captured_get};
    struct efs_kv images={.ops=&image_ops,.ctx=c};
    *removed=0;*remaining=0;
    int rc=efs_meta_apply_get_inode(&images,ino,&row);
    if(rc!=EFS_OK)return rc;
    scan.floor=row.base_size<frontier?row.base_size:frontier;
    rc=efs_kv_key_append_rsv_prefix(efs_kv_inode_shard(ino),ino,row.generation,key,&kl);
    if(rc==EFS_OK)rc=efs_kv_scan_prefix(kv,key,kl,floor_row,&scan);
    if(scan.rc!=EFS_OK)return scan.rc;
    if(rc!=EFS_OK && rc!=1)return rc;
    *removed=scan.count;*remaining=scan.remaining;return EFS_OK;
}

int efs_meta_retire_append_session(struct efs_kv *kv,uint32_t shard,
    const uint8_t uuid[EFS_OPID_UUID_LEN],uint32_t epoch,
    const struct efs_txid *tx,const struct efs_meta_append_ops *ops,void *ctx,
    unsigned *progress,unsigned *wait)
{
    if(!kv || !uuid || !tx || !ops || !ops->prepare || !ops->decide ||
       !ops->resolve || !progress || !wait)return EFS_ERR_INVAL;
    *progress=0;*wait=EFS_META_APPEND_WAIT_NONE;efs_meta_append_cleanup_why="select";
    struct receipt_selection selected={.shard=shard,.epoch=epoch,.uuid=uuid};
    int rc=retire_select(kv,&selected);
    if(rc!=EFS_OK || !selected.kl)return rc;
    efs_meta_append_cleanup_why="capture";
    efs_ino_t ino=0;for(unsigned i=3;i<11;i++)ino=ino<<8|selected.key[i];
    uint64_t watermark=0;uint32_t open=0;
    rc=efs_meta_apply_append_state(kv,ino,&watermark,NULL,&open);
    if(rc==EFS_ERR_NOT_FOUND) {
        struct finish_capture c={.base=kv};
        rc=retire_dead(&c,ino,uuid,epoch,tx,ops,ctx,progress,wait);
        finish_free(&c);return rc;
    }
    if(rc!=EFS_OK)return rc;
    if(watermark && !open) {
        /* Interrupted REPORT completed its inode rows but still owes lane
         * retirement. Use this cleanup txid only once; the next step prunes. */
        rc=retire_barriers(kv,ino,NULL,tx,ops,ctx,wait);
        if(rc==EFS_OK)*progress=1;
        return rc;
    }
    /* Both cursor and inode are captured before deciding that OPEN dependencies
     * are gone. An incoming foreign append must win the same inode guard. */
    struct finish_capture c={.base=kv};
    const struct efs_kv_ops capture_ops={.get=finish_get};
    struct efs_kv capture={.ops=&capture_ops,.ctx=&c};
    uint64_t frontier=0;
    rc=efs_meta_apply_append_state(&capture,ino,NULL,&frontier,&open);
    unsigned removed=0;
    if(rc==EFS_OK && open) {
        int remaining;
        rc=retire_below_floor(kv,&c,ino,frontier,uuid,epoch,&removed,&remaining);
        if(rc==EFS_OK && !removed && remaining){rc=EFS_ERR_BUSY;*wait=EFS_META_APPEND_WAIT_OPEN;}
    } else if(rc==EFS_OK)rc=prune_capture(kv,ino,&c,&removed,0);
    if(rc==EFS_OK && !removed && selected.kl==27){rc=EFS_ERR_BUSY;*wait=EFS_META_APPEND_WAIT_FRONTIER;}
    if(rc==EFS_OK && !removed) {
        uint32_t slot;
        rc=finish_record(&c,selected.key,selected.kl,selected.value,selected.vl,&slot);
        if(rc==EFS_OK) {c.images[slot].op=EFS_TXN_DEL;c.images[slot].new_len=0;}
    }
    if(rc==EFS_OK)rc=finish_refusal(&c,finish_execute(&c,tx,ops,ctx),wait);
    if(rc==EFS_OK)*progress=removed?removed:1;
    finish_free(&c);return rc;
}

/* Single-participant reservation: exact leader images, one serialized apply
 * batch. It never computes a replica-local EOF or spans metadata authorities. */
static uint32_t append_atomic_u32(const uint8_t *p)
{uint32_t n=0;for(unsigned i=0;i<4;i++)n=n<<8|p[i];return n;}
static uint64_t append_atomic_u64(const uint8_t *p)
{uint64_t n=0;for(unsigned i=0;i<8;i++)n=n<<8|p[i];return n;}
static void append_atomic_put(uint8_t *p,uint64_t n,unsigned bytes)
{for(unsigned i=0;i<bytes;i++)p[i]=(uint8_t)(n>>(8*(bytes-i-1)));}
static int append_atomic_shape(const struct efs_meta_append_plan *p)
{
    if(!p || p->count<4 || p->count>EFS_META_LANES+4 || p->parts.n!=1 ||
       p->parts.shard[0]>EFS_KV_SHARD_MASK)return EFS_ERR_INVAL;
    for(unsigned i=0;i<p->count;i++) {
        const struct efs_meta_append_image *im=&p->images[i];
        if(im->klen<3 || im->klen>UINT8_MAX || im->klen>EFS_KV_KEY_MAX || im->op!=EFS_TXN_PUT ||
           (((uint32_t)im->key[0]<<8)|im->key[1])!=p->parts.shard[0] ||
           (im->expected_len!=EFS_TXN_ABSENT && im->expected_len>EFS_OPID_VAL_MAX) ||
           !im->new_len || im->new_len>EFS_OPID_VAL_MAX)return EFS_ERR_INVAL;
    }
    return EFS_OK;
}
int efs_meta_append_atomic_encode(const struct efs_meta_append_plan *p,
    const struct efs_opid_req *q,uint8_t *out,uint32_t cap,uint32_t *length)
{
    if(!q || !efs_opid_req_valid(q) || !q->id.session_epoch || q->ack>=q->id.seq ||
       !out || !length || append_atomic_shape(p)!=EFS_OK)return EFS_ERR_INVAL;
    uint32_t need=45;
    for(unsigned i=0;i<p->count;i++) {
        const struct efs_meta_append_image *im=&p->images[i];
        need+=9+im->klen+im->new_len+(im->expected_len==EFS_TXN_ABSENT?0:im->expected_len);
    }
    *length=need;if(cap<need)return EFS_ERR_INVAL;
    memcpy(out,q->id.client_uuid,16);append_atomic_put(out+16,q->id.session_epoch,4);
    append_atomic_put(out+20,q->id.seq,8);append_atomic_put(out+28,q->ack,8);
    append_atomic_put(out+36,p->offset,8);out[44]=(uint8_t)p->count;
    uint32_t at=45;
    for(unsigned i=0;i<p->count;i++) {
        const struct efs_meta_append_image *im=&p->images[i];
        out[at++]=(uint8_t)im->klen;append_atomic_put(out+at,im->expected_len,4);at+=4;
        append_atomic_put(out+at,im->new_len,4);at+=4;
        memcpy(out+at,im->key,im->klen);at+=im->klen;
        if(im->expected_len!=EFS_TXN_ABSENT){memcpy(out+at,im->expected,im->expected_len);at+=im->expected_len;}
        memcpy(out+at,im->value,im->new_len);at+=im->new_len;
    }
    return EFS_OK;
}
int efs_meta_append_atomic_decode(const uint8_t *in,uint32_t length,
    struct efs_meta_append_plan *p,struct efs_opid_req *q)
{
    if(!in || !p || !q || length<45 || length>EFS_META_APPEND_ATOMIC_MAX)return EFS_ERR_INVAL;
    memset(p,0,sizeof(*p));memset(q,0,sizeof(*q));
    memcpy(q->id.client_uuid,in,16);q->id.session_epoch=append_atomic_u32(in+16);
    q->id.seq=append_atomic_u64(in+20);q->ack=append_atomic_u64(in+28);
    p->offset=append_atomic_u64(in+36);p->count=in[44];
    if(!efs_opid_req_valid(q) || !q->id.session_epoch || q->ack>=q->id.seq ||
       p->count<4 || p->count>EFS_META_LANES+4)return EFS_ERR_INVAL;
    uint32_t at=45;
    for(unsigned i=0;i<p->count;i++) {
        struct efs_meta_append_image *im=&p->images[i];
        if(length-at<9)return EFS_ERR_INVAL;
        im->klen=in[at++];im->expected_len=append_atomic_u32(in+at);at+=4;
        im->new_len=append_atomic_u32(in+at);at+=4;im->op=EFS_TXN_PUT;
        if(im->klen<3 || im->klen>EFS_KV_KEY_MAX || !im->new_len || im->new_len>EFS_OPID_VAL_MAX ||
           (im->expected_len!=EFS_TXN_ABSENT && im->expected_len>EFS_OPID_VAL_MAX))return EFS_ERR_INVAL;
        uint32_t old=im->expected_len==EFS_TXN_ABSENT?0:im->expected_len;
        if(im->klen+old+im->new_len>length-at)return EFS_ERR_INVAL;
        memcpy(im->key,in+at,im->klen);at+=im->klen;
        if(old){memcpy(im->expected,in+at,old);at+=old;}
        memcpy(im->value,in+at,im->new_len);at+=im->new_len;
    }
    p->parts.n=1;p->parts.shard[0]=((uint32_t)p->images[0].key[0]<<8)|p->images[0].key[1];
    return at==length?append_atomic_shape(p):EFS_ERR_INVAL;
}
struct append_atomic_context {
    struct efs_kv *kv;uint32_t shard,count;int replay;
    struct efs_kv_item items[2*(EFS_META_LANES+5)];
    struct efs_meta_append_image images[EFS_META_LANES+5];
    uint8_t versions[EFS_META_LANES+5][8],version_keys[EFS_META_LANES+5][EFS_KV_KEY_MAX];
};
static int append_atomic_prepare(void *user,const struct efs_txid *tx,
    const struct efs_txn_parts *parts,const struct efs_meta_append_image *im)
{
    struct append_atomic_context *c=user;uint8_t current[EFS_OPID_VAL_MAX];uint32_t n=sizeof(current);
    (void)tx;
    if(parts->n!=1 || parts->shard[0]!=c->shard)return EFS_ERR_BUSY;
    if(im->klen<3 ||
       (((uint32_t)im->key[0]<<8)|im->key[1])!=c->shard || c->count>=2*(EFS_META_LANES+5))
        return EFS_ERR_INVAL;
    if(c->replay)return EFS_OK;
    /* K132: the session owner image rewrites the session row with its own
     * bytes. Guards that stand on that row (the session's own value guards of
     * appends and REPORT retires, namespace version guards) protect those very
     * bytes and their version; an entry that changes neither cannot break them,
     * so it applies under them. An exclusive intent still refuses. */
    int owner=im->klen>2 && im->key[2]==EFS_KV_KIND_SESS_LOCAL && im->op==EFS_TXN_PUT &&
        im->expected_len!=EFS_TXN_ABSENT && im->expected_len==im->new_len &&
        !memcmp(im->expected,im->value,im->new_len);
    int rc=efs_txn_key_busy(c->kv,im->key,im->klen);
    if(rc!=EFS_OK)return rc;
    rc=efs_txn_key_guarded(c->kv,im->key,im->klen);
    int guarded=owner && rc==EFS_ERR_BUSY;
    if(rc!=EFS_OK && !guarded)return rc;
    rc=efs_kv_get(c->kv,im->key,im->klen,current,&n);
    if(im->expected_len==EFS_TXN_ABSENT) {
        if(rc!=EFS_ERR_NOT_FOUND)return rc==EFS_OK || rc==EFS_ERR_INVAL?EFS_ERR_STALE:rc;
    } else {
        if(rc==EFS_ERR_NOT_FOUND || rc==EFS_ERR_INVAL)return EFS_ERR_STALE;
        if(rc!=EFS_OK)return rc;
        if(n!=im->expected_len || memcmp(current,im->expected,n))return EFS_ERR_STALE;
    }
    /* K211: the check a new reservation's PREPARE makes on the transaction path (txn.c). */
    if(im->key[2]==EFS_KV_KIND_APPEND_RSV && im->expected_len==EFS_TXN_ABSENT) {
        rc=efs_meta_apply_append_new_check(c->kv,im->key,im->klen,im->value,im->new_len);
        if(rc!=EFS_OK)return rc;
    }
    if(guarded)return EFS_OK; /* unchanged bytes under a standing guard: no write, no version bump */
    /* Preserve transaction predicate versions in the same physical batch.
     * A later GUARD observed before this entry must fail after it applies. */
    unsigned slot=c->count/2;uint32_t key_length=0;uint64_t version=0;
    rc=efs_txn_ver_get(c->kv,im->key,im->klen,&version);
    if(rc!=EFS_OK)return rc;
    if(version==UINT64_MAX)return EFS_ERR_OVERFLOW;
    rc=efs_kv_key_ver(im->key,im->klen,c->version_keys[slot],&key_length);
    if(rc!=EFS_OK)return rc;
    append_atomic_put(c->versions[slot],version+1,8);
    /* Completion emits temporary images. Own the bytes until the final batch,
     * just as reservation's persistent plan owns its original images. */
    c->images[slot]=*im;
    const struct efs_meta_append_image *saved=&c->images[slot];
    c->items[c->count++]=(struct efs_kv_item){saved->op==EFS_TXN_DEL?EFS_KV_DEL:EFS_KV_PUT,
        saved->key,saved->klen,saved->value,saved->new_len};
    c->items[c->count++]=(struct efs_kv_item){EFS_KV_PUT,c->version_keys[slot],key_length,c->versions[slot],8};
    return EFS_OK;
}
static int append_atomic_decide(void *user,const struct efs_txid *tx,
    const struct efs_txn_parts *parts,int decision)
{(void)user;(void)tx;(void)parts;(void)decision;return EFS_OK;}
static int append_atomic_resolve(void *user,const struct efs_txid *tx,
    const struct efs_txn_parts *parts,int decision)
{
    struct append_atomic_context *c=user;(void)tx;(void)parts;
    if(decision!=EFS_TXN_COMMIT || c->replay)return EFS_OK;
    return efs_kv_batch(c->kv,c->items,c->count);
}
/* Cleanup never changes a frontier or a live reservation. Reuse the exact
 * existing page capture and guarded/versioned image checks, but install all
 * its single-shard deletes in one physical batch instead of PREP/COMMIT/RESOLVE.
 * File incarnation and truncate epoch are bound before proposing the command. */
int efs_meta_apply_append_prune_atomic(struct efs_kv *kv,efs_ino_t ino,
    uint64_t generation,uint64_t content_epoch)
{
    if(!kv || !ino || !generation)return EFS_ERR_INVAL;
    struct efs_meta_row row;
    int rc=efs_meta_apply_get_inode(kv,ino,&row);
    if(rc!=EFS_OK)return rc;
    if(row.generation!=generation || row.content_epoch!=content_epoch)return EFS_ERR_STALE;
    struct finish_capture page={.base=kv};unsigned count=0;
    rc=prune_capture(kv,ino,&page,&count,0);
    struct append_atomic_context atomic={.kv=kv,.shard=efs_kv_inode_shard(ino)};
    struct efs_txid tx={{0}};
    const struct efs_meta_append_ops ops={append_atomic_prepare,append_atomic_decide,append_atomic_resolve};
    if(rc==EFS_OK && count)rc=finish_execute(&page,&tx,&ops,&atomic);
    finish_free(&page);return rc;
}

int efs_meta_apply_append_atomic(struct efs_kv *kv,const struct efs_meta_append_plan *p,
    const struct efs_opid_req *q)
{
    if(!kv || !q || append_atomic_shape(p)!=EFS_OK || p->images[3].new_len!=48)
        return EFS_ERR_INVAL;
    const struct efs_meta_append_image *reservation=&p->images[3],*receipt=&p->images[2];
    if(memcmp(reservation->value+16,q->id.client_uuid,16) ||
       append_atomic_u32(reservation->value+32)!=q->id.session_epoch ||
       append_atomic_u64(reservation->value+36)!=q->id.seq)return EFS_ERR_INVAL;
    uint64_t length=append_atomic_u64(reservation->value+8),off=0;
    uint8_t folded[EFS_OPID_VAL_MAX];uint32_t folded_len=sizeof(folded);
    struct efs_opid_reply reply={.rc=EFS_OK,.ino=length,.extra=p->offset};
    int rc=efs_opid_fold(receipt->expected,
        receipt->expected_len==EFS_TXN_ABSENT?0:receipt->expected_len,
        q->id.client_uuid,q->id.session_epoch,q,&reply,folded,&folded_len);
    if(rc!=EFS_OK)return rc;
    if(folded_len!=receipt->new_len || memcmp(folded,receipt->value,folded_len))return EFS_ERR_INVAL;
    rc=efs_meta_append_result(kv,
        append_atomic_u64(p->images[0].key+3),length,q,&off);
    if(rc!=EFS_OK && rc!=EFS_ERR_NOT_FOUND)return rc;
    if(rc==EFS_OK && off!=p->offset)return EFS_ERR_INVAL;
    struct append_atomic_context c={.kv=kv,.shard=p->parts.shard[0],.replay=rc==EFS_OK};
    struct efs_txid tx={{0}};
    const struct efs_meta_append_ops ops={append_atomic_prepare,append_atomic_decide,append_atomic_resolve};
    return efs_meta_execute_append_owned(kv,p,q,&tx,&ops,&c);
}

/* Completion never allocates an offset. Its original reservation is fixed;
 * every frontier/lane dependency must be in this one log's logical shard.
 * The collector and atomic adapter reuse the normal completion rules. */
static int append_completion_domain(struct efs_kv *kv,const struct efs_meta_row *row)
{
    uint32_t shard=efs_kv_inode_shard(row->ino);
    for(unsigned lane=0;lane<EFS_META_LANES;lane++) {
        if(!(row->active_lanes & (UINT64_C(1)<<lane)))continue;
        if(efs_kv_lane_shard(row->ino,(uint8_t)lane)!=shard)return 0;
        uint8_t key[EFS_KV_KEY_MAX],value[EFS_OPID_VAL_MAX];uint32_t kl,n=sizeof(value);
        int rc=efs_kv_key_lane(shard,row->ino,row->generation,(uint8_t)lane,key,&kl);
        if(rc==EFS_OK)rc=efs_kv_get(kv,key,kl,value,&n);
        if(rc==EFS_ERR_NOT_FOUND)return EFS_ERR_BUSY; /* missing active lane is no authority */
        if(rc!=EFS_OK)return rc;
    }
    return 1;
}
int efs_meta_append_completion_atomic_eligible(struct efs_kv *kv,efs_ino_t ino,uint64_t offset)
{
    if(!kv || !ino)return EFS_ERR_INVAL;
    struct efs_meta_row row;
    int rc=efs_meta_apply_get_inode(kv,ino,&row);
    if(rc!=EFS_OK)return rc;
    rc=append_completion_domain(kv,&row);
    if(rc!=1)return rc;
    struct finish_capture c={.base=kv};
    const struct efs_kv_ops capture_ops={.get=finish_get,.scan_prefix=finish_scan,.scan_from=finish_scan_from};
    struct efs_kv capture={.ops=&capture_ops,.ctx=&c};
    rc=efs_meta_collect_append_completion(&capture,ino,offset,
        EFS_META_APPEND_COMPLETED,finish_batch,&c);
    if(rc==EFS_OK) {
        uint32_t shard=efs_kv_inode_shard(ino);
        rc=1;
        for(uint32_t i=0;i<c.count;i++)
            if((((uint32_t)c.images[i].key[0]<<8)|c.images[i].key[1])!=shard){rc=0;break;}
    }
    finish_free(&c);return rc;
}
int efs_meta_apply_append_complete_atomic(struct efs_kv *kv,efs_ino_t ino,uint64_t generation,
    uint64_t offset,const struct efs_opid *id,uint64_t content_epoch,const uint8_t reservation[48])
{
    struct efs_opid_req q={0};if(id)q.id=*id;q.id.seq=1;
    if(!kv || !ino || !generation || !id || !reservation || !id->session_epoch || !efs_opid_req_valid(&q))return EFS_ERR_INVAL;
    int rc=efs_session_accept(kv,efs_kv_inode_shard(ino),id->client_uuid,id->session_epoch);
    if(rc!=EFS_OK)return rc;
    struct efs_meta_row row;
    rc=efs_meta_apply_get_inode(kv,ino,&row);
    if(rc!=EFS_OK)return rc;
    if(row.generation!=generation || row.content_epoch!=content_epoch)return EFS_ERR_STALE;
    uint8_t key[EFS_KV_KEY_MAX],value[48];uint32_t kl,n=sizeof(value);
    rc=efs_kv_key_append_rsv(efs_kv_inode_shard(ino),ino,generation,offset,key,&kl);
    if(rc==EFS_OK)rc=efs_kv_get(kv,key,kl,value,&n);
    if(rc==EFS_ERR_NOT_FOUND)return EFS_ERR_STALE;
    if(rc!=EFS_OK)return rc;
    if(n!=48 || value[44]>1 || reservation[44]>1 ||
       value[45]>EFS_META_APPEND_FENCED_HOLE)return EFS_ERR_PROTO;
    /* DONE may prove this same reservation completed after a lost reply.
     * Every immutable byte must still match: offset reuse is a new identity.
     * Byte 45 is the decide-once outcome: the command carries the OPEN image
     * (0) or the stored one; the collector refuses a hole-retired range. */
    if(memcmp(value,reservation,44) || memcmp(value+46,reservation+46,2) ||
       (reservation[45] && reservation[45]!=value[45]))return EFS_ERR_STALE;
    rc=append_completion_domain(kv,&row);
    if(rc!=1)return rc==0?EFS_ERR_BUSY:rc;
    struct append_atomic_context c={.kv=kv,.shard=efs_kv_inode_shard(ino)};
    struct efs_txid tx={{0}};
    const struct efs_meta_append_ops ops={append_atomic_prepare,append_atomic_decide,append_atomic_resolve};
    return efs_meta_finish_append_owned(kv,ino,offset,EFS_META_APPEND_COMPLETED,id,&tx,&ops,&c);
}

/* K15/W64 cleanup-append for a live owner. The client gives up on a reserve
 * whose reply it never received and abandons that exact identity under its
 * still-established session. Decide-once happens at the receipt window: the
 * identity's result becomes STALE (retired), so a delayed reserve or replay
 * can never allocate or learn an offset. If the reservation already applied
 * and is still OPEN it is released when it is the unpublished tail (K191: the
 * size does not grow), else it resolves as ABORTED_HOLE, so the frontier
 * advances.
 * A completion already in the log wins: the row is left as it is. All
 * images (owner session row, inode, receipt, reservation, cursor, lanes)
 * are one exact-image transaction; any concurrent change aborts it. */
static int abandon_receipt(const uint8_t *cur,uint32_t cn,const struct efs_opid_req *q,
    uint64_t len,uint8_t *out,uint32_t *on,uint64_t *offset,int *recorded,int keep,int *kept)
{
    struct efs_opid_reply rep={0};
    *recorded=0;*offset=0;*kept=0;
    int rc=efs_opid_probe(cur,cn,&q->id,&rep);
    if(rc<0)return rc;
    if(rc==0) {
        /* Not applied yet (or refused): claim the identity first. */
        struct efs_opid_reply retired={.seq=q->id.seq,.rc=EFS_ERR_STALE,.ino=len,.extra=0};
        rc=efs_opid_fold(cur,cn,q->id.client_uuid,q->id.session_epoch,q,&retired,out,on);
        return rc==EFS_ERR_NOMEM?EFS_ERR_BUSY:rc;
    }
    /* ACK-retired. The owner never ACKs an identity it still holds, so this
     * is a protocol violation; refuse it definitively (no retry storm). */
    if(!rep.ino)return EFS_ERR_PROTO;
    if(rep.ino!=len)return EFS_ERR_INVAL;  /* different operation */
    if(rep.rc==EFS_ERR_STALE)return EFS_ERR_EXIST; /* already abandoned */
    if(rep.rc!=EFS_OK)return EFS_ERR_PROTO;
    /* K137 fence of a refused reserve: an applied copy is the caller's own
     * reservation. Keep it; the caller replays the identity and learns it. */
    if(keep){*kept=1;return EFS_OK;}
    struct efs_opid_window w;
    rc=efs_opid_window_unpack(&w,cur,cn);
    if(rc!=EFS_OK)return rc;
    int found=0;
    for(int i=0;i<w.ncache;i++)
        if(w.cache[i].seq==q->id.seq){w.cache[i].rc=EFS_ERR_STALE;found=1;}
    if(!found)return EFS_ERR_PROTO;
    rc=efs_opid_window_pack(&w,out,on);
    if(rc!=EFS_OK)return rc;
    *offset=rep.extra;*recorded=1;return EFS_OK;
}
static int abandon_inner(struct efs_kv *kv,efs_ino_t ino,uint64_t len,
    const struct efs_opid_req *q,const struct efs_txid *tx,
    const struct efs_meta_append_ops *ops,void *ctx,unsigned *retired,int keep)
{
    if(retired)*retired=0;
    if(!kv || !ino || !len || !q || !efs_opid_req_valid(q) || !q->id.session_epoch ||
       q->ack>=q->id.seq || !tx || !ops || !ops->prepare || !ops->decide ||
       !ops->resolve || !retired)return EFS_ERR_INVAL;
    uint32_t shard=efs_kv_inode_shard(ino);
    /* A fenced owner is retired by session cleanup (FENCED_HOLE), not here.
     * The EXCL image is validated from its own bytes (K5/T1): a fence that
     * lands after the accept must refuse here, not become the CAS base. */
    int rc=efs_session_accept(kv,shard,q->id.client_uuid,q->id.session_epoch);
    if(rc!=EFS_OK)return rc;
    struct append_owner_context owner={.ops=ops,.ctx=ctx,.first=1};
    rc=session_owner_capture(kv,shard,q->id.client_uuid,q->id.session_epoch,
        owner.owner.key,&owner.owner.klen,owner.owner.expected,&owner.owner.expected_len);
    if(rc!=EFS_OK)return rc;
    owner.owner.op=EFS_TXN_PUT;owner.owner.new_len=EFS_SESS_LOCAL_VAL;
    memcpy(owner.owner.value,owner.owner.expected,EFS_SESS_LOCAL_VAL);

    struct finish_capture c={.base=kv};
    const struct efs_kv_ops capture_ops={.get=finish_get,.scan_prefix=finish_scan,.scan_from=finish_scan_from};
    struct efs_kv capture={.ops=&capture_ops,.ctx=&c};
    struct efs_meta_row row;
    rc=efs_meta_apply_get_inode(&capture,ino,&row); /* image 0: inode guard */
    if(rc==EFS_OK && !S_ISREG(row.mode))rc=EFS_ERR_INVAL;
    uint8_t rkey[EFS_KV_KEY_MAX],cur[EFS_OPID_VAL_MAX],next[EFS_OPID_VAL_MAX];
    uint32_t rkl=0,cn=sizeof(cur),nn=sizeof(next);
    if(rc==EFS_OK)rc=efs_kv_key_inode(shard,ino,rkey,&rkl);
    if(rc==EFS_OK) {
        rkey[2]=EFS_KV_KIND_APPEND_RECEIPT;
        memcpy(rkey+rkl,q->id.client_uuid,EFS_OPID_UUID_LEN);rkl+=EFS_OPID_UUID_LEN;
        for(unsigned i=0;i<4;i++)rkey[rkl++]=(uint8_t)(q->id.session_epoch>>(24-8*i));
        rc=efs_kv_get(kv,rkey,rkl,cur,&cn);
        if(rc==EFS_ERR_NOT_FOUND){cn=0;rc=EFS_OK;}
    }
    uint64_t offset=0;int recorded=0,kept=0;
    if(rc==EFS_OK)rc=abandon_receipt(cur,cn,q,len,next,&nn,&offset,&recorded,keep,&kept);
    if(rc==EFS_ERR_EXIST){finish_free(&c);return EFS_OK;} /* exact replay */
    if(rc==EFS_OK && kept){finish_free(&c);*retired=2;return EFS_OK;} /* applied, kept */
    if(rc==EFS_OK && recorded) {
        uint8_t key[EFS_KV_KEY_MAX],value[48];uint32_t kl=0,vl=sizeof(value);
        rc=efs_kv_key_append_rsv(shard,ino,row.generation,offset,key,&kl);
        if(rc==EFS_OK)rc=efs_kv_get(&capture,key,kl,value,&vl);
        if(rc==EFS_ERR_NOT_FOUND)rc=EFS_OK; /* resolved and pruned: nothing open */
        else if(rc==EFS_OK) {
            if(vl!=sizeof(value) || value[44]>1)rc=EFS_ERR_PROTO;
            else if(memcmp(value+16,q->id.client_uuid,16) ||
                    efs_load_be32(value+32)!=q->id.session_epoch ||
                    ((uint64_t)efs_load_be32(value+36)<<32|efs_load_be32(value+40))!=q->id.seq)
                /* A later reservation holds this offset (this identity's range was released and granted again), so
                 * the row is not this identity's to touch: the abandon answers OK and its receipt goes STALE. Without
                 * releases such a row could not exist and was answered EFS_ERR_PROTO. */
                ;
            else if(!value[44]) {
                int released=0;
                rc=efs_meta_collect_append_discard(&capture,kv,ino,offset,
                    EFS_META_APPEND_ABORTED_HOLE,0,finish_batch,&c,&released);
                if(released) {
                    c.release_ino=ino;c.release_gen=row.generation;
                    c.release_epoch=row.content_epoch;c.release_off=offset;
                    c.release_bounded=released>1;
                }
                if(rc==EFS_OK)*retired=1;
            }
        }
    }
    if(rc==EFS_OK) {
        uint32_t slot;
        rc=finish_record(&c,rkey,rkl,cur,cn?cn:EFS_TXN_ABSENT,&slot);
        if(rc==EFS_OK) {
            struct finish_image *im=&c.images[slot];
            im->replacement=malloc(nn);
            if(!im->replacement)rc=EFS_ERR_NOMEM;
            else {memcpy(im->replacement,next,nn);im->op=EFS_TXN_PUT;im->new_len=nn;im->changed=1;}
        }
    }
    const struct efs_meta_append_ops owned_ops={append_owner_prepare,append_owner_decide,append_owner_resolve};
    if(rc==EFS_OK)rc=finish_execute(&c,tx,&owned_ops,&owner);
    finish_free(&c);
    if(rc!=EFS_OK)*retired=0;
    return rc;
}
int efs_meta_abandon_append(struct efs_kv *kv,efs_ino_t ino,uint64_t len,
    const struct efs_opid_req *q,const struct efs_txid *tx,
    const struct efs_meta_append_ops *ops,void *ctx,unsigned *retired)
{
    return abandon_inner(kv,ino,len,q,tx,ops,ctx,retired,0);
}
/* K137 fence: as the abandon, but an applied reservation is kept (retired=2). */
int efs_meta_fence_append(struct efs_kv *kv,efs_ino_t ino,uint64_t len,
    const struct efs_opid_req *q,const struct efs_txid *tx,
    const struct efs_meta_append_ops *ops,void *ctx,unsigned *retired)
{
    return abandon_inner(kv,ino,len,q,tx,ops,ctx,retired,1);
}
