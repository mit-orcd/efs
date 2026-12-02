#include "efs/lock.h"
#include "efs/kv_key.h"
#include "efs/meta_apply.h"
#include "efs/txn.h"
#include "efs/session.h"
#include <string.h>

#define DROP_MAX 32
#define SCAN_MAX 64
#define LOCK_KLEN 65


static uint64_t rd64(const uint8_t *p)
{
    return ((uint64_t)efs_load_be32(p) << 32) | efs_load_be32(p + 4);
}

static int owner_eq(const struct efs_lock_owner *a, const struct efs_lock_owner *b)
{
    return a && b && a->kind == b->kind && a->id == b->id && a->epoch == b->epoch &&
           memcmp(a->uuid, b->uuid, EFS_OPID_UUID_LEN) == 0;
}

static int overlap(uint64_t a0, uint64_t a1, uint64_t b0, uint64_t b1)
{
    return a0 < b1 && b0 < a1;
}

static int parse_key(const uint8_t *key, uint32_t klen, struct efs_lock_req *r)
{
    if (!key || !r || klen < LOCK_KLEN || key[2] != EFS_KV_KIND_LOCK)
        return EFS_ERR_PROTO;
    memset(r, 0, sizeof(*r));
    r->ino = rd64(key + 3);
    r->generation = rd64(key + 11);
    r->domain = key[19];
    r->start = rd64(key + 20);
    r->end = rd64(key + 28);
    r->owner.kind = key[36];
    r->owner.id = rd64(key + 37);
    memcpy(r->owner.uuid, key + 45, EFS_OPID_UUID_LEN);
    r->owner.epoch = efs_load_be32(key + 45 + EFS_OPID_UUID_LEN);
    return EFS_OK;
}

static int conflicts(const struct efs_lock_req *a, const struct efs_lock_req *b)
{
    if (a->domain != b->domain)
        return 0;
    if (!overlap(a->start, a->end, b->start, b->end))
        return 0;
    if (owner_eq(&a->owner, &b->owner))
        return 0;
    return a->type == EFS_LOCK_EX || b->type == EFS_LOCK_EX;
}

struct scan_acc {
    const struct efs_lock_req *req;
    struct efs_lock_req recs[SCAN_MAX];
    uint8_t keys[SCAN_MAX][EFS_KV_KEY_MAX];
    uint32_t klen[SCAN_MAX];
    int n;
    int full;
    int blocked;
    int bad; /* a record that is not 9 bytes: refuse, never read it as another format */
};

static int scan_cb(void *user, const uint8_t *key, uint32_t klen,
                   const uint8_t *val, uint32_t vlen)
{
    struct scan_acc *a = user;
    struct efs_lock_req r;

    if (parse_key(key, klen, &r) != EFS_OK)
        return 0;
    if (vlen != EFS_LOCK_VAL || (val[0] != EFS_LOCK_SH && val[0] != EFS_LOCK_EX)) {
        a->bad = 1;
        return 1;
    }
    r.type = val[0];
    r.order.seq = rd64(val + 1);
    if (a->n >= SCAN_MAX) {
        a->full = 1;
        return 1;
    }
    a->recs[a->n] = r;
    memcpy(a->keys[a->n], key, klen);
    a->klen[a->n] = klen;
    a->n++;
    return 0;
}

static int load_domain(struct efs_kv *kv, const struct efs_lock_req *req,
                       struct scan_acc *a)
{
    uint8_t pref[EFS_KV_KEY_MAX];
    uint32_t plen = 0;
    int rc;

    memset(a, 0, sizeof(*a));
    a->req = req;
    rc = efs_kv_key_lock_prefix(efs_kv_inode_shard(req->ino), req->ino,
                                req->generation, req->domain, pref, &plen);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_scan_prefix(kv, pref, plen, scan_cb, a);
    if (rc != EFS_OK && rc != 1)
        return rc;
    if (a->bad)
        return EFS_ERR_PROTO;
    if (a->full)
        return EFS_ERR_NOLCK;
    return EFS_OK;
}

static int check_gen(struct efs_kv *kv, const struct efs_lock_req *req)
{
    struct efs_meta_row row;
    int rc;

    rc = efs_meta_apply_get_parent_row(kv, req->ino, &row); /* K161 */
    if (rc != EFS_OK)
        return rc;
    if (row.generation != req->generation)
        return EFS_ERR_STALE;
    return EFS_OK;
}

