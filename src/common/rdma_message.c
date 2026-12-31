#include "efs/protocol.h"
#include "efs/rdma_message.h"
#include <stdlib.h>
#include <string.h>

static void put32(uint8_t *p, uint32_t v)
{ p[0]=v>>24; p[1]=v>>16; p[2]=v>>8; p[3]=v; }
static uint32_t get32(const uint8_t *p)
{ return ((uint32_t)p[0]<<24)|((uint32_t)p[1]<<16)|((uint32_t)p[2]<<8)|p[3]; }
static int setup_valid(const struct efs_rmsg_setup *s)
{
    if (s->capabilities!=EFS_RMSG_CAP_SEGMENTED ||
        s->physical_cap<EFS_RMSG_ENVELOPE+5 || s->physical_cap>86016 ||
        s->logical_cap<5 || s->logical_cap>EFS_RMSG_LOGICAL_MAX ||
        s->receives<2 || s->receives>64 || !s->outstanding ||
        s->outstanding>EFS_RMSG_QUEUE_MAX || s->address_version>1 ||
        s->lid>65535 || !s->qpn || s->qpn>0xffffff || s->psn>0xffffff ||
        s->mtu<1 || s->mtu>5) return 0;
    unsigned nonzero=0;
    for (unsigned i=0;i<16;i++) nonzero|=s->gid[i];
    return s->address_version ? !!nonzero : (!nonzero && s->lid);
}
int efs_rmsg_setup_encode(uint8_t out[EFS_RMSG_SETUP_BYTES], const struct efs_rmsg_setup *s)
{
    if (!out || !s || !setup_valid(s)) return -1;
    memset(out,0,EFS_RMSG_SETUP_BYTES); memcpy(out,"EFSS",4);
    const uint32_t v[]={EFS_RMSG_VERSION,s->capabilities,s->physical_cap,
        s->logical_cap,s->receives,s->outstanding,s->address_version,
        s->lid,s->qpn,s->psn,s->mtu};
    for (unsigned i=0;i<11;i++) put32(out+4+i*4,v[i]);
    memcpy(out+48,s->gid,16); return 0;
}
int efs_rmsg_setup_decode(struct efs_rmsg_setup *s, const void *wire, size_t len)
{
    const uint8_t *p=wire;
    if (!s || !p || len!=EFS_RMSG_SETUP_BYTES || memcmp(p,"EFSS",4) ||
        get32(p+4)!=EFS_RMSG_VERSION || get32(p+64) || get32(p+68)) return -1;
    s->capabilities=get32(p+8); s->physical_cap=get32(p+12);
    s->logical_cap=get32(p+16); s->receives=get32(p+20);
    s->outstanding=get32(p+24); s->address_version=get32(p+28);
    s->lid=get32(p+32); s->qpn=get32(p+36); s->psn=get32(p+40);
    s->mtu=get32(p+44); memcpy(s->gid,p+48,16);
    return setup_valid(s) ? 0 : -1;
}
int efs_rmsg_negotiate(struct efs_rmsg_setup *limits,
                       const struct efs_rmsg_setup *local,
                       const struct efs_rmsg_setup *peer)
{
    if (!limits || !local || !peer || !setup_valid(local) ||
        !setup_valid(peer) || local->address_version!=peer->address_version) return -1;
    *limits=*peer;
    if (local->physical_cap<limits->physical_cap) limits->physical_cap=local->physical_cap;
    if (local->logical_cap<limits->logical_cap) limits->logical_cap=local->logical_cap;
    if (local->outstanding<limits->outstanding) limits->outstanding=local->outstanding;
    if (local->mtu<limits->mtu) limits->mtu=local->mtu;
    /* receives remains the actual peer count, not a symmetric assumption. */
    return 0;
}
static int valid(const struct efs_rmsg_header *h)
{
    if (!h->id) return 0;
    if (h->kind == EFS_RMSG_CREDIT)
        return !h->returned_low && !h->flags && !h->total && !h->offset && !h->length;
    if (h->kind != EFS_RMSG_DATA || (h->flags & ~(EFS_RMSG_FINAL | EFS_RMSG_RETURN)) ||
        (!(h->flags & EFS_RMSG_RETURN) && h->returned_low) ||
        h->total < 5 || !h->length || h->offset > h->total ||
        h->length > h->total-h->offset) return 0;
    return !!(h->flags & EFS_RMSG_FINAL) ==
           (h->length == h->total-h->offset);
}
int efs_rmsg_encode(uint8_t out[EFS_RMSG_ENVELOPE], const struct efs_rmsg_header *h)
{
    if (!out || !h || !valid(h)) return -1;
    memset(out,0,EFS_RMSG_ENVELOPE);
    memcpy(out,"EFSG",4); out[4]=EFS_RMSG_VERSION; out[5]=h->kind;
    out[6]=h->flags>>8; out[7]=h->flags;
    put32(out+8,h->id>>32); put32(out+12,(uint32_t)h->id);
    put32(out+16,h->total); put32(out+20,h->offset); put32(out+24,h->length);
    put32(out+28,h->returned_low);
    return 0;
}
int efs_rmsg_decode(struct efs_rmsg_header *h, const void *frame, size_t len)
{
    const uint8_t *p=frame;
    if (!h || !p || len<EFS_RMSG_ENVELOPE || memcmp(p,"EFSG",4) ||
        p[4]!=EFS_RMSG_VERSION) return -1;
    h->returned_low=get32(p+28);
    h->kind=p[5]; h->flags=((uint16_t)p[6]<<8)|p[7];
    h->id=((uint64_t)get32(p+8)<<32)|get32(p+12);
    h->total=get32(p+16); h->offset=get32(p+20); h->length=get32(p+24);
    return valid(h) && len-EFS_RMSG_ENVELOPE==h->length ? 0 : -1;
}
static int reserve(struct efs_rmsg_rx *r, uint32_t n)
{
    if (n>r->limit-r->used) return -1;
    uint64_t old=__atomic_load_n(&r->global->used,__ATOMIC_RELAXED);
    do {
        if (old>r->global->limit || n>r->global->limit-old) return -1;
    } while (!__atomic_compare_exchange_n(&r->global->used,&old,old+n,0,
                                          __ATOMIC_RELAXED,__ATOMIC_RELAXED));
    r->used+=n;
    return 0;
}
static void unreserve(struct efs_rmsg_rx *r, uint32_t n)
{
    r->used-=n;
    __atomic_fetch_sub(&r->global->used,n,__ATOMIC_RELAXED);
}
static void drop_active(struct efs_rmsg_rx *r)
{
    if (!r->active) return;
    if (r->active_mem) r->dealloc(r->active_mem);
    unreserve(r,r->active_held); r->active=r->active_mem=NULL;
}
void efs_rmsg_rx_release(struct efs_rmsg_rx *r)
{
    if (!r->count) return;
    struct efs_rmsg_view *v=&r->queue[r->head];
    if (v->mem) r->dealloc(v->mem);
    if (v->held) unreserve(r,v->held);
    memset(v,0,sizeof(*v));
    r->head=(r->head+1)%r->capacity; r->count--;
}
void *efs_rmsg_rx_take(struct efs_rmsg_rx *r)
{
    if (!r->count || r->queue[r->head].body) return NULL; /* direct view: no buffer to hand over */
    struct efs_rmsg_view *v=&r->queue[r->head];uint8_t *p=v->mem;
    if (!p) {
        /* A caller taking a small borrowed view needs its own allocation. */
        p=r->alloc(v->len);
        if (!p) return NULL;
        memcpy(p,v->payload,v->len-5);
    } else if (v->payload!=p) {
        /* PUT data kept its special alignment. Dispatch normally borrows it. */
        memmove(p,v->payload,v->len-5);
    }
    unreserve(r,v->held);
    memset(v,0,sizeof(*v));r->head=(r->head+1)%r->capacity;r->count--;
    return p;
}
void efs_rmsg_rx_destroy(struct efs_rmsg_rx *r)
{
    drop_active(r);
    while (r->count) efs_rmsg_rx_release(r);
    r->active_total=r->received=0; r->broken=1;
}
static int fail(struct efs_rmsg_rx *r)
{
    /* A synchronous handler may borrow the FIFO head while send-side
     * progress encounters a corrupt later message. Preserve complete views
     * until explicit release/destruction; never free beneath that borrower. */
    drop_active(r);
    r->active_total=r->received=0; r->broken=1; return -1;
}
int efs_rmsg_rx_init(struct efs_rmsg_rx *r, struct efs_rmsg_budget *global,
                     uint64_t limit, uint32_t physical_cap,
                     uint32_t logical_cap, unsigned capacity)
{
    if (!r || !global || !limit || physical_cap<EFS_RMSG_ENVELOPE+5 ||
        logical_cap<5 || logical_cap>limit || !capacity ||
        capacity>EFS_RMSG_QUEUE_MAX) return -1;
    memset(r,0,sizeof(*r)); r->global=global; r->limit=limit;
    r->physical_cap=physical_cap; r->logical_cap=logical_cap;
    r->capacity=capacity; r->alloc=malloc; r->dealloc=free;
    return 0;
}
/* K270: the only place that names a direct receive destination. The caller
 * lends [body, body+body_len) to this connection; rules for that loan:
 * - Only the checked-out connection owner names it and only that thread's
 *   efs_rmsg_rx_feed writes it. The poller queues completions, never payload.
 * - A send also makes receive progress, so a destination left behind could
 *   take a later reply's bytes into freed memory. It is forgotten by the first
 *   DATA frame fed (written only if that frame is the whole reply, of exactly
 *   the expected length), on every return of efs_conn_recv_msg_into, and in
 *   efs_client_conn_release before the slot is free. A dropped connection is
 *   destroyed, queue pair first, taking the destination with it.
 * - The bytes are unverified until the caller has hashed them. */
