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
# Disposable scheduling experiment. The default path remains the measured control.
p=Path('src/client/write.c')
s=p.read_text()
a='    int si = (int)(intptr_t)arg;\n    for (;;) {\n        struct chunk_put_job *job;'
assert s.count(a)==1
s=s.replace(a,'''    int si = (int)(intptr_t)arg;
    const int fair = getenv("EFS_T1_BALANCE") != NULL;
    for (;;) {
        struct chunk_put_job *job;''')
a='''        while (!sh->ready && (!sh->count ||
               (sh->pending && __atomic_load_n(&park_waiting, __ATOMIC_RELAXED) >= PUT_PARK_LIMIT))) {'''
assert s.count(a)==1
s=s.replace(a,'''        while (!sh->ready && (!sh->count || (fair && sh->pending >= 2) ||
               (sh->pending && __atomic_load_n(&park_waiting, __ATOMIC_RELAXED) >= PUT_PARK_LIMIT))) {''')
p.write_text(s)