int efs_lock_blocked(struct efs_kv *kv, const struct efs_lock_req *req,
                     struct efs_lock_owner *by)
{
    struct scan_acc a;
    int i, rc;

    if (!kv || !req)
        return EFS_ERR_INVAL;
    rc = check_gen(kv, req);
    if (rc != EFS_OK)
        return rc;
    rc = load_domain(kv, req, &a);
    if (rc != EFS_OK)
        return rc;
    for (i = 0; i < a.n; i++) {
        if (conflicts(req, &a.recs[i])) {
            if (by)
                *by = a.recs[i].owner;
            return 1;
        }
    }
    return 0;
}

int efs_lock_getlk(struct efs_kv *kv, const struct efs_lock_req *req,
                   struct efs_lock_req *out)
{
    struct scan_acc a;
    int i, rc;

    if (!kv || !req || !out)
        return EFS_ERR_INVAL;
    memset(out, 0, sizeof(*out));
    rc = check_gen(kv, req);
    if (rc != EFS_OK)
        return rc;
    rc = load_domain(kv, req, &a);
    if (rc != EFS_OK)
        return rc;
    for (i = 0; i < a.n; i++) {
        if (conflicts(req, &a.recs[i])) {
            *out = a.recs[i];
            return EFS_OK;
        }
    }
    return EFS_OK;
}

int efs_lock_owner_blocks(struct efs_kv *kv, efs_ino_t ino, uint64_t gen,
                          uint8_t domain, const struct efs_lock_owner *owner,
                          uint64_t start, uint64_t end, uint8_t type)
{
    struct efs_lock_req probe;
    struct scan_acc a;
    int i, rc;

    if (!kv || !owner || ino == 0)
        return EFS_ERR_INVAL;
    memset(&probe, 0, sizeof(probe));
    probe.ino = ino;
    probe.generation = gen;
    probe.domain = domain;
    probe.type = type;
    probe.start = start;
    probe.end = end;
    probe.owner = *owner;
    rc = load_domain(kv, &probe, &a);
    if (rc != EFS_OK)
        return rc;
    for (i = 0; i < a.n; i++) {
        if (owner_eq(&a.recs[i].owner, owner) &&
            overlap(start, end, a.recs[i].start, a.recs[i].end) &&
            (type == EFS_LOCK_EX || a.recs[i].type == EFS_LOCK_EX))
            return 1;
    }
    return 0;
}


/* Identity is independent of owner/range, but must belong to that session.
 * The current window, effect and outcome are committed in one batch. */
