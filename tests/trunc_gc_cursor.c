/* Included by test_trunc_gc_fairness.py. One sorted
 * memtable of consecutive big-endian inode keys. No segments or stores. */
#define KV_SCAN_STACK_SRCS 4
#define KV_LSM_SNAPSHOT_SCAN_SEGS 8
#define KV_OP_PUT 1
struct table { unsigned n; };
struct seg_slot { void *seg; };
struct kv_lsm {
    struct table mt, pending_mt;
    struct kv_lsm *imm;
    unsigned n_l0, n_l1;
    struct seg_slot *l0, *l1;
};
struct msrc {
    struct table *mt;
    unsigned mi, done, op, klen, vlen;
    uint8_t key[11], val[8];
    void *it;
};
struct kv_candidates { unsigned next; };
static struct { unsigned scans, segs, keys, emitted, tombstones; } t_scan_stats;
static const struct efs_kv_ops lsm_ops;
static uint8_t prefix_bytes[3];
static struct kv_lsm apply_scope;
#define apply_staging(l) 0
#define kv_candidates_init(l,c,seek,len,p,n,f,r) (*(c)=(struct kv_candidates){0})
#define kv_candidates_next(l,c) ((c)->next)
#define kv_seg_snapshot_excludes(seg,...) ((void)(seg),abort(),0)
#define kv_seg_excludes(seg,...) ((void)(seg),abort(),0)
#define kv_seg_iter_open(...) (abort(),0)
#define kv_seg_iter_set_private(...) abort()
#define kv_seg_iter_seek(...) (abort(),0)
#define kv_seg_iter_close(it) assert(!(it))
#define lsm_rlock(l) 0
#define lsm_runlock(l,s) ((void)(s))
#define efs_kv_scan_from(...) (abort(),0)
#define kv_key_cmp(a,n,b,m) memcmp(a,b,n)
#define kv_has_prefix(a,n,b,m) (!memcmp(a,b,m))

static unsigned kv_mtab_pos(struct table *mt,const uint8_t *key,unsigned len,int *found)
{
    assert(len==3 || len==11);
    assert(!memcmp(prefix_bytes,key,3));
    *found = len==11;
    unsigned pos = len==3 ? 0 : rd64be(key+3)-1;
    assert(pos<mt->n);
    return pos;
}

/* A two-key prefix inside the shared in-memory proposal fixture. */
enum defect { VALID, SHORT_VALUE, ZERO_GEN, ZERO_INO };
static enum defect defect;
static unsigned head, tail, lookups, zero_reads, proposals, bad_retire;

static int trace_lookup(struct efs_kv *kv, efs_ino_t ino, struct efs_meta_row *row)
{
    if (head) {
        lookups++;
        /* Record the decision before the normal double can index inode 0. */
        if (!ino) {
            zero_reads++;
            return EFS_ERR_IO;
        }
    }
    return efs_meta_apply_get_inode(kv, ino, row);
}

static int trace_propose(struct efs_raft_host *h, uint8_t group, const uint8_t *cmd, uint32_t len)
{
    if (head) {
        proposals++;
        /* Keep an invalid cleanup attempt observable without applying it. */
        if (cmd[0] == EFS_MD_CMD_RETIRE && !rd64be(cmd+9)) {
            bad_retire++;
            return EFS_ERR_BUSY;
        }
    }
    return host_gc_propose(h, group, cmd, len);
}

#define efs_meta_apply_get_inode trace_lookup
#define host_gc_propose trace_propose

static int kv_msrc_advance(struct kv_lsm *l,struct msrc *src,const uint8_t *seek,unsigned len)
{
    assert(src->mt==&l->mt && seek && len);
    if(scan_error && src->mi==scan_error-1) return EFS_ERR_IO;
    if(src->mi==src->mt->n) { src->done=1; return EFS_OK; }
    unsigned i=++src->mi;
    if (head) i = i==1 ? head : tail;
    memcpy(src->key,prefix_bytes,3);
    wr64be(src->key+3,i);
    wr64be(src->val,1);
    src->klen=11;
    src->vlen=8;
    if (head && i==head) {
        if (defect==SHORT_VALUE) src->vlen=7;
        if (defect==ZERO_GEN) wr64be(src->val,0);
        if (defect==ZERO_INO) wr64be(src->key+3,0);
    }
    src->op=pending[i] ? KV_OP_PUT : 0;
    return EFS_OK;
}