void efs_rmsg_rx_place(struct efs_rmsg_rx *r, uint32_t hdr_len,
                       void *body, uint32_t body_len)
{
    r->place = hdr_len<=EFS_RMSG_PLACE_HDR && body_len ? body : NULL;
    r->place_hdr=hdr_len; r->place_len=body_len;
}
int efs_rmsg_rx_feed(struct efs_rmsg_rx *r, const void *frame, size_t len)
{
    struct efs_rmsg_header h;
    if (r->broken) return -1;
    if (len>r->physical_cap || efs_rmsg_decode(&h,frame,len) ||
        h.kind!=EFS_RMSG_DATA || h.total>r->logical_cap) return fail(r);
    const uint8_t *p=(const uint8_t *)frame+EFS_RMSG_ENVELOPE;
    void *place=r->place; r->place=NULL;
    if (!r->active) {
        /* Validate the original wire length before reserving/malloc. */
        if (r->last_id==UINT64_MAX || h.id!=r->last_id+1 || h.offset ||
            h.length<5 || get32(p)!=h.total-4 || r->count==r->capacity)
            return fail(r);
        /* One frame, exactly the named length, nothing queued ahead of it. */
        if (place && !r->count && h.length==h.total &&
            h.total==(uint64_t)6+r->place_hdr+r->place_len) {
            struct efs_rmsg_view *v=&r->queue[r->head];
            memcpy(v->head,p,6+r->place_hdr);
            memcpy(place,p+6+r->place_hdr,r->place_len);
            v->frame=v->head; v->payload=v->head+5; v->len=h.total;
            v->body=place; v->body_len=r->place_len;
            r->last_id=h.id; r->count++;
            return 1;
        }
        /* Preserve the PUT header and O_DIRECT alignment. Ordinary metadata
         * payloads land at their final aligned address. The queue tail is
         * stable during assembly even if the previous head is released. */
        int put = p[4]==EFS_MSG_PUT_CHUNK;
        uint32_t held = h.total + (put ? EFS_RMSG_PUT_SLACK : 0);
        if (reserve(r,held)) return fail(r);
        unsigned tail=(r->head+r->count)%r->capacity;
        uint8_t t=p[4];
        int borrowed=t==EFS_MSG_RAFT || t==EFS_MSG_RAFT_REPLY ||
            t==EFS_MSG_INODE_LOOKUP || t==EFS_MSG_INODE_GETATTR ||
            t==EFS_MSG_INODE_CREATE || t==EFS_MSG_INODE_READDIR ||
            t==EFS_MSG_INODE_LOOKUP_REPLY || t==EFS_MSG_INODE_GETATTR_REPLY ||
            t==EFS_MSG_INODE_CREATE_REPLY;
        if (borrowed && h.total-5<=sizeof(r->small[0]) && h.total==h.length) {
            r->active=(uint8_t *)r->small[tail];
            r->active_mem=NULL;
        } else {
            r->active_mem=r->alloc(held);
            if (!r->active_mem) { unreserve(r,held); return fail(r); }
            r->active=r->active_mem;
        }
        r->active_put=put;
        if (!put) memcpy(r->queue[tail].head,p,5);
        if (put) {
            uintptr_t data=(uintptr_t)r->active_mem+5+EFS_PUT_HEADER_LEN;
            r->active+=((data+4095u)&~(uintptr_t)4095u)-data;
        }
        r->active_held=held;
        r->active_total=h.total; r->received=0;
    } else if (h.id!=r->last_id+1 || h.total!=r->active_total) return fail(r);
    if (h.offset!=r->received) return fail(r);
    if (r->active_put)
        memcpy(r->active+r->received,p,h.length);
    else if (!r->received)
        memcpy(r->active,p+5,h.length-5);
    else
        memcpy(r->active+(r->received-5),p,h.length);
    r->received+=h.length;
    if (!(h.flags&EFS_RMSG_FINAL)) return 0;
    unsigned tail=(r->head+r->count)%r->capacity;
    r->queue[tail].frame=r->active_put?r->active:r->queue[tail].head;
    r->queue[tail].payload=r->active_put?r->active+5:r->active;
    r->queue[tail].len=r->active_total;
    r->queue[tail].mem=r->active_mem; r->queue[tail].held=r->active_held;
    r->active=r->active_mem=NULL; r->active_total=r->received=0; r->last_id=h.id; r->count++;
    return 1;
}
const struct efs_rmsg_view *efs_rmsg_rx_peek(const struct efs_rmsg_rx *r)
{ return r->count ? &r->queue[r->head] : NULL; }
/* A side's posted receives hold the peer's DATA frames and the peer's
 * CREDIT frames alike, and a CREDIT stays in its buffer until that side's
 * owner thread pops it. The peer sends at most one CREDIT per DATA frame of
 * ours it consumed, and we send at most our window of DATA before popping
 * them, so a side with R receives needs peer_window + our_window <= R.
 * peer_receives-1 overran that even with equal pools; peer_receives/2 still
 * did with unequal ones (2 vs 7: 1 + 3 into 2 receives). An overrun send met
 * no posted receive, was RNR-NAKed and retried by the NIC 0.64 ms later with
 * no completion to wake anyone: request/reply rounds took 1-2 ms instead of
 * 30 us (orcd-mini Raft AppendEntries, Oct 16). Both ends derive the same
 * window from the two advertised counts. */