static int lock_receipt_probe(struct efs_kv *kv,const struct efs_lock_req *r,int wait,
                               struct efs_opid_reply *reply)
{
    if(!r->request.id.seq)return 0; /* trusted internal apply / unchanged WAIT */
    const struct efs_opid_req *q=&r->request;
    if(!efs_opid_req_valid(q) || !q->id.session_epoch || q->ack>=q->id.seq ||
       q->id.session_epoch!=r->owner.epoch || memcmp(q->id.client_uuid,r->owner.uuid,16))
        return EFS_ERR_INVAL;
    return wait?efs_meta_apply_opid_probe_wait(kv,efs_kv_inode_shard(r->ino),&q->id,reply)
               :efs_meta_apply_opid_probe(kv,efs_kv_inode_shard(r->ino),&q->id,reply);
}
static int lock_complete(struct efs_kv *kv,const struct efs_lock_req *r,int wait,int verdict,
                          const struct efs_kv_item *effect,uint32_t count)
{
    if(!r->request.id.seq)return count?efs_kv_batch(kv,effect,count):verdict;
    if(verdict!=EFS_OK && verdict!=EFS_ERR_AGAIN && verdict!=EFS_ERR_NOLCK &&
       verdict!=EFS_ERR_STALE && verdict!=EFS_ERR_NOT_FOUND && verdict!=EFS_ERR_INVAL)return verdict;
    uint8_t key[EFS_KV_KEY_MAX],current[EFS_OPID_VAL_MAX],value[EFS_OPID_VAL_MAX];
    uint32_t kn=0,cn=sizeof(current),vn=sizeof(value);
    /* K150: an acknowledged seq has no receipt to record (its probe answered
     * STALE earlier in this apply); the effect still applies, never aborts. */
    int cov=efs_session_floor_covers(kv,efs_kv_inode_shard(r->ino),r->request.id.client_uuid,
        r->request.id.session_epoch,wait?EFS_FLOOR_WAIT:EFS_FLOOR_OP,r->request.id.seq);
    if(cov<0)return cov;
    if(cov){
        if(count){int brc=efs_kv_batch(kv,effect,count);return brc==EFS_OK?verdict:brc;}
        return verdict;
    }
    int rc=wait?efs_kv_key_wait_window(efs_kv_inode_shard(r->ino),r->request.id.client_uuid,
                                       r->request.id.session_epoch,key,&kn)
               :efs_kv_key_opid(efs_kv_inode_shard(r->ino),r->request.id.client_uuid,
                                r->request.id.session_epoch,key,&kn);
    if(rc==EFS_OK)rc=efs_txn_key_exclusive(kv,key,kn);
    if(rc!=EFS_OK)return rc;
    rc=efs_kv_get(kv,key,kn,current,&cn);
    if(rc==EFS_ERR_NOT_FOUND){rc=EFS_OK;cn=0;}
    if(rc!=EFS_OK)return rc;
    struct efs_opid_reply reply={.rc=verdict,.ino=r->ino,.extra=r->generation};
    rc=efs_opid_fold(current,cn,r->request.id.client_uuid,r->request.id.session_epoch,
                     &r->request,&reply,value,&vn);
    if(rc==EFS_ERR_NOMEM)return EFS_ERR_BUSY;
    if(rc!=EFS_OK)return rc;
    if(count>SCAN_MAX+3)return EFS_ERR_OVERFLOW;
    struct efs_kv_item items[SCAN_MAX+4];
    if(count)memcpy(items,effect,count*sizeof(*effect));
    items[count]=(struct efs_kv_item){EFS_KV_PUT,key,kn,value,vn};
    rc=efs_kv_batch(kv,items,count+1);
    return rc==EFS_OK?verdict:rc;
}
static int lock_refuse(struct efs_kv *kv,const struct efs_lock_req *r,int wait)
{
    if(!kv || !r || !r->ino || !r->request.id.seq)return EFS_ERR_INVAL;
    struct efs_opid_reply reply;
    int known=lock_receipt_probe(kv,r,wait,&reply);
    if(known<0)return known;
    if(known)return reply.rc;
    return lock_complete(kv,r,wait,EFS_ERR_AGAIN,NULL,0);
}
int efs_lock_refuse(struct efs_kv *kv,const struct efs_lock_req *r)
{
    return lock_refuse(kv,r,0);
}

/* K227: the records of one owner never overlap. A request replaces the owner's records over its own range: the parts
 * of an old record outside the range stay (as records of the old type), same-type records it overlaps are united
 * with it. Piece builder: one PUT of [s, e) of `type`. */
struct lock_piece {
    uint8_t key[EFS_KV_KEY_MAX];
    uint8_t val[EFS_LOCK_VAL];
};
static int lock_put(struct efs_kv_item *it, struct lock_piece *p, const struct efs_lock_req *req,
                    uint64_t s, uint64_t e, uint8_t type, uint64_t seq)
{
    uint32_t klen = 0;
    int rc = efs_kv_key_lock(efs_kv_inode_shard(req->ino), req->ino, req->generation, req->domain, s, e,
                             req->owner.kind, req->owner.id, req->owner.uuid, req->owner.epoch, p->key, &klen);
    if (rc != EFS_OK)
        return rc;
    p->val[0] = type;
    efs_store_be32(p->val + 1, (uint32_t)(seq >> 32));
    efs_store_be32(p->val + 5, (uint32_t)seq);
    *it = (struct efs_kv_item){EFS_KV_PUT, p->key, klen, p->val, EFS_LOCK_VAL};
    return EFS_OK;
}

/* The owner's records that overlap [req->start, req->end) go; the parts outside it come back as PUTs. `ns`/`ne`
 * (grant only) is the range of the one PUT that follows, so a record with exactly that key is not deleted. Returns
 * the number of items in `it`, or -1 when they do not fit. */
/* A release of order.seq != 0 covers a record when the record's request came at or before it and is not one of the
 * waiting requests it names. Every other request covers all of the owner's records. */
static int release_covers(const struct efs_lock_req *rel, const struct efs_lock_req *rec)
{
    if (!rel->order.seq)
        return 1;
    if (rec->order.seq > rel->order.seq)
        return 0;
    for (uint32_t i = 0; i < rel->order.nexc && i < EFS_LOCK_EXC_MAX; i++)
        if (rel->order.exc[i] == rec->order.seq)
            return 0;
    return 1;
}