/* PASS CHECKS */
static unsigned check_group(struct efs_raft_host *h,unsigned group)
{
    unsigned gi=group/2, anchor=gi+1, misses=0;
    struct kv_lsm *l=h->kv->ctx;
    prefix_bytes[1]=anchor;
    prefix_bytes[2]=EFS_KV_KIND_TRUNC_PENDING;
    uint64_t errors=h->s->gc_scan_errors;
    total=l->mt.n=ROWS;
    reset(h);
    h->s->gc_trunc_seen[1-gi]=73;
    memset(pending,0,sizeof pending);
    pending[4096]=1;
    blocked=4096;
    /* Fail before any callback, then after a positive callback. Neither
     * incomplete scan may publish, propose or advance the cursor. */
    h->s->gc_trunc_seen[gi]=9;
    scan_error=1;
    host_gc_trunc_pass(h,group,anchor);
    assert(h->s->gc_trunc_seen[gi]==9 && !calls && !h->trunc_cursor_len[gi]);
    pending[1]=1;
    scan_error=2;
    host_gc_trunc_pass(h,group,anchor);
    assert(h->s->gc_trunc_seen[gi]==9);
    pending[1]=0;
    assert(!calls && !h->trunc_cursor_len[gi]);
    scan_error=0;
    for(unsigned round=0;round<2;round++) {
        unsigned before=calls, tombstones=t_scan_stats.tombstones;
        host_gc_trunc_pass(h,group,anchor);
        assert(calls==before+1 && h->s->gc_trunc_seen[gi]==1);
        assert(h->trunc_cursor_len[gi]==11 && rd64be(h->trunc_cursor[gi]+3)==4096);
        scan_error=4096;
        host_gc_trunc_pass(h,group,anchor);
        scan_error=0;
        assert(h->s->gc_trunc_seen[gi]==1 && rd64be(h->trunc_cursor[gi]+3)==4096);
        /* Inclusive page two emits marker 4096 again but the callback skips it. */
        unsigned emitted=t_scan_stats.emitted;
        host_gc_trunc_pass(h,group,anchor);
        assert(t_scan_stats.emitted==emitted+1 && calls==before+1);
        assert(h->trunc_cursor_len[gi]==11 && rd64be(h->trunc_cursor[gi]+3)==8191);
        misses+=!h->s->gc_trunc_seen[gi];
        host_gc_trunc_pass(h,group,anchor);
        /* Three inclusive pages consume 4096 + 4096 + 2 physical keys. */
        assert(t_scan_stats.tombstones-tombstones==8192);
        assert(!h->trunc_cursor_len[gi] && pending[4096] && !retired[4096]);
        misses+=!h->s->gc_trunc_seen[gi];
    }
    blocked=0;
    for(unsigned i=0;i<6;i++) host_gc_trunc_pass(h,group,anchor);
    assert(retired[4096]==1 && !pending[4096] && !h->s->gc_trunc_seen[gi]);

    total=l->mt.n=257;
    reset(h);
    unreadable=256;
    struct trunc_scan_ctx c={0};
    uint8_t key[11];
    uint32_t len=0;
    int rc=host_gc_scan_work(h,prefix_bytes,3,NULL,0,trunc_scan_cb,&c,key,&len,11);
    assert(rc==1 && !len && c.n==256 && c.ino[255]==256);
    for(unsigned i=0;i<8;i++) host_gc_trunc_pass(h,group,anchor);
    unsigned starved=!retired[257];
    fprintf(stderr,"group=%u false-zero=%u tail-retired=%u proposals=%u\n",
            group,misses,retired[257],calls);
    assert(retired[257]<=1 && calls==3*retired[257]);
    for(unsigned i=1;i<=256;i++) assert(pending[i] && !retired[i]);
    unreadable=0;
    for(unsigned i=0;i<20;i++) host_gc_trunc_pass(h,group,anchor);
    for(unsigned i=1;i<=257;i++) assert(retired[i]==1 && !pending[i]);
    assert(!h->s->gc_trunc_seen[gi] && h->s->gc_trunc_seen[1-gi]==73);
    /* Two initial failures and two resumed failures, no charge for
     * a physical limit, a callback stop or a BUSY proposal. */
    unsigned delta=(unsigned)(h->s->gc_scan_errors-errors);
    fprintf(stderr,"group=%u scan errors=%u expected=4\n",group,delta);
    return misses+starved+(delta!=4);
}