int efs_rmsg_credit_init(struct efs_rmsg_credits *c, uint32_t peer_receives,
                         uint32_t local_receives)
{
    if (!c || peer_receives<2 || peer_receives>64 ||
        local_receives<2 || local_receives>64) return -1;
    uint32_t pool=peer_receives<local_receives ? peer_receives : local_receives;
    c->sent=c->returned=0; c->capacity=pool/2; return 0;
}
int efs_rmsg_credit_take(struct efs_rmsg_credits *c)
{
    if (c->sent==UINT64_MAX) return -1;
    if (c->sent-c->returned==c->capacity) return 0;
    c->sent++; return 1;
}
/* RC orders DATA and CREDIT on one send queue. At most half the negotiated
 * receives (<=32) can be outstanding, so unsigned subtraction uniquely
 * reconstructs the advance across a low-word wrap. Never mint credit on
 * duplicate, backward or beyond-sent counters. */
int efs_rmsg_credit_low(struct efs_rmsg_credits *c, uint32_t low)
{
    uint32_t advance=low-(uint32_t)c->returned;
    if (!advance || advance>c->sent-c->returned || advance>c->capacity)
        return -1;
    c->returned+=advance;
    return 0;
}
int efs_rmsg_credit_return(struct efs_rmsg_credits *c, uint64_t cumulative)
{
    if (cumulative<=c->returned || cumulative>c->sent) return -1;
    c->returned=cumulative; return 0;
}