static int lock_cut(const struct scan_acc *a, const struct efs_lock_req *req, struct efs_kv_item *it, int room,
                    struct lock_piece *pieces, uint64_t ns, uint64_t ne, int keep_exact)
{
    int n = 0, np = 0;

    for (int i = 0; i < a->n; i++) {
        const struct efs_lock_req *r = &a->recs[i];
        if (!owner_eq(&req->owner, &r->owner) || !overlap(req->start, req->end, r->start, r->end))
            continue;
        if (!keep_exact && !release_covers(req, r))
            continue;
        if (n >= room)
            return -1;
        if (!(keep_exact && r->start == ns && r->end == ne))
            it[n++] = (struct efs_kv_item){EFS_KV_DEL, a->keys[i], a->klen[i], NULL, 0};
        if (r->type == req->type && keep_exact && r->order.seq == req->order.seq)
            continue; /* united with the request: the same number, so a release covers both alike */
        if (r->start < req->start) {
            if (n >= room || lock_put(&it[n], &pieces[np], req, r->start, req->start, r->type, r->order.seq) != EFS_OK)
                return -1;
            n++, np++;
        }
        if (req->end < r->end) {
            if (n >= room || lock_put(&it[n], &pieces[np], req, req->end, r->end, r->type, r->order.seq) != EFS_OK)
                return -1;
            n++, np++;
        }
    }
    return n;
}

#define LOCK_ITEMS (SCAN_MAX + 3)
static int lock_grant(struct efs_kv *kv, const struct efs_lock_req *req, int waiting)
{
    struct scan_acc a;
    struct efs_kv_item it[LOCK_ITEMS];
    struct lock_piece pieces[LOCK_ITEMS];
    uint64_t ns, ne;
    int i, n, rc, exact = 0, over = 0, rem = 0;
    uint64_t pseq;

    if (!kv || !req || req->ino == 0 ||
        (req->type != EFS_LOCK_SH && req->type != EFS_LOCK_EX))
        return EFS_ERR_INVAL;
    if (req->domain != EFS_LOCK_FCNTL && req->domain != EFS_LOCK_FLOCK)
        return EFS_ERR_INVAL;
    struct efs_opid_reply receipt;
    rc=lock_receipt_probe(kv,req,waiting,&receipt);
    if(rc<0)return rc;
    if(rc)return receipt.rc;
    rc = check_gen(kv, req);
    if (rc != EFS_OK)
        return lock_complete(kv,req,waiting,rc,NULL,0);
    rc=efs_session_accept(kv,efs_kv_inode_shard(req->ino),
                                 req->owner.uuid,req->owner.epoch);
    if(rc!=EFS_OK)return rc;
    rc = load_domain(kv, req, &a);
    if (rc != EFS_OK)
        return lock_complete(kv,req,waiting,rc,NULL,0);
    pseq = req->order.seq;
    ns = req->start;
    ne = req->end;
    for (i = 0; i < a.n; i++) {
        /* The record written takes the highest number among the request and the owner's records it overlaps (of any
         * type): a request applied late must not lower a lock a later request holds, or a release made between
         * the two would free it. The cost is the other way (a few bytes held until the next close), never a lost lock. */
        if (owner_eq(&req->owner, &a.recs[i].owner) && overlap(req->start, req->end, a.recs[i].start, a.recs[i].end) &&
            a.recs[i].order.seq > pseq)
            pseq = a.recs[i].order.seq;
        if (conflicts(req, &a.recs[i]))
            return waiting ? EFS_ERR_AGAIN : lock_complete(kv,req,waiting,EFS_ERR_AGAIN,NULL,0);
        if (owner_eq(&req->owner, &a.recs[i].owner) &&
            overlap(req->start, req->end, a.recs[i].start, a.recs[i].end) &&
            a.recs[i].type == req->type && a.recs[i].order.seq == req->order.seq) {
            if (a.recs[i].start < ns)
                ns = a.recs[i].start;
            if (a.recs[i].end > ne)
                ne = a.recs[i].end;
        }
    }
    for (i = 0; i < a.n; i++)
        if (owner_eq(&req->owner, &a.recs[i].owner) && a.recs[i].start == ns && a.recs[i].end == ne) {
            over = 1; /* the new record has this key: it takes the old one's slot, of whatever type */
            if (a.recs[i].type == req->type && a.recs[i].order.seq >= req->order.seq)
                exact = 1; /* nothing to write: the record is the request's, or a later one's */
        }
    n = lock_cut(&a, req, it, LOCK_ITEMS - 1, pieces, ns, ne, 1);
    if (n < 0)
        return lock_complete(kv,req,waiting,EFS_ERR_NOLCK,NULL,0);
    for (i = 0; i < n; i++)
        if (it[i].op == EFS_KV_PUT)
            rem++;
    if (exact && n == 0)
        return lock_complete(kv,req,waiting,EFS_OK,NULL,0);
    {
        int dels = n - rem;
        if ((uint32_t)(a.n - dels + rem + 1 - over) > EFS_LOCK_CAP)
            return lock_complete(kv,req,waiting,EFS_ERR_NOLCK,NULL,0);
    }
    if (lock_put(&it[n], &pieces[LOCK_ITEMS - 1], req, ns, ne, req->type, pseq) != EFS_OK)
        return EFS_ERR_PROTO;
    n++;
    return lock_complete(kv,req,waiting,EFS_OK,it,(uint32_t)n);
}