/* Expected invariant: malformed input must register a scan error without
 * clearing positive evidence or authorizing work from the invalid marker.
 * A valid tail still makes progress on the same pass. */
static unsigned sample(struct efs_raft_host *h, unsigned group, const char *phase)
{
    uint64_t before=h->s->gc_scan_errors;
    lookups=zero_reads=proposals=bad_retire=0;
    host_gc_trunc_pass(h,group,group/2+1);
    unsigned errors=(unsigned)(h->s->gc_scan_errors-before);
    unsigned seen=(unsigned)h->s->gc_trunc_seen[group/2];
    fprintf(stderr,"group=%u phase=%s pending=%u errors=%u lookups=%u zero_reads=%u "
            "proposals=%u retire_gen0=%u retired=%u/%u\n",group,phase,seen,errors,
            lookups,zero_reads,proposals,bad_retire,retired[head],retired[tail]);
    return errors;
}

static void malformed(struct efs_raft_host *h,unsigned group,enum defect fault)
{
    static const char *names[]={"valid","short","zero-gen","zero-ino"};
    struct kv_lsm *l=h->kv->ctx;
    unsigned gi=group/2;
    prefix_bytes[1]=head=gi+1;
    tail=head+2;
    total=tail;
    reset(h);
    l->mt.n=2;
    memset(pending,0,sizeof pending);
    pending[head]=1;
    blocked=head;
    defect=VALID;
    /* All real fixture IDs match the anchor. Injected zero necessarily
     * also breaks odd-anchor parity, so only group 2 isolates that case. */
    fprintf(stderr,"case=%s head=%u tail=%u\n",names[fault],head,tail);
    unsigned errors=sample(h,group,"positive");
    assert(!errors && h->s->gc_trunc_seen[gi]==1 && proposals==1);
    defect=fault;
    for(unsigned pass=0;pass<2;pass++){
        if(pass) pending[tail]=1;
        errors=sample(h,group,pass?"with-tail":"alone");
        if(fault==VALID){
            assert(!errors && h->s->gc_trunc_seen[gi]==1+pass && retired[tail]==pass);
        } else {
            assert(errors==1 && h->s->gc_trunc_seen[gi]==1);
            assert(lookups==pass && proposals==3*pass && !zero_reads && !bad_retire);
            assert(!retired[head] && retired[tail]==pass);
        }
    }
    defect=VALID;
    blocked=0;
    errors=sample(h,group,"restored");
    assert(!errors && retired[head]==1 && retired[tail]==1);
    errors=sample(h,group,"drained");
    assert(!errors && !h->s->gc_trunc_seen[gi] && !lookups && !proposals);
    head=0;
}

int main(void)
{
    struct kv_lsm l={0};
    struct efs_kv kv={.ops=&lsm_ops,.ctx=&l};
    struct fake_server server={0};
    pthread_mutex_init(&server.lock,NULL);
    struct efs_raft_host h={.s=&server,.kv=&kv};
    commit_us=1000;
    unsigned failures=check_group(&h,0);
    failures+=check_group(&h,2);
    for(unsigned group=0;group<=2;group+=2)
        for(enum defect fault=VALID;fault<=ZERO_INO;fault++)
            malformed(&h,group,fault);
    pthread_mutex_destroy(&server.lock);
    return failures ? 1 : 0;
}
