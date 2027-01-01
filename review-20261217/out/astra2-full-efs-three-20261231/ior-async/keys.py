"""Add per-ticket elapsed-time counters to a disposable client source tree."""
from pathlib import Path
assert not Path('.git').exists()
def change(old,new):
    global s
    assert s.count(old)==1,old
    s=s.replace(old,new)
rpc=Path('src/client/inode_rpc.c')
s=rpc.read_text()
offset=s.index('static int rpc_put_ticket(')
prefix, s=s[:offset], s[offset:]
end=s.index('int efs_client_rpc_put_ticket(')
s,suffix=s[:end],s[end:]
s=r'''static uint64_t wire_totals[4][4];
static uint64_t wire_now(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t);
    return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;
}
__attribute__((destructor)) static void wire_dump(void) {
    for(unsigned g=0;g<4;g++) {
        if(!__atomic_load_n(&wire_totals[g][0],__ATOMIC_RELAXED))continue;
        fprintf(stderr,"ADMIT_WIRE %u",g);
        for(unsigned i=0;i<4;i++)fprintf(stderr," %llu",(unsigned long long)__atomic_load_n(&wire_totals[g][i],__ATOMIC_RELAXED));
        fprintf(stderr,"\n");
    }
}
'''+s
change('        efs_node_id_t nid=target;', '''        int aq_trace=probe_only==0 || probe_only==3;
        uint64_t aq_before=aq_trace?wire_now():0;
        efs_node_id_t nid=target;''')
change('        if(rpc_mkfs_exchange(nid,conn,body,len,&type,&payload,&bytes)) {','''        uint64_t aq_conn=aq_trace?wire_now():0;
        int aq_lost=rpc_mkfs_exchange(nid,conn,body,len,&type,&payload,&bytes);
        if(aq_trace){
            uint64_t aq_after=wire_now();
            uint64_t parts[]={1,n,(aq_conn-aq_before)*n,(aq_after-aq_conn)*n};
            for(unsigned i=0;i<4;i++)__atomic_fetch_add(&wire_totals[body[0]][i],parts[i],__ATOMIC_RELAXED);
        }
        if(aq_lost) {''')
rpc.write_text(prefix+s+suffix)
# Additional profiling on a disposable tree, after the wire probe.
from pathlib import Path
p=Path('src/client/put_ticket_owner.c')
s=p.read_text()
def edit(old,new):
    global s
    assert s.count(old)==1
    s=s.replace(old,new)
edit('static uint64_t admit_counts[ADMIT_GROUPS][ADMIT_COUNT];','''static uint64_t admit_counts[ADMIT_GROUPS][ADMIT_COUNT];
/* One writer per group and lane, protected by sender ownership. */
static struct {
    uint64_t count, elapsed, peak;
} by_size[ADMIT_GROUPS][2][EFS_PUT_TICKET_BATCH_MAX + 1];
static uint64_t ready_ns[2], ready_count[2];
''')
edit('        admit_count(g, SEND_NS, answered - sent);','''        admit_count(g, SEND_NS, answered - sent);
        __typeof__(by_size[0][0][0]) *m = &by_size[g][lane][used];
        ++m->count;
        m->elapsed += answered - sent;
        if (answered - sent > m->peak) m->peak = answered - sent;''')
edit('    if (me.done) admit_count(g, RETURN_NS, admit_now() - me.answered_ns);','''    if (me.done) {
        uint64_t ns = admit_now() - me.answered_ns;
        admit_count(g, RETURN_NS, ns);
        __atomic_fetch_add(&ready_count[0],1,__ATOMIC_RELAXED);
        __atomic_fetch_add(&ready_ns[0],ns,__ATOMIC_RELAXED);
    }''')
edit('    admit_count(g, RETURN_NS, admit_now() - a->answered_ns);','''    uint64_t delay = admit_now() - a->answered_ns;
    admit_count(g, RETURN_NS, delay);
    __atomic_fetch_add(&ready_count[1],1,__ATOMIC_RELAXED);
    __atomic_fetch_add(&ready_ns[1],delay,__ATOMIC_RELAXED);''')