int efs_lock_grant(struct efs_kv *kv, const struct efs_lock_req *req)
{
    return lock_grant(kv, req, 0);
}

/* A conflicting WAIT is still pending, not a completed refusal. GRANT and
 * CANCEL are serialized by the same apply stream and probe the same identity:
 * whichever terminal entry applies first is replayed by the other. */
int efs_lock_wait_grant(struct efs_kv *kv, const struct efs_lock_req *req)
{
    if (!req || !req->request.id.seq)
        return EFS_ERR_INVAL;
    return lock_grant(kv, req, 1);
}

int efs_lock_wait_cancel(struct efs_kv *kv, const struct efs_lock_req *req)
{
    /* AGAIN is the durable no-grant outcome. An earlier successful GRANT
     * returns its stored OK; cancellation must never undo that grant. */
    return lock_refuse(kv, req, 1);
}

int efs_lock_release(struct efs_kv *kv, const struct efs_lock_req *req)
{
    struct scan_acc a;
    struct efs_kv_item it[LOCK_ITEMS];
    struct lock_piece pieces[LOCK_ITEMS];
    int i, n, dels = 0, rc;

    if (!kv || !req || req->ino == 0)
        return EFS_ERR_INVAL;
    struct efs_opid_reply receipt;
    rc=lock_receipt_probe(kv,req,0,&receipt);
    if(rc<0)return rc;
    if(rc)return receipt.rc;
    rc = check_gen(kv, req);
    if (rc != EFS_OK)
        return lock_complete(kv,req,0,rc,NULL,0);
    rc = load_domain(kv, req, &a);
    if (rc != EFS_OK)
        return lock_complete(kv,req,0,rc,NULL,0);
    n = lock_cut(&a, req, it, LOCK_ITEMS, pieces, 0, 0, 0);
    if (n < 0)
        return lock_complete(kv,req,0,EFS_ERR_NOLCK,NULL,0);
    for (i = 0; i < n; i++)
        dels += it[i].op == EFS_KV_DEL;
    if (n == 0)
        return lock_complete(kv,req,0,EFS_OK,NULL,0);
    /* Cutting the middle out of a record leaves two: the count can rise. */
    if ((uint32_t)(a.n - dels + (n - dels)) > EFS_LOCK_CAP)
        return lock_complete(kv,req,0,EFS_ERR_NOLCK,NULL,0);
    return lock_complete(kv,req,0,EFS_OK,it,(uint32_t)n);
}

int efs_lock_count(struct efs_kv *kv, efs_ino_t ino, uint64_t gen)
{
    uint8_t pref[EFS_KV_KEY_MAX];
    uint32_t plen = 0;
    struct scan_acc a;
    int rc;

    if (!kv || ino == 0)
        return EFS_ERR_INVAL;
    memset(&a, 0, sizeof(a));
    rc = efs_kv_key_lock_file_prefix(efs_kv_inode_shard(ino), ino, gen, pref,
                                     &plen);
    if (rc != EFS_OK)
        return rc;
    rc = efs_kv_scan_prefix(kv, pref, plen, scan_cb, &a);
    if (rc != EFS_OK && rc != 1)
        return rc;
    return a.n;
}

struct drop_acc {
    const uint8_t *uuid;
    uint32_t epoch;
    uint8_t keys[DROP_MAX][EFS_KV_KEY_MAX];
    uint32_t klen[DROP_MAX];
    int n;
    int full;
};

/* Every lock record for one (ino, gen), any owner, both domains. The kernel
 * never relays a flock UNLOCK on close, so the last-close lease edge is the
 * only release signal for close-to-release semantics (§7.6). */
struct close_lock_scan {
    uint8_t keys[2*EFS_LOCK_CAP][EFS_KV_KEY_MAX];
    uint32_t count, domain[2];
    int rc;
};
static int close_lock_cb(void *user,const uint8_t *key,uint32_t len,
                           const uint8_t *value,uint32_t length)
{
    struct close_lock_scan *scan=user;
    struct efs_lock_req record;
    if(len!=LOCK_KLEN || parse_key(key,len,&record)!=EFS_OK ||
       record.domain>EFS_LOCK_FLOCK || length!=EFS_LOCK_VAL ||
       (value[0]!=EFS_LOCK_SH && value[0]!=EFS_LOCK_EX) ||
       scan->domain[record.domain]>=EFS_LOCK_CAP) {
        scan->rc=EFS_ERR_PROTO;return 1;
    }
    scan->domain[record.domain]++;
    memcpy(scan->keys[scan->count++],key,len);
    return 0;
}
int efs_lock_drop_file(struct efs_kv *kv, efs_ino_t ino, uint64_t gen)
{
    uint8_t prefix[EFS_KV_KEY_MAX];uint32_t length=0;
    if(!kv || !ino)return EFS_ERR_INVAL;
    int rc=efs_kv_key_lock_file_prefix(efs_kv_inode_shard(ino),ino,gen,prefix,&length);
    if(rc!=EFS_OK)return rc;
    struct close_lock_scan scan={0};
    rc=efs_kv_scan_prefix(kv,prefix,length,close_lock_cb,&scan);
    if(scan.rc!=EFS_OK)return scan.rc;
    if(rc!=EFS_OK)return rc;
    struct efs_kv_item items[2*EFS_LOCK_CAP];
    for(uint32_t i=0;i<scan.count;i++) {
        rc=efs_txn_key_exclusive(kv,scan.keys[i],LOCK_KLEN);
        if(rc!=EFS_OK)return rc;
        items[i]=(struct efs_kv_item){EFS_KV_DEL,scan.keys[i],LOCK_KLEN,NULL,0};
    }
    return scan.count?efs_kv_batch(kv,items,scan.count):EFS_OK;
}

static int drop_cb(void *user, const uint8_t *key, uint32_t klen,
                   const uint8_t *val, uint32_t vlen)
{
    struct drop_acc *a = user;
    uint32_t ep;

    (void)val;
    (void)vlen;
    if (klen < LOCK_KLEN)
        return 0;
    if (memcmp(key + 45, a->uuid, EFS_OPID_UUID_LEN) != 0)
        return 0;
    ep = efs_load_be32(key + 45 + EFS_OPID_UUID_LEN);
    if (ep != a->epoch)
        return 0;
    if (a->n >= DROP_MAX) {
        a->full = 1;
        return 1;
    }
    memcpy(a->keys[a->n], key, klen);
    a->klen[a->n] = klen;
    a->n++;
    return 0;
}

int efs_lock_drop_session(struct efs_kv *kv, uint32_t shard,
                          const uint8_t uuid[EFS_OPID_UUID_LEN],
                          uint32_t epoch)
{
    uint8_t pref[EFS_KV_KEY_MAX];
    uint32_t plen = 0;
    int rc;

    if (!kv || !uuid)
        return EFS_ERR_INVAL;
    rc = efs_kv_key_lock_shard_prefix(shard, pref, &plen);
    if (rc != EFS_OK)
        return rc;
    for (;;) {
        struct drop_acc acc;
        struct efs_kv_item it[DROP_MAX];
        int i;

        memset(&acc, 0, sizeof(acc));
        acc.uuid = uuid;
        acc.epoch = epoch;
        rc = efs_kv_scan_prefix(kv, pref, plen, drop_cb, &acc);
        if (rc != EFS_OK && rc != 1)
            return rc;
        if (acc.n == 0)
            return EFS_OK;
        memset(it, 0, sizeof(it));
        for (i = 0; i < acc.n; i++) {
            it[i].op = EFS_KV_DEL;
            it[i].key = acc.keys[i];
            it[i].klen = acc.klen[i];
        }
        rc = efs_kv_batch(kv, it, (uint32_t)acc.n);
        if (rc != EFS_OK)
            return rc;
        if (!acc.full)
            return EFS_OK;
    }
}