edit('    for (uint32_t g = 0; g < ADMIT_GROUPS; g++) {\n        if (!__atomic_load_n(&admit_counts','''    for (unsigned i=0;i<2;++i)
        fprintf(stderr,"ADMIT_READY %u %llu %llu\\n",i,
            (unsigned long long)ready_count[i],(unsigned long long)ready_ns[i]);
    for (uint32_t g = 0; g < ADMIT_GROUPS; g++) {
        for (unsigned l=0;l<2;l++)
            for (unsigned i=2;i<=EFS_PUT_TICKET_BATCH_MAX;i++) {
                const __typeof__(by_size[0][0][0]) *m=&by_size[g][l][i];
                if(m->count) fprintf(stderr,"ADMIT_SIZE %u %u %u %llu %llu %llu\\n",g,l,i,
                    (unsigned long long)m->count,(unsigned long long)m->elapsed,(unsigned long long)m->peak);
            }
        if (!__atomic_load_n(&admit_counts''')
p.write_text(s)
# Count logical keys separately from uploads. Sort only after the work has drained.
s=p.read_text()
edit('static int admit_prepare(efs_ino_t ino, uint32_t ci,',r'''struct key_record {
    uint64_t ino, order;
    uint32_t ci, off, len;
};
static struct key_record keys[70000];
static unsigned key_count;
static int cmp_key(const void *l, const void *r) {
    const struct key_record *a=l, *b=r;
    if(a->ino!=b->ino) return a->ino<b->ino?-1:1;
    if(a->ci!=b->ci) return a->ci<b->ci?-1:1;
    return (a->order>b->order)-(a->order<b->order);
}
__attribute__((destructor)) static void key_summary(void) {
    unsigned count=__atomic_load_n(&key_count,__ATOMIC_ACQUIRE);
    if(!count) return;
    if(count>70000) { fprintf(stderr,"PUT_KEYS overflow\n"); return; }
    qsort(keys,count,sizeof(*keys),cmp_key);
    unsigned unique=0,extra=0,same=0,partial=0;
    for(unsigned i=0;i<count;i++) {
        struct key_record *cur=keys+i;
        partial+=cur->len>0;
        if(i && cur->ino==keys[i-1].ino && cur->ci==keys[i-1].ci) {
            struct key_record *last=keys+i-1;
            same+=cur->order==last->order;
            if(++extra<=8) fprintf(stderr,"PUT_REPEAT %llu %u %llu %u %u %llu %u %u\n",
                (unsigned long long)cur->ino,cur->ci,
                (unsigned long long)last->order,last->off,last->len,
                (unsigned long long)cur->order,cur->off,cur->len);
        } else unique++;
    }
    fprintf(stderr,"PUT_KEYS %u %u %u %u %u\n",count,unique,extra,same,partial);
}
static int admit_prepare(efs_ino_t ino, uint32_t ci,''')
edit('    rc = ledger_add(ino, ci, gen, nodes, checksums, frag_len, delta_off, delta_len, order, out);', '''    unsigned pos=__atomic_fetch_add(&key_count,1,__ATOMIC_RELAXED);
    if (pos < 70000) keys[pos]=(struct key_record){ino,order,ci,delta_off,delta_len};
    rc = ledger_add(ino, ci, gen, nodes, checksums, frag_len, delta_off, delta_len, order, out);''')
edit('#define ADMIT_OVERLAP_MIN (EFS_PUT_TICKET_BATCH_MAX / 4u)', '''static unsigned profile_overlap = EFS_PUT_TICKET_BATCH_MAX / 4u;
__attribute__((constructor)) static void profile_overlap_init(void) {
    if(getenv("EFS_T1_OVERLAP16")) profile_overlap=16;
}
#define ADMIT_OVERLAP_MIN profile_overlap''')
p.write_text(s)
